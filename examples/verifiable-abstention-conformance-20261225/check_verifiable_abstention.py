#!/usr/bin/env python3
"""Independent checker for the ERC-XXXX "Verifiable Abstention" v2 draft vectors (18 vectors, 2026-12-25 package).

Written from the text of erc-xxxx.md only; the author's verify-vectors.py was not read.
Usage: python3 check_verifiable_abstention.py verdict-vectors.json [witnesses.json]     (needs: pip install eth-utils eth-hash[pycryptodome])
Part 1 recomputes digests and decisions. Part 2 switches off one rule at a time and reports whether any vector notices.
"""
import json, sys
from eth_utils import keccak

VERDICT = ["NONE", "PASS", "FAIL", "UNKNOWN", "STALE", "ABSTAIN", "HOLD"]
REASON = ["NONE", "OK", "MISMATCH", "INVALID_EVIDENCE", "EVIDENCE_MISSING", "EVIDENCE_UNREADABLE", "NOT_YET_OBSERVED", "EXPIRED",
          "NEWER_OBSERVATION_REQUIRED", "CONFLICT_OF_INTEREST", "OUT_OF_SCOPE", "POLICY_DENIED", "AWAITING_REVIEW", "CHALLENGE_WINDOW",
          "AWAITING_OBSERVATION", "INDEPENDENCE_REQUIRED"]
FIELDS = [("requestId", "bytes32"), ("attemptId", "bytes32"), ("targetContract", "address"), ("subjectId", "bytes32"),
          ("deliverableHash", "bytes32"), ("criteriaHash", "bytes32"), ("verdict", "uint8"), ("independence", "uint8"),
          ("reasonCode", "uint8"), ("observedAt", "uint64"), ("validUntil", "uint64"), ("evaluator", "address"), ("client", "address"),
          ("provider", "address"), ("evidenceRoot", "bytes32"), ("escalationURI", "string"), ("reviewDeadline", "uint64")]
TYPE = "VerdictReceipt(" + ",".join(f"{t} {n}" for n, t in FIELDS) + ")"
DOMAIN = "EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
b = lambda h: bytes.fromhex(h[2:])
word = lambda v: v.to_bytes(32, "big") if isinstance(v, int) else b(v).rjust(32, b"\0")
zero = lambda h: int(h, 16) == 0


def domain_separator(d):
    return keccak(keccak(text=DOMAIN) + keccak(text=d["name"]) + keccak(text=d["version"]) + word(d["chainId"]) + word(d["verifyingContract"]))


def digest(r, sep):
    body = b"".join(keccak(text=r[n]) if t == "string" else word(r[n]) for n, t in FIELDS)
    return "0x" + keccak(b"\x19\x01" + sep + keccak(keccak(text=TYPE) + body)).hex()


def independent(r):
    e = r["evaluator"].lower()
    return not zero(e) and e != r["client"].lower() and e != r["provider"].lower()


def structure(r, off=()):
    """Structural validity 1-7; the error name, or None when valid."""
    v = VERDICT[r["verdict"]]
    if zero(r["evaluator"]) and "s2_evaluator" not in off: return "InvalidEvaluator"
    if zero(r["targetContract"]) and "s2_target" not in off: return "InvalidBinding"
    if v in ("PASS", "FAIL") and zero(r["evidenceRoot"]) and "s3_evidence" not in off: return "EvidenceRequired"
    if v == "PASS" and zero(r["deliverableHash"]) and "s3_deliverable" not in off: return "InvalidBinding"
    if v == "PASS" and r["validUntil"] <= r["observedAt"] and "s3_window" not in off: return "InvalidFreshness"
    if v in ("PASS", "FAIL", "ABSTAIN") and zero(r["criteriaHash"]) and "s4_criteria" not in off: return "InvalidBinding"
    if r["validUntil"] and r["validUntil"] <= r["observedAt"] and "s5_validUntil" not in off: return "InvalidFreshness"
    if r["reviewDeadline"] and r["reviewDeadline"] <= r["observedAt"] and "s5_deadline" not in off: return "InvalidFreshness"
    if not independent(r) and r["independence"] != 1 and "s6_independence" not in off: return "InvalidIndependence"
    if v == "PASS" and r["independence"] == 0 and "s7_unspecified" not in off: return "InvalidIndependence"
    return None


def binding(r, c, domain_chain, off=()):
    if c["expectedChainId"] != domain_chain and "b_chain" not in off: return "DomainChainMismatch"
    for f, e in (("targetContract", "expectedTargetContract"), ("subjectId", "expectedSubjectId"), ("criteriaHash", "expectedCriteriaHash"),
                 ("deliverableHash", "expectedDeliverableHash")):
        if e in c and r[f].lower() != c[e].lower() and "b_" + f not in off: return "BindingMismatch"
    return None


def decide(r, c, sep, chain, off=(), literal_attestation=False):
    """Effective verdict and disposition, steps 1-6, then the stored state."""
    dg = digest(r, sep); out = dict(digest=dg, isIndependent=independent(r), effectiveVerdict=None, effectiveReasonCode=None, actionAllowed=False,
                                    countsAsIndependentQualitySignal=False)
    be, se = binding(r, c, chain, off), structure(r, off); out.update(bindingValid=be is None, structuralValid=se is None)
    if r["verdict"] == 0 or r["verdict"] >= len(VERDICT):
        return dict(out, effectiveVerdict="UNKNOWN", effectiveReasonCode="EVIDENCE_MISSING", disposition="HOLD")
    if be: return dict(out, disposition="REJECT", error=be)
    if se: return dict(out, disposition="REJECT", error=se)
    st = c.get("state", {})
    if st.get("stored") and st["storedDigest"] != dg and "i_conflict" not in off: return dict(out, disposition="REJECT", error="AttemptConflict")
    v, why, now, seen = VERDICT[r["verdict"]], (REASON[r["reasonCode"]] if r["reasonCode"] < 16 else "OTHER"), c["now"], c.get("firstSeenAt")
    if v == "PASS":
        if now < r["observedAt"] and "f_now_before_observed" not in off: v, why = "UNKNOWN", "NOT_YET_OBSERVED"
        elif seen is not None and r["observedAt"] > seen and "f_first_seen" not in off: v, why = "UNKNOWN", "NOT_YET_OBSERVED"
        elif now >= r["validUntil"] and "f_expired" not in off: v, why = "STALE", "EXPIRED"
    out.update(effectiveVerdict=v, effectiveReasonCode=why)
    if v == "FAIL": return dict(out, disposition="BLOCK")
    if v != "PASS": return dict(out, disposition="HOLD")
    if st.get("consumed") and "i_consumed" not in off: return dict(out, disposition="ALREADY_CONSUMED")
    need = c["policy"]["requireIndependentForAction"]
    if need and "p_independence" not in off and (r["independence"] != 2 or literal_attestation and not c.get("independenceAttestation")):
        return dict(out, disposition="HOLD", policyReason="INDEPENDENCE_REQUIRED")
    return dict(out, disposition="EXECUTE", actionAllowed=True, countsAsIndependentQualitySignal=r["independence"] == 2)


def diffs(v, sep, chain, off=(), lit=False):
    r, c, e = v["receipt"], v["context"], v["expected"]; g = decide(r, c, sep, chain, off, lit); bad = []
    def ck(name, want, got):
        if want != got: bad.append(f"{name}: vector {want!r}, computed {got!r}")
    for k in ("digest", "structuralValid", "bindingValid", "isIndependent", "effectiveVerdict", "effectiveReasonCode", "disposition", "actionAllowed",
              "countsAsIndependentQualitySignal"):
        if k in e: ck(k, e[k], g[k])
    err = e.get("structuralError") or e.get("rejectionReason") or (e.get("recordResult") or {}).get("error")
    ck("error", err, g.get("error"))
    a = e.get("alternativePolicyOutcome")
    if a:
        h = decide(r, dict(c, policy=a["policy"]), sep, chain, off, lit)
        ck("other policy", (a["disposition"], a["actionAllowed"], a["reasonCode"]), (h["disposition"], h["actionAllowed"], h.get("policyReason")))
    a = e.get("afterDeadline")
    if a: h = decide(r, dict(c, now=a["now"]), sep, chain, off, lit); ck("after deadline", (a["effectiveVerdict"], a["disposition"]), (h["effectiveVerdict"], h["disposition"]))
    a = e.get("pairedReceipt")
    if a:
        h = decide(a["receipt"], dict(c, expectedCriteriaHash=a["receipt"]["criteriaHash"]), sep, chain, off, lit)
        for k in ("digest", "bindingValid", "structuralValid", "isIndependent", "effectiveVerdict", "disposition", "actionAllowed"):
            if k in a["expected"]: ck("paired " + k, a["expected"][k], h[k])
    base = dict(c, expectedSubjectId=r["subjectId"], expectedDeliverableHash=r["deliverableHash"])
    key = {"subjectId": "expectedSubjectId", "deliverableHash": "expectedDeliverableHash", "chainId": "expectedChainId", "targetContract": "expectedTargetContract"}
    for a in c.get("replayAttempts", []):
        ck("replay " + a["change"], a["error"], decide(r, {**base, key[a["change"]]: a["value"]}, sep, chain, off, lit).get("error"))
    a = e.get("escalation")
    if a: ck("escalation", (a["escalationURI"], a["reviewDeadline"], a["deadlinePending"]), (r["escalationURI"], r["reviewDeadline"], c["now"] < r["reviewDeadline"]))
    return bad


RULES = ["s2_evaluator", "s2_target", "s3_evidence", "s3_deliverable", "s3_window", "s4_criteria", "s5_validUntil", "s5_deadline", "s6_independence",
         "s7_unspecified", "b_chain", "b_targetContract", "b_subjectId", "b_criteriaHash", "b_deliverableHash", "f_now_before_observed", "f_first_seen",
         "f_expired", "p_independence", "i_conflict", "i_consumed"]

if __name__ == "__main__":
    D = json.load(open(sys.argv[1])); V = D["vectors"]; sep = domain_separator(D["domain"]); chain = D["domain"]["chainId"]; E = D["eip712"]
    head = {"type string": TYPE == E["typeString"], "type hash": "0x" + keccak(text=TYPE).hex() == E["typeHash"],
            "domain type hash": "0x" + keccak(text=DOMAIN).hex() == E["domainTypeHash"], "domain separator": "0x" + sep.hex() == E["domainSeparator"]}
    for k, w in D["criteriaHashEncoding"]["workedExamples"].items():
        p = w["preimage"].encode(); head["criteria " + k] = "0x" + keccak(p).hex() == w["criteriaHash"] and len(p) == w["preimageByteLength"]
    print(head)
    R = {v["id"]: diffs(v, sep, chain) for v in V}
    for k, d in R.items(): print(k, "match" if not d else d)
    print(f"{sum(not d for d in R.values())}/{len(R)} match")
    lit = [v["id"] for v in V if diffs(v, sep, chain, lit=True)]
    print("differ if an independence policy also requires the separate attestation (Independence rule 3, step 5):", lit)
    for rule in RULES:
        n = [v["id"] for v in V if diffs(v, sep, chain, (rule,))]
        print(f"rule off {rule:24s}", "noticed by " + ", ".join(n) if n else "NOT NOTICED by any vector")
    print("vectors carrying a signature:", sum('"signature"' in json.dumps(v) for v in V))
    for i in ("V04", "V07"):
        v = next(x for x in V if x["id"] == i); g = decide(v["receipt"], dict(v["context"], expectedCriteriaHash=V[0]["receipt"]["criteriaHash"]), sep, chain)
        print(i, "when the consumer expects criteria A instead of 0:", g["disposition"], g.get("error"))
    if len(sys.argv) > 2:      # Pavlo Tvardovskyi's ten extra inputs (witnesses.json): one field each, with the rule on and with it off
        W = json.load(open(sys.argv[2])); sw, cw = domain_separator(W["domain"]), W["domain"]["chainId"]; good = 0; caught = {r for r in RULES if any(diffs(v, sep, chain, (r,)) for v in V)}
        for rule, w in sorted(W["cases"].items()):
            get = lambda off=(): decide(w["receipt"], w["context"], sw, cw, off)[w["field"]]
            only = [r for r in RULES if get((r,)) != get()]; ok = get() == w["expected"] and get((rule,)) == w["withoutRule"] and only == [rule]; good += ok; caught |= {rule} if ok else set()
            print(f"extra input {rule:24s}{w['field']}: {get()}, rule off: {get((rule,))}", "match" if ok else f"DIFFERENT, file says {w['expected']} / {w['withoutRule']}")
        print(f"{good}/{len(W['cases'])} extra inputs match, each noticed by its own rule only; vectors and extra inputs together notice {len(caught)}/{len(RULES)} rules")
