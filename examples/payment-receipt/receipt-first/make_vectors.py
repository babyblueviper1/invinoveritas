#!/usr/bin/env python3
"""Rebuilds vectors.json. The addresses are made up; nothing here was settled."""
import copy, json
from pathlib import Path
from check import digest

A = lambda b: "0x" + b * 20
acc = {"scheme": "exact", "network": "eip155:8453", "asset": A("a1"), "payTo": A("b2"), "amount": "10000", "resource": "https://seller.example/data"}
base = {"termsHash": digest(acc), "verdict": "approve", "payer": A("c3"), "checkedAt": 1798300000, "expiry": 1798300300}


def case(name, expect, why, receipt=None, accepted=None, nonce=None, settled=1798300060, **auth):
    r, a = receipt or base, accepted or acc
    return {"name": name, "expect": expect, "why": why, "receipt": r, "accepted": a, "settledAt": settled,
            "authorization": {"from": A("c3"), "to": A("b2"), "value": "10000", "validAfter": "0", "validBefore": "1798300300",
                              "nonce": nonce or digest({k: v for k, v in r.items() if k != "signature"}), **auth}}


def w(**k):
    r = copy.deepcopy(base); r.update(k); return r


rich = w(policyVersion="example.v1", evidenceHashes=["0x" + "11" * 32])
used = "0x" + "5e" * 32
C = [
    case("bound", "BOUND", "five required fields; the nonce is the receipt's digest"),
    case("extra_fields_covered", "BOUND", "extra fields are allowed and the digest covers them", rich),
    case("key_order_and_signature_ignored", "BOUND", "same receipt, keys reordered and a signature attached", {**dict(reversed(list(rich.items()))), "signature": "0x00"}, nonce=digest(rich)),
    case("backfilled_stated_digest", "NONCE_NOT_RECEIPT_DIGEST", "receipt written after settlement that names the used nonce as its own digest; a checker that trusts the stated value accepts it", w(receiptDigest=used), nonce=used),
    case("nonce_in_receipt", "NONCE_IN_RECEIPT", "nonce-first receipt offered as receipt-first; it does not show it came before the payment", w(nonce=used), nonce=used),
    case("verdict_changed", "NONCE_NOT_RECEIPT_DIGEST", "a reject edited to approve after the payment", nonce=digest(w(verdict="reject"))),
    case("extra_field_changed", "NONCE_NOT_RECEIPT_DIGEST", "an optional field edited afterwards; a fixed five-field digest would miss it", w(policyVersion="example.v2"), nonce=digest(w(policyVersion="example.v1"))),
    case("time_moved", "NONCE_NOT_RECEIPT_DIGEST", "checkedAt edited afterwards", w(checkedAt=1798299000), nonce=digest(base)),
    case("missing_expiry", "MISSING_FIELD", "a required field is absent", {k: v for k, v in base.items() if k != "expiry"}),
    case("other_terms", "TERMS_MISMATCH", "the receipt covers a different price than the one accepted", accepted={**acc, "amount": "20000"}, value="20000"),
    case("other_payer", "PAYER_MISMATCH", "someone else pays with this receipt", **{"from": A("d4")}),
    case("other_payee", "PAYMENT_NOT_TERMS", "the authorization pays an address the terms do not name", to=A("e5")),
    case("rejected_but_paid", "NOT_APPROVED", "correctly bound, but the check said no", w(verdict="reject")),
    case("after_expiry", "OUTSIDE_RECEIPT_WINDOW", "settled after the receipt expired", settled=1798300301),
]
doc = {"about": "Receipt-first binding for exact/EIP-3009. Draft layout, proposed in x402 issue 4932; not adopted text.",
       "receiptDigest": "0x + sha256(JCS(receipt without signature))", "cases": C}
Path(__file__).with_name("vectors.json").write_text(json.dumps(doc, indent=1) + "\n")
print(len(C), "cases")
