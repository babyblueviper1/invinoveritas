# Receipt-first binding: test cases

Does an EIP-3009 payment commit to a check that existed before it was signed? The verifier signs a receipt, and the payer uses the receipt's digest as the authorization `nonce`. The settlement's `AuthorizationUsed(authorizer, nonce)` event then names the receipt.

```
receiptDigest = 0x + sha256(JCS(every field of the receipt except "signature"))
```

**Status:** follows the Mode 1 text in [x402 issue 4932](https://github.com/x402-foundation/x402/issues/4932) as of 2026-12-27. It is a draft, not adopted, and the cases will change with it.

```
python3 check.py                # all 29 cases, standard library only, no network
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
| missing field; other terms; other payer; other payee | one code each |

The second row is the one to watch. A checker that compares the nonce with a digest the receipt states about itself accepts it. Rebuild the digest from the fields.

**Assumed, because the text does not say yet**
- Each evidence field is an object with an `outcome`. `standing` and `intentBinding` must be `pass`.
- `payToProof.outcome` takes the six values of [issue 4524](https://github.com/x402-foundation/x402/issues/4524). `mismatch` and unknown values stop the payment.
- `requestedUrl` in a case is the URL from the payer's own request, not from the seller's 402.

**Not covered:** the signature. It must be present, but no signing scheme is named in the text, so the values here are placeholders. Reading the settlement from chain is left out too: `settledAt` is an input. The addresses are made up.

## The settled purchases

`settled_runs.py` measures the 16 settled purchases in [`../seller-runs`](../seller-runs). They were made before this text and use an older layout. With `--rpc`, the settlement time comes from the block.

| Rule | Runs that meet it |
|---|---|
| every required field at the top level | 0 of 16 |
| nonce is the digest of every field except the signature | 0 of 16 |
| verdict is exactly `approve` | 0 of 16: all carry `approve_with_concerns` |
| terms hash recomputes; payer matches; no nonce field; both time rules; resource is the requested URL | 16 of 16 |
| older layout: nonce is the digest of a listed set of signed fields, which covers the terms, payer, payee, amount, URL and expiry | 16 of 16 |

So none of them is a valid Mode 1 receipt.

`make_vectors.py` rebuilds `vectors.json`.
