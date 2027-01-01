#!/usr/bin/env python3
"""Independent checker for the ERC-XXXX "Verifiable Abstention" v3 draft vectors (38 vectors, 2027-01-01 package).

Written from the text of erc-xxxx-v3.md and the layout of the vector file; the author's verify-vectors-v3.py and verify-v3-signatures.py were not read.
Usage: python3 check_verifiable_abstention_v3.py verdict-vectors-v3.json [extra-vectors.json]     (needs: pip install eth-utils eth-keys "eth-hash[pycryptodome]")
Part 1 recomputes digests, signatures and decisions. Part 2 switches off one rule at a time and reports whether any vector notices.
"""
import json, sys
from eth_keys import keys
from eth_utils import keccak

VERDICT = ["NONE", "PASS", "FAIL", "UNKNOWN", "STALE", "ABSTAIN", "HOLD"]
REASON = ["NONE", "OK", "MISMATCH", "INVALID_EVIDENCE", "EVIDENCE_MISSING", "EVIDENCE_UNREADABLE", "NOT_YET_OBSERVED", "EXPIRED",
          "NEWER_OBSERVATION_REQUIRED", "CONFLICT_OF_INTEREST", "OUT_OF_SCOPE", "POLICY_DENIED", "AWAITING_REVIEW", "CHALLENGE_WINDOW",
          "AWAITING_OBSERVATION", "INDEPENDENCE_REQUIRED", "OBSERVATION_NOT_FINAL"]
FIELDS = [("requestId", "bytes32"), ("attemptId", "bytes32"), ("targetContract", "address"), ("subjectId", "bytes32"),
          ("deliverableHash", "bytes32"), ("criteriaHash", "bytes32"), ("verdict", "uint8"), ("independence", "uint8"),
          ("reasonCode", "uint8"), ("observedAt", "uint64"), ("validUntil", "uint64"), ("evaluator", "address"), ("client", "address"),
          ("provider", "address"), ("evidenceRoot", "bytes32"), ("escalationURI", "string"), ("reviewDeadline", "uint64"), ("evidenceRuleHash", "bytes32"), ("observationFinality", "uint8")]
A_FIELDS = [("requestId", "bytes32"), ("targetContract", "address"), ("subjectId", "bytes32"), ("evaluator", "address"), ("client", "address"),
            ("provider", "address"), ("attester", "address"), ("attestedAt", "uint64"), ("validUntil", "uint64")]
TYPE = "VerdictReceipt(" + ",".join(f"{t} {n}" for n, t in FIELDS) + ")"
A_TYPE = "IndependenceAttestation(" + ",".join(f"{t} {n}" for n, t in A_FIELDS) + ")"
HALF_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141 // 2
DOMAIN = "EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
b = lambda h: bytes.fromhex(h[2:])
word = lambda v: v.to_bytes(32, "big") if isinstance(v, int) else b(v).rjust(32, b"\0")
zero = lambda h: int(h, 16) == 0


def domain_separator(d):
    return keccak(keccak(text=DOMAIN) + keccak(text=d["name"]) + keccak(text=d["version"]) + word(d["chainId"]) + word(d["verifyingContract"]))


def digest(r, sep, fields=FIELDS, typ=TYPE):
    body = b"".join(keccak(text=r[n]) if t == "string" else word(r[n]) for n, t in fields)
    return "0x" + keccak(b"\x19\x01" + sep + keccak(keccak(text=typ) + body)).hex()


def signed_by(dg, sig, who, off=(), name="sig"):
    """65-byte r || s || v, low-s, recovering to who. ERC-1271 is not evaluated."""
    s = b(sig)
    if len(s) != 65: return False
    if int.from_bytes(s[32:64], "big") > HALF_N and name + "_low_s" not in off: return False
    try: got = keys.Signature(s[:64] + bytes([s[64] % 27])).recover_public_key_from_msg_hash(b(dg)).to_address()
    except Exception: return False
    return got.lower() == who.lower() or name + "_signer" in off


def independent(r):
    e = r["evaluator"].lower()
    return not zero(e) and e != r["client"].lower() and e != r["provider"].lower()


def structure(r, off=()):
    """Structural validity 1-8; the error name, or None when valid."""
    v = VERDICT[r["verdict"]]
    if zero(r["evaluator"]) and "s2_evaluator" not in off: return "InvalidEvaluator"
    if zero(r["targetContract"]) and "s2_target" not in off: return "InvalidBinding"
    if v in ("PASS", "FAIL") and zero(r["evidenceRoot"]) and "s3_evidence" not in off: return "EvidenceRequired"
    if v == "PASS" and zero(r["deliverableHash"]) and "s3_deliverable" not in off: return "InvalidBinding"
    if v == "PASS" and r["validUntil"] <= r["observedAt"] and "s3_window" not in off: return "InvalidFreshness"
    if v in ("PASS", "FAIL", "ABSTAIN") and zero(r["criteriaHash"]) and "s4_criteria" not in off: return "InvalidBinding"
    if v in ("PASS", "FAIL") and zero(r["evidenceRuleHash"]) and "s5_rule" not in off: return "InvalidBinding"
    if v in ("PASS", "FAIL") and r["observationFinality"] == 0 and "s5_finality" not in off: return "InvalidBinding"
    if r["observationFinality"] > 2 and "s5_range" not in off: return "InvalidBinding"
    if r["validUntil"] and r["validUntil"] <= r["observedAt"] and "s6_validUntil" not in off: return "InvalidFreshness"
    if r["reviewDeadline"] and r["reviewDeadline"] <= r["observedAt"] and "s6_deadline" not in off: return "InvalidFreshness"
    if not independent(r) and r["independence"] != 1 and "s7_independence" not in off: return "InvalidIndependence"
    if v == "PASS" and r["independence"] == 0 and "s8_unspecified" not in off: return "InvalidIndependence"
    return None


def binding(r, c, domain_chain, off=()):
    if c["expectedChainId"] != domain_chain and "b_chain" not in off: return "DomainChainMismatch"
    for f, e in (("targetContract", "expectedTargetContract"), ("subjectId", "expectedSubjectId"), ("criteriaHash", "expectedCriteriaHash"),
                 ("deliverableHash", "expectedDeliverableHash"), ("evidenceRuleHash", "expectedEvidenceRuleHash")):
        if e in c and r[f].lower() != c[e].lower() and "b_" + f not in off: return "BindingMismatch"
    return None


def attestation(r, c, sep, off=()):
    """Why a presented IndependenceAttestation does not satisfy the policy, or None when it does (conditions 1-5)."""
    a = c.get("attestation")
    if not a: return "ATTESTATION_MISSING"
    s = a["signed"]; who = s["attester"].lower()
    if zero(who) and "a1_zero" not in off: return "ATTESTER_NOT_TRUSTED"
    if who == r["evaluator"].lower() and "a1_evaluator" not in off: return "ATTESTER_IS_EVALUATOR"
    if who not in [x.lower() for x in c["policy"].get("trustedAttesters", [])] and "a1_trusted" not in off: return "ATTESTER_NOT_TRUSTED"
    if not signed_by(digest(s, sep, A_FIELDS, A_TYPE), a["signature"], who, off, "a2"): return "ATTESTATION_SIGNATURE_INVALID"
    for f in ("requestId", "targetContract", "subjectId", "evaluator", "client", "provider"):
        if s[f].lower() != r[f].lower() and "a3_" + f not in off: return "ATTESTATION_BINDING_MISMATCH"
    if s["validUntil"] <= s["attestedAt"] and "a4_window" not in off: return "ATTESTATION_EXPIRED"
    if c["now"] < s["attestedAt"] and "a4_not_yet" not in off: return "ATTESTATION_NOT_YET_VALID"
    if c["now"] >= s["validUntil"] and "a4_expired" not in off: return "ATTESTATION_EXPIRED"
    return None


def decide(r, c, sep, chain, off=(), signature=None):
    """Effective verdict and disposition, steps 1-7, then the stored state."""
    dg = digest(r, sep); out = dict(digest=dg, isIndependent=independent(r), effectiveVerdict=None, effectiveReasonCode=None, actionAllowed=False,
                                    countsAsIndependentQualitySignal=False, fresh=r["observedAt"] <= c["now"] and (not r["validUntil"] and r["verdict"] != 1 or c["now"] < r["validUntil"]))
    if c.get("firstSeenAt") is not None and r["observedAt"] > c["firstSeenAt"]: out["fresh"] = False
    be, se = binding(r, c, chain, off), structure(r, off); out.update(bindingValid=be is None, structuralValid=se is None)
    if r["verdict"] == 0 or r["verdict"] >= len(VERDICT):
        return dict(out, effectiveVerdict="UNKNOWN", effectiveReasonCode="EVIDENCE_MISSING", disposition="HOLD")
    if be: return dict(out, disposition="REJECT", error=be)
    if signature and not signed_by(dg, signature, r["evaluator"], off, "sig"): return dict(out, disposition="REJECT", error="InvalidSignature")
    if se: return dict(out, disposition="REJECT", error=se)
    st = c.get("state", {})
    if st.get("stored") and st["storedDigest"] != dg and "i_conflict" not in off: return dict(out, disposition="REJECT", error="AttemptConflict")
    v, why, now, seen = VERDICT[r["verdict"]], (REASON[r["reasonCode"]] if r["reasonCode"] < 17 else "OTHER"), c["now"], c.get("firstSeenAt")
    if v == "PASS":
        if now < r["observedAt"] and "f_now_before_observed" not in off: v, why = "UNKNOWN", "NOT_YET_OBSERVED"
        elif seen is not None and r["observedAt"] > seen and "f_first_seen" not in off: v, why = "UNKNOWN", "NOT_YET_OBSERVED"
        elif now >= r["validUntil"] and "f_expired" not in off: v, why = "STALE", "EXPIRED"
    out.update(effectiveVerdict=v, effectiveReasonCode=why)
    if v == "FAIL": return dict(out, disposition="BLOCK")
    if v != "PASS": return dict(out, disposition="HOLD")
    if st.get("consumed") and "i_consumed" not in off: return dict(out, disposition="ALREADY_CONSUMED")
    need = c["policy"]["independenceRequirement"]; att = attestation(r, c, sep, off) if need == "attestation-required" else None
    if need != "none" and r["independence"] != 2 and "p_disclosure" not in off or need == "attestation-required" and att and "p_attestation" not in off:
        return dict(out, disposition="HOLD", effectiveReasonCode="INDEPENDENCE_REQUIRED", attestationReason=att)
    if c["policy"].get("requireFinalObservation") and r["observationFinality"] != 2 and "p_final" not in off:
        return dict(out, disposition="HOLD", effectiveReasonCode="OBSERVATION_NOT_FINAL", attestationReason=att)
    return dict(out, disposition="EXECUTE", actionAllowed=True, countsAsIndependentQualitySignal=need == "attestation-required", attestationReason=att)


def diffs(v, sep, chain, off=()):
    r, c, e = v["receipt"], v["context"], v["expected"]; sg = v.get("signature"); g = decide(r, c, sep, chain, off, sg); bad = []
    def ck(name, want, got):
        if want != got: bad.append(f"{name}: vector {want!r}, computed {got!r}")
    for k in ("digest", "structuralValid", "bindingValid", "isIndependent", "effectiveVerdict", "effectiveReasonCode", "disposition", "actionAllowed",
              "countsAsIndependentQualitySignal", "fresh"):
        if k in e: ck(k, e[k], g[k])
    err = e.get("structuralError") or e.get("rejectionReason") or (e.get("recordResult") or {}).get("error")
    ck("error", err, g.get("error"))
    a = e.get("alternativePolicyOutcome")
    if a:
        h = decide(r, dict(c, policy=a["policy"]), sep, chain, off)
        ck("other policy", (a["disposition"], a["actionAllowed"], a["reasonCode"]), (h["disposition"], h["actionAllowed"], h["effectiveReasonCode"]))
    a = e.get("attestationCheck")
    if a:
        ck("attestation", (a["valid"], a["reason"]), (g.get("attestationReason") is None, g.get("attestationReason")))
        if a["present"]: ck("attestation digest", c["attestation"]["digest"], digest(c["attestation"]["signed"], sep, A_FIELDS, A_TYPE))
    a = e.get("afterDeadline")
    if a: h = decide(r, dict(c, now=a["now"]), sep, chain, off); ck("after deadline", (a["effectiveVerdict"], a["disposition"]), (h["effectiveVerdict"], h["disposition"]))
    a = e.get("pairedReceipt")
    if a:
        h = decide(a["receipt"], dict(c, expectedCriteriaHash=a["receipt"]["criteriaHash"]), sep, chain, off)
        for k in ("digest", "bindingValid", "structuralValid", "isIndependent", "effectiveVerdict", "disposition", "actionAllowed"):
            if k in a["expected"]: ck("paired " + k, a["expected"][k], h[k])
    base = dict(c, expectedSubjectId=r["subjectId"], expectedDeliverableHash=r["deliverableHash"])
    key = {"subjectId": "expectedSubjectId", "deliverableHash": "expectedDeliverableHash", "chainId": "expectedChainId", "targetContract": "expectedTargetContract"}
    for a in c.get("replayAttempts", []):
        ck("replay " + a["change"], a["error"], decide(r, {**base, key[a["change"]]: a["value"]}, sep, chain, off).get("error"))
    a = e.get("escalation")
    if a: ck("escalation", (a["escalationURI"], a["reviewDeadline"], a["deadlinePending"]), (r["escalationURI"], r["reviewDeadline"], c["now"] < r["reviewDeadline"]))
    return bad


# Left out because no input can show them alone: a zero attester (no ECDSA key recovers to it) and validUntil > attestedAt (implied by attestedAt <= now < validUntil).
RULES = ["s2_evaluator", "s2_target", "s3_evidence", "s3_deliverable", "s3_window", "s4_criteria", "s5_rule", "s5_finality", "s5_range", "s6_validUntil",
         "s6_deadline", "s7_independence", "s8_unspecified", "b_chain", "b_targetContract", "b_subjectId", "b_criteriaHash", "b_deliverableHash",
         "b_evidenceRuleHash", "sig_signer", "sig_low_s", "f_now_before_observed", "f_first_seen", "f_expired", "i_conflict", "i_consumed", "p_disclosure",
         "p_attestation", "p_final", "a1_evaluator", "a1_trusted", "a2_signer", "a2_low_s", "a3_requestId", "a3_targetContract", "a3_subjectId",
         "a3_evaluator", "a3_client", "a3_provider", "a4_not_yet", "a4_expired"]

if __name__ == "__main__":
    D = json.load(open(sys.argv[1])); V = D["vectors"]; sep = domain_separator(D["domain"]); chain = D["domain"]["chainId"]; E = D["eip712"]; A = D["independenceAttestation"]
    hx = lambda t: "0x" + keccak(text=t).hex()
    head = {"type string": TYPE == E["typeString"], "type hash": hx(TYPE) == E["typeHash"], "domain type hash": hx(DOMAIN) == E["domainTypeHash"],
            "domain separator": "0x" + sep.hex() == E["domainSeparator"], "attestation type string": A_TYPE == A["typeString"], "attestation type hash": hx(A_TYPE) == A["typeHash"]}
    for k, w in D["criteriaHashEncoding"]["workedExamples"].items():
        p = w["preimage"].encode(); head["criteria " + k] = "0x" + keccak(p).hex() == w["criteriaHash"] and len(p) == w["preimageByteLength"]
    print(head)
    R = {v["id"]: diffs(v, sep, chain) for v in V}
    for k, d in R.items(): print(k, "match" if not d else d)
    print(f"{sum(not d for d in R.values())}/{len(R)} match")
    missed = []
    for rule in RULES:
        n = [v["id"] for v in V if diffs(v, sep, chain, (rule,))]
        if not n: missed.append(rule)
        print(f"rule off {rule:24s}", "noticed by " + ", ".join(n) if n else "NOT NOTICED by any vector")
    print(f"{len(RULES) - len(missed)}/{len(RULES)} rules noticed")
    if len(sys.argv) > 2:
        X = json.load(open(sys.argv[2]))["vectors"]; ok = 0; own = 0
        for v in X:
            d = diffs(v, sep, chain); hit = [q for q in RULES if diffs(v, sep, chain, (q,))]; ok += not d; own += [q for q in hit if q != "p_attestation"] == [v["rule"]]
            print(v["id"], "match" if not d else d, "| noticed when off:", ", ".join(hit))
        print(f"{ok}/{len(X)} extra inputs match, {own}/{len(X)} noticed by their own rule only (p_attestation, the gate over all a-rules, aside); both files together notice "
              f"{len(RULES) - len(set(missed) - {v['rule'] for v in X})}/{len(RULES)} rules")
    print("signed receipts:", [v["id"] for v in V if "signature" in v], "| signed attestations:", [v["id"] for v in V if v["context"].get("attestation")])
