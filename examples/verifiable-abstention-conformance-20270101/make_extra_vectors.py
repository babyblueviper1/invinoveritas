#!/usr/bin/env python3
"""Writes extra-vectors.json: one input for each rule of the v3 draft that none of its 38 vectors notices.
Usage: python3 make_extra_vectors.py verdict-vectors-v3.json > extra-vectors.json
Every key below is a synthetic test key already published in the draft package. They hold no funds."""
import copy, json, sys
from eth_keys import keys
import check_verifiable_abstention_v3 as C

D = json.load(open(sys.argv[1])); V = {v["id"]: v for v in D["vectors"]}; SEP = C.domain_separator(D["domain"]); N = 2 * C.HALF_N + 1
KEY = lambda h: keys.PrivateKey(bytes.fromhex(h * 32)); EVALUATOR, ATTESTER, OTHER = KEY("44"), KEY("11"), KEY("22"); out = []


def sign(dg, key, high=False):
    s = key.sign_msg_hash(C.b(dg)); r_, s_, v_ = s.r, s.s, s.v
    if high: s_, v_ = N - s_, 1 - v_
    return "0x" + r_.to_bytes(32, "big").hex() + s_.to_bytes(32, "big").hex() + f"{v_:02x}"


def receipt(rule, name, change=None, key=EVALUATOR, high=False, **want):
    """from V29, the signed PASS at now == observedAt"""
    v = copy.deepcopy(V["V29"]); r, c = v["receipt"], v["context"]; r.update(change or {}); dg = C.digest(r, SEP)
    for a, b in (("criteriaHash", "expectedCriteriaHash"), ("deliverableHash", "expectedDeliverableHash")): c[b] = r[a]
    e = dict(digest=dg, disposition="REJECT", actionAllowed=False, effectiveVerdict=None, effectiveReasonCode=None, countsAsIndependentQualitySignal=False, **want)
    out.append(dict(id=f"X{len(out) + 1:02d}", rule=rule, name=name, receipt=r, context=c, signature=sign(dg, key, high), expected=e))


def attest(rule, name, reason, change=None, key=ATTESTER, high=False):
    """from V32, a PASS under attestation-required with a trusted attester's statement"""
    v = copy.deepcopy(V["V32"]); a = v["context"]["attestation"]; a["signed"].update(change or {}); a["digest"] = C.digest(a["signed"], SEP, C.A_FIELDS, C.A_TYPE)
    a["signature"] = sign(a["digest"], key, high)
    e = dict(digest=v["expected"]["digest"], structuralValid=True, bindingValid=True, effectiveVerdict="PASS", effectiveReasonCode="INDEPENDENCE_REQUIRED", disposition="HOLD",
             actionAllowed=False, countsAsIndependentQualitySignal=False, attestationCheck=dict(present=True, valid=False, reason=reason))
    out.append(dict(id=f"X{len(out) + 1:02d}", rule=rule, name=name, receipt=v["receipt"], context=v["context"], expected=e))


receipt("s5_rule", "PASS with evidenceRuleHash = 0", dict(evidenceRuleHash="0x" + "00" * 32), structuralValid=False, bindingValid=True, structuralError="InvalidBinding")
receipt("s5_finality", "PASS with observationFinality UNSPECIFIED", dict(observationFinality=0), structuralValid=False, bindingValid=True, structuralError="InvalidBinding")
receipt("s5_range", "PASS with observationFinality = 3", dict(observationFinality=3), structuralValid=False, bindingValid=True, structuralError="InvalidBinding")
receipt("sig_signer", "receipt signed by a key that is not its evaluator", key=OTHER, rejectionReason="InvalidSignature")
receipt("sig_low_s", "the evaluator's own signature in its high-s form", high=True, rejectionReason="InvalidSignature")
attest("a2_signer", "attestation naming a trusted attester, signed by another key", "ATTESTATION_SIGNATURE_INVALID", key=OTHER)
attest("a2_low_s", "the attester's own signature in its high-s form", "ATTESTATION_SIGNATURE_INVALID", high=True)
attest("a3_requestId", "attestation for another requestId", "ATTESTATION_BINDING_MISMATCH", dict(requestId="0x" + "ab" * 32))
for f in ("targetContract", "evaluator", "client", "provider"):
    attest("a3_" + f, f"attestation for another {f}", "ATTESTATION_BINDING_MISMATCH", {f: "0x" + "ab" * 20})
now = V["V32"]["context"]["now"]
attest("a4_not_yet", "attestation used one second before attestedAt", "ATTESTATION_NOT_YET_VALID", dict(attestedAt=now + 1))
json.dump(dict(description="One input per rule that no v3 vector notices. Same layout and domain as verdict-vectors-v3.json. Error names not fixed by the draft: "
               "InvalidSignature, ATTESTATION_SIGNATURE_INVALID, ATTESTATION_NOT_YET_VALID.", vectors=out), sys.stdout, indent=1)
print()
