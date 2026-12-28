# Receipt-first binding: test cases

Does an EIP-3009 payment commit to a check that existed before it was signed? The verifier signs a receipt, and the payer uses the receipt's digest as the authorization `nonce`. The settlement's `AuthorizationUsed(authorizer, nonce)` event then names the receipt.

```
receiptDigest = 0x + sha256(JCS(every field of the receipt except "signature"))
```

**Status:** follows the Mode 1 text in [x402 issue 4932](https://github.com/x402-foundation/x402/issues/4932) as of 2026-12-27 23:53Z. It is a draft, not adopted, and the cases will change with it.

```
python3 check.py                # all 44 cases, standard library only, no network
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
| key retired or of another type; another algorithm named | `KEY_NOT_FOUND`, `WRONG_ALGORITHM` |
| issuer is an address, plain http, or has a path | `ISSUER_NOT_ORIGIN` |
| `intentBinding` names no policy digest, or only a version label | `POLICY_NOT_PINNED` |
| policy replaced; policy no longer served | `POLICY_MISMATCH`, `POLICY_UNAVAILABLE` |
| the seller is its own issuer | `BOUND`, see below |
| missing field; other terms; other payer; other payee | one code each |

The second row is the one to watch. A checker that compares the nonce with a digest the receipt states about itself accepts it. Rebuild the digest from the fields.

**What the binding does not show.** `seller_is_the_issuer` passes every rule. The seller hosts the key list, signs its own `approve`, and the payment commits to it. The digest and the signature show who signed and that it came first. Whether the issuer is independent of the payee is for the buyer to decide, from a list of issuers it trusts.

**Two readings of the text**
- `alg` may be left out, which means `Ed25519`. If present it must say `Ed25519`.
- A receipt is checked against the keys the issuer serves now. Policies must stay available for the retention window; the text does not say the same for keys, so `key_not_published` fails even though the receipt was valid when signed.

**Inputs, not fetched:** `jwks` is what the issuer serves at `/.well-known/jwks.json`, `policyObject` is what it serves for the digest in the receipt (`null` if it could not be fetched), `requestedUrl` is the URL from the payer's own request and not from the seller's 402, and `settledAt` is the settlement time. Sites, keys and addresses are made up. `ed25519.py` is a plain RFC 8032 check for these cases, not for production.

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

`make_vectors.py` rebuilds `vectors.json` and needs the `cryptography` package.
