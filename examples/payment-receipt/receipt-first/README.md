# Receipt-first binding: test cases

Does an EIP-3009 payment commit to a check that existed before it was signed? The verifier signs a receipt, and the payer uses the receipt's digest as the authorization `nonce`. The settlement's `AuthorizationUsed(authorizer, nonce)` event then names the receipt.

```
receiptDigest = 0x + sha256(JCS(every field of the receipt except "signature"))
```

**Status:** follows the Mode 1 text in [x402 issue 4932](https://github.com/x402-foundation/x402/issues/4932) as of 2026-12-28 01:23Z, when its author froze the text and pinned the 57 cases in `vectors.json` at [f020dda](https://github.com/babyblueviper1/invinoveritas/tree/f020dda1516bda10c6a78fcf8a70fd4fadc52429/examples/payment-receipt/receipt-first). It is a draft, not adopted. `buyer_list.json` is newer and not part of the frozen text. On 2026-12-28 seven cases were added to `vectors.json` for a payment authorization with a missing, null or empty field, following section 3 of the [spec pull request](https://github.com/x402-foundation/x402/pull/4953); the first 57 are unchanged. Up to 25cab9c, `check.mjs` accepted an empty `validBefore` (it read as 0), and `check.py` crashed on a missing field instead of returning a result. Later that day five more were added for `NOT_CANONICAL`, the code the pull request added at b11d080; the first 64 are unchanged. Up to 71082ef, `check.mjs` had no such check and returned `BOUND` for two of the five, and `check.py` refused a key with a non-ASCII letter, which JCS allows. On 2026-12-29 seven more were added, five of them for issuer and site addresses that a URL parser rewrites, after [minia2auk](https://github.com/x402-foundation/x402/pull/4953) found that the two checkers disagreed on port 443; the first 69 are unchanged. Up to 0e150b9, `check.py` returned `BOUND` for five of the seven. Two of those were a seller that is its own issuer. Later that day six more were added, after minia2auk found that `check.py` stopped with an error on terms without `payTo` and accepted a `termsHash` in uppercase; the first 81 are unchanged. Up to 2225f8c both checkers accepted the uppercase hash, and `check.mjs` also accepted a payment to the word `undefined` when the terms named no recipient, and a `validBefore` given as a list. On 2026-12-30 twenty-two more were added, because the pull request at d99a0b40 now says what happens when a timestamp is not a whole JSON number or when the verifier's own input is absent or null; the first 87 are unchanged. Six of them were in `proposed.json` before. `policy_fetch.json` is new and covers what the text says about a fetched policy. Up to 0436243 both checkers let some of these inputs stop them with an error, and `check.mjs` accepted a payment of 2^53 + 1 given as a number against terms of 2^53, because `JSON.parse` had rounded it. minia2auk found the crash on a null suffix list and the rounding. Later that day the six cases of `proposed.json` moved into `vectors.json`, because section 3 at 1861014e names their results, and `proposed.json` is gone; two cases for an infinite `settledAt` follow them, and the first 109 are unchanged. `buyer_list.json` gained four cases for an `acceptedKeys` that is not a list; its first 12 are unchanged. Up to 3282f25 both checkers returned `BOUND` for a string that contains the thumbprint, and `check.py` also for an object with the thumbprint as a member name; on a number or `true` both stopped with an error, and `check.mjs` also on an object. minia2auk found the string, the number, `true` and the object in `check.mjs`. On 2027-01-01 two more were added to `vectors.json`, written by [AgenticFinanceGraph](https://github.com/x402-foundation/x402/pull/4953) for the optional `standing.checks` proposed there; the first 117 are unchanged and neither checker had to change. On 2027-01-02 three more followed from a [review by minia2auk](https://github.com/x402-foundation/x402/pull/4953): a payer that is not an address but is the same text on both sides, recipient and amount as the same numbers on both sides, and a `standing.checks` that is not a list. All three are `BOUND`, which is what both checkers already returned. The text does not say this yet.

```
python3 check.py                # 122 cases in vectors.json, 16 in buyer_list.json, 4 in policy_fetch.json; standard library only, no network
node check.mjs                   # the same 142 cases in a second implementation that shares no code with check.py
python3 check.py my_case.json   # your own case
python3 settled_runs.py         # 16 real settled purchases against the same text
```

| Case | Result |
|---|---|
| required fields only; extra fields; reordered keys; decimals in the accepted terms | `BOUND` |
| receipt written after settlement that states the used nonce as its own digest | `NONCE_NOT_RECEIPT_DIGEST` |
| verdict, issuer, check time or an extra field edited afterwards | `NONCE_NOT_RECEIPT_DIGEST` |
| receipt that contains the nonce, or says it is nonce-first | `NONCE_IN_RECEIPT`, `WRONG_MODE` |
| approved for one site, used at another with the same terms | `RESOURCE_MISMATCH` |
| `deny`, `warn` or an unknown verdict that was paid | `NOT_APPROVED` |
| failed `standing` or `intentBinding`; `payToProof` of `mismatch` or an unknown value | `EVIDENCE_FAILED`, `PAYTO_FAILED` |
| authorization still valid after the receipt expires; settled after expiry | `AUTHORIZATION_OUTLIVES_RECEIPT`, `OUTSIDE_RECEIPT_WINDOW` |
| signed by an unpublished key, over the hex text, or in uppercase hex | `BAD_SIGNATURE` |
| key retired and still published | `BOUND` |
| key gone from the list or of another type; key id given to another key | `KEY_NOT_PUBLISHED`, `BAD_SIGNATURE` |
| no `alg`; another algorithm named | `MISSING_ALGORITHM`, `WRONG_ALGORITHM` |
| issuer is a wallet address, plain http, has a path, names port 443 or a port that does not exist, or writes its IP address as one number | `ISSUER_NOT_ORIGIN` |
| issuer on another port, such as 8443 | `BOUND` |
| `intentBinding` names no policy digest, or only a version label | `POLICY_NOT_PINNED` |
| policy replaced; policy no longer served | `POLICY_MISMATCH`, `POLICY_UNAVAILABLE` |
| the seller is its own issuer: same host, other port, subdomain, parent domain, same IP address, or the same host in another notation | `ISSUER_IS_SELLER` |
| two owners on one shared suffix (`co.uk`, `github.io`); a lookalike of the seller's name | `BOUND`, see below |
| a whole number beyond 2^53 - 1, a number that is not finite, or an unpaired surrogate, in the receipt or the accepted terms | `NOT_CANONICAL` |
| terms without a recipient or an amount; `termsHash` in uppercase hex; settled before the check | `PAYMENT_NOT_TERMS`, `TERMS_MISMATCH`, `OUTSIDE_RECEIPT_WINDOW` |
| `settledAt` of `1e400` or `-1e400`, which parsers read as infinity | `OUTSIDE_RECEIPT_WINDOW` |
| `checkedAt`, `expiry` or `settledAt` that is a word, a string of digits or a fraction; `settledAt` null | `MISSING_FIELD` |
| `settledAt`, `accepted`, `authorization`, `requestedUrl`, `jwks`, `policyObject` or `publicSuffixes` absent, whatever the receipt says | `MISSING_FIELD` |
| `accepted`, `authorization` or `requestedUrl` present but null | `TERMS_MISMATCH`, `NONCE_NOT_RECEIPT_DIGEST`, `RESOURCE_MISMATCH` |
| policy served pretty-printed; served as something that is not JSON, or as another policy; served as `null` | `BOUND`, `POLICY_MISMATCH`, `POLICY_UNAVAILABLE` |
| `publicSuffixes` null, which leaves only the list's default rule | the result under that rule: it can refuse two owners on a shared suffix, not accept a seller as its own issuer |
| payment value of 2^53 or more as a number; the same as a string | `PAYMENT_NOT_TERMS`, `BOUND` |
| missing field, also when `alg` is missing with it; other terms; other payer; other payee | one code each |

The second row is the one to watch. A checker that compares the nonce with a digest the receipt states about itself accepts it. Rebuild the digest from the fields.

**Numbers.** Both checkers refuse every number of 2^53 or more in size, not only the ones a double cannot hold. After `JSON.parse`, 2^53 + 1 and 2^53 are the same value, so a JavaScript checker cannot tell which one was signed. Send larger amounts as strings, as x402 already does.

**Same owner.** The issuer and the paid site must have different registrable domains by the [Public Suffix List](https://publicsuffix.org). When no rule matches a name, `check.py` applies the list's own default rule, `*`, so the owner of `approve.seller.example` is `seller.example`. The frozen text requires this. Both hosts are first written the way the WHATWG URL standard writes them. `check.py` does this itself and does not check `xn--` labels against the IDNA tables, so on a few invalid ones it can differ from `check.mjs`. With exact host comparison instead, `seller_subdomain` and `seller_parent_domain` would pass, because `.example` is not on the list.

**What the binding does not show.** A seller can register a second domain and run a checker there, and `lookalike_of_seller` passes for the same reason. The receipt shows who signed and that it came first. The buyer has to keep a list of issuers it accepts; `check.py my_case.json` prints the issuer and its key thumbprint for that.

**The buyer's list.** `buyer_list.json` adds `acceptedKeys`, the [RFC 7638](https://www.rfc-editor.org/rfc/rfc7638) thumbprints of the issuer keys a buyer accepts. It is applied last, to a receipt that is otherwise `BOUND`.

| Case | Result |
|---|---|
| the domain has a new owner with a new key, under the old key id or a new one | `ISSUER_NOT_ALLOWED` |
| the same owner changed keys and the buyer has not added the new one | `ISSUER_NOT_ALLOWED` |
| the buyer added the new key; an older receipt under the old key | `BOUND` |
| a lookalike that is not listed; an empty list | `ISSUER_NOT_ALLOWED` |
| a list that is not a list: the thumbprint as a string, a number, `true`, an object with the thumbprint as a member name | `ISSUER_NOT_ALLOWED` |
| the seller's own key is on the list | `ISSUER_IS_SELLER` |
| a stranger publishes the accepted public key and signs with another | `BAD_SIGNATURE` |
| the accepted key signs from another host; no list given | `BOUND` |

A key change and a change of owner can be the same input, byte for byte (`rotation_not_accepted_yet`, `handover_new_key_id`), so they get the same result and the buyer has to ask the issuer some other way. The list does not catch a sale that includes the private key.

**Inputs, not fetched:** `jwks` is what the issuer serves at `/.well-known/jwks.json`, `policyObject` is what it serves for the digest in the receipt (`null` if it could not be fetched; a case in `policy_fetch.json` gives `policyBody` instead, the text of a 200 response), `publicSuffixes` is the list's rules in ASCII form (a case carries only the ones it needs), `requestedUrl` is the URL from the payer's own request and not from the seller's 402, and `settledAt` is the settlement time. Sites, keys and addresses are made up. `ed25519.py` is a plain RFC 8032 check for these cases, not for production.

## The settled purchases

`settled_runs.py` measures the 16 settled purchases in [`../seller-runs`](../seller-runs). They were made before this text and use an older layout. With `--rpc`, the settlement time comes from the block.

| Rule | Runs that meet it |
|---|---|
| every required field at the top level | 0 of 16 |
| nonce is the digest of every field except the signature | 0 of 16 |
| verdict is exactly `approve` | 0 of 16: all carry `approve_with_concerns` |
| signed with Ed25519 over the digest | 0 of 16: ours are BIP-340 (secp256k1) |
| terms hash recomputes; payer matches; no nonce field; both time rules; resource is the requested URL | 16 of 16 |
| older layout: nonce is the digest of a listed set of signed fields, which covers the terms, payer, payee, amount, URL and expiry | 16 of 16 |

So none of them is a valid Mode 1 receipt.

`make_vectors.py` rebuilds the three files and needs the `cryptography` package.
