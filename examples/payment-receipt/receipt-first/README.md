# Receipt-first binding: test cases

Does an EIP-3009 payment commit to a check that existed before it was signed? The verifier signs a receipt, and the payer uses the receipt's digest as the authorization `nonce`. The settlement's `AuthorizationUsed(authorizer, nonce)` event then names the receipt.

```
receiptDigest = 0x + sha256(JCS(receipt without "signature"))
```

**Status:** a draft layout, proposed in [x402 issue 4932](https://github.com/x402-foundation/x402/issues/4932). It is not adopted text and may change with it.

```
python3 check.py                # all 14 cases, standard library only, no network
python3 check.py my_case.json   # your own case
```

| Case | Result |
|---|---|
| required fields only; extra fields; reordered keys with a signature attached | `BOUND` |
| receipt written after settlement that states the used nonce as its own digest | `NONCE_NOT_RECEIPT_DIGEST` |
| verdict, check time or an extra field edited afterwards | `NONCE_NOT_RECEIPT_DIGEST` |
| receipt that contains the nonce (nonce-first) | `NONCE_IN_RECEIPT` |
| missing field; other terms; other payer; other payee; a reject that was paid; settled after expiry | one code each |

The second row is the one to watch. A checker that compares the nonce with a digest the receipt states about itself accepts it. Rebuild the digest from the fields.

**Not covered here:** the receipt's signature, the authorization's signature, and reading the settlement from chain. `settledAt` is an input. The addresses are made up. For real settled payments with all three checks, see [`../seller-runs`](../seller-runs): those use the same order with an older layout, where the terms hash, payer and expiry sit inside a hashed arguments object.

`make_vectors.py` rebuilds `vectors.json`.
