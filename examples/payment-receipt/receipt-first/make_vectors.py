#!/usr/bin/env python3
"""Rebuilds vectors.json. The addresses are made up; nothing here was settled."""
import copy, json
from pathlib import Path
from check import digest

A = lambda b: "0x" + b * 20
URL = "https://seller.example/data"
acc = {"scheme": "exact", "network": "eip155:8453", "asset": A("a1"), "payTo": A("b2"), "amount": "10000", "maxTimeoutSeconds": 300, "extra": {"name": "USD Coin", "version": "2"}}
base = {"version": "1", "mode": "receipt_first_eip3009_nonce", "issuer": A("f6"), "payer": A("c3"), "resource": URL, "termsHash": digest(acc), "verdict": "approve",
        "standing": {"outcome": "pass"}, "intentBinding": {"outcome": "pass"}, "payToProof": {"outcome": "absent"}, "checkedAt": 1798300000, "expiry": 1798300300, "signature": "0x00"}
bare = lambda r: {k: v for k, v in r.items() if k != "signature"}


def case(name, expect, why, receipt=None, accepted=None, nonce=None, settled=1798300060, requested=URL, **auth):
    r, a = receipt or base, accepted or acc
    return {"name": name, "expect": expect, "why": why, "receipt": r, "accepted": a, "requestedUrl": requested, "settledAt": settled,
            "authorization": {"from": A("c3"), "to": A("b2"), "value": "10000", "validAfter": "0", "validBefore": "1798300300", "nonce": nonce or digest(bare(r)), **auth}}


def w(**k):
    r = copy.deepcopy(base); r.update(k); return r


rich = w(policyVersion="example.v1", evidenceHashes=["0x" + "11" * 32])
used = "0x" + "5e" * 32
no = lambda *ks: {k: v for k, v in base.items() if k not in ks}
priced = {**acc, "extra": {**acc["extra"], "totalUsd": 0.006999999999999999, "rate": 1e-7}}
C = [
    case("bound", "BOUND", "every required field; the nonce is the receipt's digest"),
    case("extra_fields_covered", "BOUND", "extra fields are allowed and the digest covers them", rich),
    case("key_order_and_signature_ignored", "BOUND", "same receipt with its keys reordered and another signature value", {**dict(reversed(list(rich.items()))), "signature": "0x01"}, nonce=digest(bare(rich))),
    case("decimal_in_terms", "BOUND", "some live sellers put decimals in the accepted terms; both sides must write the numbers the JCS way", w(termsHash=digest(priced)), accepted=priced),
    case("backfilled_stated_digest", "NONCE_NOT_RECEIPT_DIGEST", "receipt written after settlement that names the used nonce as its own digest; a checker that trusts the stated value accepts it", w(receiptDigest=used), nonce=used),
    case("nonce_in_receipt", "NONCE_IN_RECEIPT", "nonce-first receipt offered as receipt-first; it does not show it came before the payment", w(nonce=used), nonce=used),
    case("mode_2_label", "WRONG_MODE", "the receipt says it is nonce-first", w(mode="nonce_first_fallback")),
    case("verdict_changed", "NONCE_NOT_RECEIPT_DIGEST", "a deny edited to approve after the payment", nonce=digest(bare(w(verdict="deny")))),
    case("extra_field_changed", "NONCE_NOT_RECEIPT_DIGEST", "an optional field edited afterwards; a digest over a fixed list of fields would miss it", w(policyVersion="example.v2"), nonce=digest(bare(w(policyVersion="example.v1")))),
    case("issuer_changed", "NONCE_NOT_RECEIPT_DIGEST", "another verifier puts its name on the receipt afterwards", w(issuer=A("77")), nonce=digest(bare(base))),
    case("time_moved", "NONCE_NOT_RECEIPT_DIGEST", "checkedAt edited afterwards", w(checkedAt=1798299000), nonce=digest(bare(base))),
    case("missing_expiry", "MISSING_FIELD", "a required field is absent", no("expiry")),
    case("missing_resource", "MISSING_FIELD", "no site named", no("resource")),
    case("missing_intent", "MISSING_FIELD", "approve without saying whether the recipient was the one the buyer named", no("intentBinding")),
    case("missing_payto_proof", "MISSING_FIELD", "approve without saying whether the wallet belongs to the site", no("payToProof")),
    case("other_site_same_terms", "RESOURCE_MISMATCH", "approved for one site, used at another that asks for the same terms", requested="https://other.example/data"),
    case("other_terms", "TERMS_MISMATCH", "the receipt covers a different price than the one accepted", accepted={**acc, "amount": "20000"}, value="20000"),
    case("other_payer", "PAYER_MISMATCH", "someone else pays with this receipt", **{"from": A("d4")}),
    case("other_payee", "PAYMENT_NOT_TERMS", "the authorization pays an address the terms do not name", to=A("e5")),
    case("denied_but_paid", "NOT_APPROVED", "correctly bound, but the check said no", w(verdict="deny")),
    case("warned_but_paid", "NOT_APPROVED", "warn does not permit settlement", w(verdict="warn")),
    case("unknown_verdict", "NOT_APPROVED", "a value outside the closed list; all 16 purchases in ../seller-runs carry this one", w(verdict="approve_with_concerns")),
    case("standing_failed", "EVIDENCE_FAILED", "approve on top of a failed standing check", w(standing={"outcome": "fail"})),
    case("intent_failed", "EVIDENCE_FAILED", "approve although the recipient is not the one the buyer named", w(intentBinding={"outcome": "fail"})),
    case("payto_mismatch", "PAYTO_FAILED", "the site publishes a different wallet", w(payToProof={"outcome": "mismatch"})),
    case("payto_unchecked", "BOUND", "the lookup never ran, and the receipt says so instead of claiming the seller has no record", w(payToProof={"outcome": "unchecked"})),
    case("payto_unknown_value", "PAYTO_FAILED", "a value outside the six outcomes", w(payToProof={"outcome": "fine"})),
    case("authorization_outlives_receipt", "AUTHORIZATION_OUTLIVES_RECEIPT", "the signed payment stays usable after the receipt expires", validBefore="1798300301"),
    case("after_expiry", "OUTSIDE_RECEIPT_WINDOW", "settled after the receipt expired", settled=1798300301),
]
doc = {"about": "Mode 1 (receipt-first) for exact/EIP-3009, following the text in x402 issue 4932 as of 2026-12-27. Draft, not adopted. Signatures are placeholders.",
       "receiptDigest": "0x + sha256(JCS(receipt without signature))", "cases": C}
Path(__file__).with_name("vectors.json").write_text(json.dumps(doc, indent=1) + "\n")
print(len(C), "cases")
