#!/usr/bin/env python3
"""Rebuilds vectors.json, buyer_list.json and policy_fetch.json. Needs the `cryptography` package for signing. The addresses, sites and keys are made up;
the private keys are the sha256 of a public string, so never trust them. Nothing here was settled."""
import base64, copy, hashlib, json, math
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from check import CONTEXT, digest, jcs, thumbprint

test_key = lambda name: Ed25519PrivateKey.from_private_bytes(hashlib.sha256(f"receipt-first test key {name}".encode()).digest())
jwk = lambda k, kid: {"kty": "OKP", "crv": "Ed25519", "kid": kid, "x": base64.urlsafe_b64encode(k.public_key().public_bytes_raw()).decode().rstrip("=")}
sign = lambda r, k: "0x" + k.sign(bytes.fromhex(digest(bare(r))[2:])).hex()
K1, K2 = test_key("1"), test_key("2")
JWKS = {"keys": [jwk(K1, "key-1")]}
POLICY = {"intentBinding": {"comparisons": [["resource", "resource", "equals"], ["network", "network", "equals"], ["asset", "asset", "equals"], ["payTo", "payTo", "equals"], ["maxAmount", "amount", "at_least"]]}}
PSL = ["com", "io", "uk", "co.uk", "github.io"]      # rules copied from publicsuffix.org; "example" is not on the list
PIN = "sha256:" + digest(POLICY)[2:]

A = lambda b: "0x" + b * 20
URL = "https://seller.example/data"
acc = {"scheme": "exact", "network": "eip155:8453", "asset": A("a1"), "payTo": A("b2"), "amount": "10000", "maxTimeoutSeconds": 300, "extra": {"name": "USD Coin", "version": "2"}}
base = {"version": "1", "mode": "receipt_first_eip3009_nonce", "issuer": "https://checker.example", "payer": A("c3"), "resource": URL, "termsHash": digest(acc), "verdict": "approve",
        "standing": {"outcome": "pass"}, "intentBinding": {"outcome": "pass", "policyVersion": PIN}, "payToProof": {"outcome": "absent"}, "checkedAt": 1798300000, "expiry": 1798300300, "alg": "Ed25519", "keyId": "key-1"}
bare = lambda r: {k: v for k, v in r.items() if k != "signature"}


def case(name, expect, why, receipt=None, accepted=None, nonce=None, settled=1798300060, requested=URL, jwks=JWKS, policy=POLICY, psl=PSL, **auth):
    r, a = dict(receipt or base), accepted or acc
    if "signature" not in r: r["signature"] = sign(r, K1)
    return {"name": name, "expect": expect, "why": why, "receipt": r, "accepted": a, "requestedUrl": requested, "settledAt": settled, "jwks": jwks, "policyObject": policy, "publicSuffixes": psl,
            "authorization": {"from": A("c3"), "to": A("b2"), "value": "10000", "validAfter": "0", "validBefore": "1798300300", "nonce": nonce or digest(bare(r)), **auth}}


def w(**k):
    r = copy.deepcopy(base); r.update(k); return r


rich = w(note="example.v1", evidenceHashes=["0x" + "11" * 32])
used = "0x" + "5e" * 32
no = lambda *ks: {k: v for k, v in base.items() if k not in ks}
priced = {**acc, "extra": {**acc["extra"], "totalUsd": 0.006999999999999999, "rate": 1e-7}}
site = lambda name, expect, why, issuer, url: case(name, expect, why, w(issuer=issuer, resource=url), requested=url)


def lost(field, expect, why):
    c = case("authorization_without_" + field, expect, why); del c["authorization"][field]; return c


def without(key):
    c = case("context_without_" + key, "MISSING_FIELD", "the verifier's own input is absent"); del c[key]; return c


def fetched(name, expect, why, body):
    c = case(name, expect, why); del c["policyObject"]; return {**c, "policyBody": body}


def careless(o, written):
    """The digest a checker gets when it writes `written` where the value marked "@" is, instead of refusing."""
    return "0x" + hashlib.sha256(jcs(o).replace(b'"@"', written.encode())).hexdigest()


def bad_terms(name, why, value, written):
    terms = lambda v: {**acc, "extra": {**acc["extra"], "limit": v}}
    return case(name, "NOT_CANONICAL", why, w(termsHash=careless(terms("@"), written)), accepted=terms(value))


def bad_receipt(name, why, value):
    r = w(note="@"); r["signature"] = sign(r, K1)
    return case(name, "NOT_CANONICAL", why, {**r, "note": value}, nonce=used)


def partial(name, field, why, **auth):
    t = {k: v for k, v in acc.items() if k != field}
    return case(name, "PAYMENT_NOT_TERMS", why, w(termsHash=digest(t)), accepted=t, **auth)


C = [
    case("bound", "BOUND", "every required field; the nonce is the receipt's digest"),
    case("extra_fields_covered", "BOUND", "extra fields are allowed and the digest covers them", rich),
    case("key_order_ignored", "BOUND", "same receipt with its keys reordered", dict(reversed(list(rich.items()))), nonce=digest(bare(rich))),
    case("decimal_in_terms", "BOUND", "some live sellers put decimals in the accepted terms; both sides must write the numbers the JCS way", w(termsHash=digest(priced)), accepted=priced),
    case("backfilled_stated_digest", "NONCE_NOT_RECEIPT_DIGEST", "receipt written after settlement that names the used nonce as its own digest; a checker that trusts the stated value accepts it", w(receiptDigest=used), nonce=used),
    case("nonce_in_receipt", "NONCE_IN_RECEIPT", "nonce-first receipt offered as receipt-first; it does not show it came before the payment", w(nonce=used), nonce=used),
    case("mode_2_label", "WRONG_MODE", "the receipt says it is nonce-first", w(mode="nonce_first_fallback")),
    case("verdict_changed", "NONCE_NOT_RECEIPT_DIGEST", "a deny edited to approve after the payment", nonce=digest(bare(w(verdict="deny")))),
    case("extra_field_changed", "NONCE_NOT_RECEIPT_DIGEST", "an optional field edited afterwards; a digest over a fixed list of fields would miss it", w(note="example.v2"), nonce=digest(bare(w(note="example.v1")))),
    case("issuer_changed", "NONCE_NOT_RECEIPT_DIGEST", "another verifier puts its name on the receipt afterwards", w(issuer="https://other-checker.example"), nonce=digest(bare(base))),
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
    case("intent_failed", "EVIDENCE_FAILED", "approve although the recipient is not the one the buyer named", w(intentBinding={"outcome": "fail", "policyVersion": PIN})),
    case("payto_mismatch", "PAYTO_FAILED", "the site publishes a different wallet", w(payToProof={"outcome": "mismatch"})),
    case("payto_unchecked", "BOUND", "the lookup never ran, and the receipt says so instead of claiming the seller has no record", w(payToProof={"outcome": "unchecked"})),
    case("payto_unknown_value", "PAYTO_FAILED", "a value outside the six outcomes", w(payToProof={"outcome": "fine"})),
    case("authorization_outlives_receipt", "AUTHORIZATION_OUTLIVES_RECEIPT", "the signed payment stays usable after the receipt expires", validBefore="1798300301"),
    case("after_expiry", "OUTSIDE_RECEIPT_WINDOW", "settled after the receipt expired", settled=1798300301),
    case("signed_by_another_key", "BAD_SIGNATURE", "names key-1, signed with a key the issuer does not publish", {**base, "signature": sign(base, K2)}),
    case("signed_the_hex_text", "BAD_SIGNATURE", "signed the 66 characters of the digest instead of its 32 bytes", {**base, "signature": "0x" + K1.sign(digest(base).encode()).hex()}),
    case("signature_uppercase", "BAD_SIGNATURE", "right signature, uppercase hex", {**base, "signature": "0x" + sign(base, K1)[2:].upper()}),
    case("missing_key_id", "MISSING_FIELD", "no key named", no("keyId")),
    case("key_not_published", "KEY_NOT_PUBLISHED", "the key that signed is gone from the issuer's list; it has to stay there for the retention window", jwks={"keys": [jwk(K2, "key-2")]}),
    case("key_wrong_type", "KEY_NOT_PUBLISHED", "the id exists but is not an Ed25519 key", jwks={"keys": [{"kty": "EC", "crv": "P-256", "kid": "key-1", "x": "AA", "y": "AA"}]}),
    case("other_algorithm_named", "WRONG_ALGORITHM", "the receipt names another algorithm", w(alg="ES256K")),
    case("issuer_is_an_address", "ISSUER_NOT_ORIGIN", "an address has no key list to look up", w(issuer=A("f6"))),
    case("issuer_plain_http", "ISSUER_NOT_ORIGIN", "the key list could be swapped on the way", w(issuer="http://checker.example")),
    case("issuer_with_path", "ISSUER_NOT_ORIGIN", "a path would let any page on a shared host act as an issuer", w(issuer="https://checker.example/user")),
    case("policy_missing", "POLICY_NOT_PINNED", "intentBinding says pass and does not say what was compared", w(intentBinding={"outcome": "pass"})),
    case("policy_is_a_label", "POLICY_NOT_PINNED", "a version label can be republished with other rules", w(intentBinding={"outcome": "pass", "policyVersion": "1.2"})),
    case("policy_replaced", "POLICY_MISMATCH", "the issuer now serves fewer comparisons than the receipt was signed under", policy={"intentBinding": {"comparisons": [["network", "network", "equals"]]}}),
    case("policy_not_served", "POLICY_UNAVAILABLE", "the rules the receipt names cannot be fetched any more", policy=None),
    case("missing_algorithm", "MISSING_ALGORITHM", "alg is required; a verifier with another default would check something else", no("alg")),
    case("key_retired_still_published", "BOUND", "the issuer signs with key-2 now and keeps key-1 in the list", jwks={"keys": [jwk(K2, "key-2"), jwk(K1, "key-1")]}),
    case("key_id_reassigned", "BAD_SIGNATURE", "key-1 now names another key", jwks={"keys": [jwk(K2, "key-1")]}),
    case("seller_is_the_issuer", "ISSUER_IS_SELLER", "the seller hosts the key list and signs its own approval", w(issuer="https://seller.example")),
    case("seller_other_port", "ISSUER_IS_SELLER", "same host on another port", w(issuer="https://seller.example:8443")),
    site("seller_host_in_capitals", "ISSUER_IS_SELLER", "host names do not depend on case", "https://seller.example", "https://Seller.Example/data"),
    case("seller_subdomain", "ISSUER_IS_SELLER", "another origin, the same owner", w(issuer="https://approve.seller.example")),
    site("seller_parent_domain", "ISSUER_IS_SELLER", "the paid host is the subdomain", "https://seller.example", "https://api.seller.example/data"),
    site("seller_subdomain_two_part_suffix", "ISSUER_IS_SELLER", "the owner is seller-name.co.uk", "https://approve.seller-name.co.uk", "https://seller-name.co.uk/data"),
    site("two_owners_two_part_suffix", "BOUND", "a test on the last two labels would call both co.uk", "https://checker-name.co.uk", "https://seller-name.co.uk/data"),
    site("two_owners_shared_host", "BOUND", "github.io is a public suffix, so these are two owners", "https://checker-name.github.io", "https://seller-name.github.io/data"),
    case("lookalike_of_seller", "BOUND", "the owner is other.example, not the seller, so a prefix test would be wrong; only the buyer's own list of issuers stops an unknown one", w(issuer="https://seller.example.other.example")),
    site("same_address", "ISSUER_IS_SELLER", "IP addresses are compared whole", "https://192.0.2.10", "https://192.0.2.10/data"),
    lost("from", "PAYER_MISMATCH", "nobody is named as the payer"),
    lost("to", "PAYMENT_NOT_TERMS", "no recipient to compare with the terms"),
    lost("value", "PAYMENT_NOT_TERMS", "no amount to compare with the terms"),
    lost("validBefore", "AUTHORIZATION_OUTLIVES_RECEIPT", "without an end the payment is not shown to stop at the receipt's expiry; a verifier that skips the test accepts it"),
    lost("nonce", "NONCE_NOT_RECEIPT_DIGEST", "nothing ties the payment to the receipt"),
    case("valid_before_null", "AUTHORIZATION_OUTLIVES_RECEIPT", "present but null", validBefore=None),
    case("valid_before_empty", "AUTHORIZATION_OUTLIVES_RECEIPT", "an empty string read as the number 0 would pass", validBefore=""),
    site("two_addresses_same_ending", "BOUND", "an address has no owner to read from its last two parts", "https://192.0.2.10", "https://198.51.2.10/data"),
    bad_terms("terms_whole_number_too_large", "2^53 + 1 in the accepted terms; JSON.parse reads 2^53, and a checker that hashes that finds a matching termsHash", 2 ** 53 + 1, "9007199254740992"),
    bad_terms("terms_number_not_finite", "1e400 in the accepted terms; JSON.parse reads Infinity, JSON.stringify writes null, and that termsHash matches", float("inf"), "null"),
    bad_receipt("receipt_whole_number_too_large", "in the receipt itself, with a nonce that is wrong as well; the number is reported first", 2 ** 53 + 1),
    bad_receipt("receipt_unpaired_surrogate", "a string that is not valid Unicode has no JCS form", "\ud800"),
    case("keys_ordered_by_utf16", "BOUND", "JCS sorts keys by UTF-16 unit, so U+1F600 comes before U+FB33; sorting by code point gives another digest", w(**{"\ufb33": 1, "\U0001f600": 2})),
    case("issuer_default_port", "ISSUER_NOT_ORIGIN", "an origin does not name port 443 for https; a pattern for host and digits accepts it", w(issuer="https://checker.example:443")),
    case("issuer_port_out_of_range", "ISSUER_NOT_ORIGIN", "there is no port 99999", w(issuer="https://checker.example:99999")),
    case("issuer_other_port", "BOUND", "any other port is part of the origin", w(issuer="https://checker.example:8443")),
    case("issuer_address_as_one_number", "ISSUER_NOT_ORIGIN", "a URL parser reads 192.0.2.10, so the origin is written that way", w(issuer="https://3221225994")),
    site("seller_address_as_one_number", "ISSUER_IS_SELLER", "the paid site is the same address in another notation", "https://192.0.2.10", "https://3221225994/data"),
    site("seller_host_percent_encoded", "ISSUER_IS_SELLER", "a URL parser reads seller.example", "https://seller.example", "https://%73eller.example/data"),
    case("issuer_ipv6", "BOUND", "an IPv6 origin in its short form", w(issuer="https://[2001:db8::1]")),
    case("issuer_ipv6_mapped", "BOUND", "a mapped IPv4 address is written in hex groups; Python's .exploded gives it a dotted tail in newer versions", w(issuer="https://[::ffff:c000:280]")),
    case("issuer_ipv6_mapped_dotted", "ISSUER_NOT_ORIGIN", "the same address with a dotted tail; a URL parser writes [::ffff:c000:280]", w(issuer="https://[::ffff:192.0.2.128]")),
    case("issuer_ipv6_long", "ISSUER_NOT_ORIGIN", "the same address as 2001:db8::1, not shortened", w(issuer="https://[2001:db8:0:0:0:0:0:1]")),
    case("algorithm_false", "WRONG_ALGORITHM", "present but not a name; only absent, null and the empty string count as missing", w(alg=False)),
    case("missing_algorithm_and_expiry", "MISSING_FIELD", "alg has its own code, which comes later; another missing field is reported first", no("alg", "expiry")),
    case("terms_hash_uppercase", "TERMS_MISMATCH", "the right hash in uppercase hex; the text requires lowercase", w(termsHash="0x" + digest(acc)[2:].upper())),
    partial("terms_without_payto", "payTo", "the seller's terms name no recipient; a checker that reads the field without looking stops with an error"),
    partial("terms_without_amount", "amount", "the seller's terms name no amount"),
    partial("terms_without_payto_word", "payTo", "no recipient in the terms, and the payment names the word a careless checker writes for a missing value", to="undefined"),
    case("valid_before_is_a_list", "AUTHORIZATION_OUTLIVES_RECEIPT", "a list holding one early time; JavaScript writes [1] as the text 1", validBefore=[1]),
    case("settled_before_check", "OUTSIDE_RECEIPT_WINDOW", "settled one second before the check the receipt describes", settled=1798299999),
    case("expiry_is_a_word", "MISSING_FIELD", "a signed receipt whose end is not a time; a checker that converts it stops with an error", w(expiry="soon")),
    case("checked_at_is_a_word", "MISSING_FIELD", "the same for the time of the check", w(checkedAt="abc")),
    case("expiry_is_a_string", "MISSING_FIELD", "digits in quotes are not a JSON number", w(expiry="1798300300")),
    case("checked_at_is_a_string", "MISSING_FIELD", "the same for the time of the check", w(checkedAt="1798300000")),
    case("expiry_has_a_fraction", "MISSING_FIELD", "one checker rounds it down and another does not", w(expiry=1798300300.5)),
    case("checked_at_is_true", "MISSING_FIELD", "true counts as the number 1 in some languages", w(checkedAt=True)),
    case("expiry_with_a_decimal_point", "BOUND", "1798300300.0 is the same number and has the same canonical form", w(expiry=1798300300.0)),
    case("settled_at_is_a_word", "MISSING_FIELD", "the verifier has no settlement time to compare", settled="soon"),
    case("settled_at_is_a_string", "MISSING_FIELD", "digits in quotes are not a JSON number", settled="1798300060"),
    case("settled_at_has_a_fraction", "MISSING_FIELD", "block times are whole seconds", settled=1798300060.5),
    case("settled_at_is_null", "MISSING_FIELD", "a checker that reads null as 0 calls it out of the window", settled=None),
    without("settledAt"), *[without(k) for k in CONTEXT],
    {**without("settledAt"), "name": "context_before_receipt", "why": "the receipt also contains a nonce, which has its own code; the context is looked at first", "receipt": {**base, "nonce": used, "signature": "0x" + "00" * 64}},
    {**case("accepted_is_null", "TERMS_MISMATCH", "present but null is not absent; null has a digest, and it is not the one in the receipt"), "accepted": None},
    {**case("authorization_is_null", "NONCE_NOT_RECEIPT_DIGEST", "present but null: there is no nonce to match"), "authorization": None},
    case("requested_url_is_null", "RESOURCE_MISMATCH", "present but null: it is not the resource in the receipt", requested=None),
]
big = {**acc, "amount": "9007199254740992"}
C += [      # six cases that were in proposed.json until the text named their results, and an infinite settlement time
    case("suffix_list_null", "BOUND", "no Public Suffix List loaded: only its default rule applies", psl=None),
    case("suffix_list_null_same_owner", "ISSUER_IS_SELLER", "the default rule still finds the seller's own subdomain", w(issuer="https://approve.seller.example"), psl=None),
    case("suffix_list_null_shared_suffix", "ISSUER_IS_SELLER", "two owners on github.io; without the list they cannot be told apart, so the payment is refused", w(issuer="https://a.github.io", resource="https://b.github.io/data"), requested="https://b.github.io/data", psl=None),
    case("value_rounds_to_amount", "PAYMENT_NOT_TERMS", "2^53 + 1 as a number; JSON.parse in JavaScript reads it as 2^53, which is the amount in the terms", w(termsHash=digest(big)), accepted=big, value=2 ** 53 + 1),
    case("value_too_large_as_a_number", "PAYMENT_NOT_TERMS", "the right amount as a number of 2^53; a JavaScript checker cannot tell it from the case above, so both are refused and larger amounts are sent as strings", w(termsHash=digest(big)), accepted=big, value=2 ** 53),
    case("value_large_as_a_string", "BOUND", "the same amount as a string", w(termsHash=digest(big)), accepted=big, value="9007199254740992"),
    case("settled_at_infinite", "OUTSIDE_RECEIPT_WINDOW", "1e400 is valid JSON and parsers read it as infinity, which is after every expiry", settled=math.inf),
    case("settled_at_minus_infinite", "OUTSIDE_RECEIPT_WINDOW", "-1e400, which is before every check", settled=-math.inf),
]

# by AgenticFinanceGraph, x402 pull request 4953: an issuer may name the checks behind `standing`
listed = {"outcome": "pass", "checks": ["payto_spendable", "payto_keeps_payment"]}
renamed = {"outcome": "pass", "checks": ["payto_spendable", "payto_network_matches_payment"]}
C += [
    case("standing_names_its_checks", "BOUND", "standing may list the checks behind it; the digest covers the list, and a verifier does not judge it", w(standing=listed)),
    case("standing_check_renamed", "NONCE_NOT_RECEIPT_DIGEST", "one name in the list changed after the payment was signed", w(standing=renamed), nonce=digest(bare(w(standing=listed)))),
]

# by minia2auk, x402 pull request 4953: what the two checkers already do and no case showed
numbers = {**acc, "payTo": 123, "amount": 456}
C += [
    case("payer_is_not_an_address", "BOUND", "payer and authorization.from are the same text; the verifier compares them and does not check the address format", w(payer="not-an-address"), **{"from": "not-an-address"}),
    case("sides_are_numbers", "BOUND", "recipient and amount are the same whole numbers on both sides; compared, not checked for format", w(termsHash=digest(numbers)), accepted=numbers, to=123, value=456),
    case("standing_checks_is_a_string", "BOUND", "checks is a string and not a list; a verifier does not look at its type", w(standing={"outcome": "pass", "checks": "payto_spendable"})),
]
doc = {"about": "Mode 1 (receipt-first) for exact/EIP-3009, following the text in x402 issue 4932 as of 2026-12-28 00:44Z, with cases added since for x402 pull request 4953; two are for the optional standing.checks proposed there on 2027-01-01, and the last three show what the checkers compare without validating. Draft, not adopted. Keys, sites and addresses are made up.",
       "receiptDigest": "0x + sha256(JCS(receipt without signature))", "cases": C}
Path(__file__).with_name("vectors.json").write_text(json.dumps(doc, indent=1).replace(": Infinity", ": 1e400").replace(": -Infinity", ": -1e400") + "\n")

T = lambda *ks: [thumbprint(k.public_key().public_bytes_raw()) for k in ks]


def buyer(name, expect, why, accepted, signer=K1, kid="key-1", publishes=((K1, "key-1"),), **f):
    r = w(keyId=kid, **f); r["signature"] = sign(r, signer)
    return {**case(name, expect, why, r, jwks={"keys": [jwk(*p) for p in publishes]}), "acceptedKeys": accepted}


L = [
    buyer("listed_key", "BOUND", "the key that signed is on the buyer's list", T(K1)),
    buyer("no_list", "BOUND", "no list given: the receipt holds together, and the buyer still has to decide about the issuer", None),
    buyer("empty_list", "ISSUER_NOT_ALLOWED", "the buyer accepts nobody; an empty list is not the same as no list", []),
    buyer("handover_same_key_id", "ISSUER_NOT_ALLOWED", "same host, new owner, new key under the old id; a list of domains or of key ids accepts it", T(K1), K2, publishes=((K2, "key-1"),)),
    buyer("handover_new_key_id", "ISSUER_NOT_ALLOWED", "same host, new owner, who keeps the old public key in the list next to the new one", T(K1), K2, "key-2", ((K2, "key-2"), (K1, "key-1"))),
    buyer("rotation_not_accepted_yet", "ISSUER_NOT_ALLOWED", "the same owner changed keys; byte for byte the same input as handover_new_key_id, so the result has to be the same", T(K1), K2, "key-2", ((K2, "key-2"), (K1, "key-1"))),
    buyer("rotation_accepted", "BOUND", "the buyer added the new key", T(K1, K2), K2, "key-2", ((K2, "key-2"), (K1, "key-1"))),
    buyer("old_receipt_after_rotation", "BOUND", "signed with the old key, which is still published and still on the buyer's list", T(K1, K2), publishes=((K2, "key-2"), (K1, "key-1"))),
    buyer("key_moved_to_another_host", "BOUND", "the list names keys, not hosts: whoever holds the accepted key is accepted, also after a sale that includes the private key", T(K1), issuer="https://new-name.example"),
    buyer("lookalike_not_listed", "ISSUER_NOT_ALLOWED", "lookalike_of_seller from vectors.json, stopped by the buyer's list", T(K1), K2, publishes=((K2, "key-1"),), issuer="https://seller.example.other.example"),
    buyer("seller_with_listed_key", "ISSUER_IS_SELLER", "being on the list does not let a seller approve itself", T(K1), issuer="https://seller.example"),
    buyer("listed_key_published_by_a_stranger", "BAD_SIGNATURE", "another host publishes the accepted public key but cannot sign with it", T(K1), K2, issuer="https://stranger.example"),
    buyer("list_is_a_string", "ISSUER_NOT_ALLOWED", "the right thumbprint, but not in a list; a search inside the string finds it", T(K1)[0]),
    buyer("list_is_a_number", "ISSUER_NOT_ALLOWED", "not a list; a checker that searches it without looking stops with an error", 5),
    buyer("list_is_true", "ISSUER_NOT_ALLOWED", "not a list, and not a way to say that every issuer is accepted", True),
    buyer("list_is_an_object", "ISSUER_NOT_ALLOWED", "the right thumbprint as a member name; some languages find it there", {T(K1)[0]: True}),
]
doc = {"about": "The buyer's own list of issuer keys, as RFC 7638 thumbprints, applied after a Mode 1 receipt has passed every check in vectors.json. Proposed in x402 issue 4932 on 2026-12-28; not part of the frozen text. Keys, sites and addresses are made up.", "cases": L}
Path(__file__).with_name("buyer_list.json").write_text(json.dumps(doc, indent=1) + "\n")

F = [
    fetched("policy_pretty_printed", "BOUND", "the bytes served are not canonical and have another hash; the digest is of the parsed value", json.dumps(POLICY, indent=2)),
    fetched("policy_not_json", "POLICY_MISMATCH", "a 200 response with an error page", "<html>not found</html>"),
    fetched("policy_other_json", "POLICY_MISMATCH", "a 200 response with another policy", "{}"),
    fetched("policy_body_null", "POLICY_UNAVAILABLE", "a 200 response whose JSON is null", "null"),
]
doc = {"about": "What a verifier makes of the policy it fetched. policyBody is the text of a 200 response and takes the place of policyObject. Section 4 of x402 pull request 4953 at d99a0b40. Keys, sites and addresses are made up.", "cases": F}
Path(__file__).with_name("policy_fetch.json").write_text(json.dumps(doc, indent=1) + "\n")

print(len(C), "+", len(L), "+", len(F), "cases")
