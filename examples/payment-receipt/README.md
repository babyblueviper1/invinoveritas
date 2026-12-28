# Check any x402 payment: settled, and reviewed before it was made?

```
python3 check_payment.py --tx <Base tx hash> --rpc https://mainnet.base.org
```

Standard library plus `bip340.py`, no account, nothing to install. For any EIP-3009 payment (x402 `exact` payments are EIP-3009), it
answers three questions separately:

| | what it checks | from |
|---|---|---|
| **SETTLED** | the tx succeeded, with `AuthorizationUsed(payer, nonce)` and `Transfer(payer -> payee, amount)` on one token | the chain |
| **REVIEWED** | a signed verdict existed **before** the payment: its `decision_ref` is the payment's EIP-3009 nonce, so the authorization cannot have been signed earlier. The checker verifies the event id, the BIP-340 signature, `decision_ref` from its signed preimage, nonce = `decision_ref`, not `reject`, settlement after the verdict. With `--args` it also checks payer, payee and amount against the signed args hash | `--verdict` file, or the free lookup `GET /verdict-proofs/by-decision-ref/<nonce>` (`--offline` skips it) |
| **SIGNER** | the verdict is signed by a trusted checker key: the published invinoveritas key by default, or keys you add with `--trusted-key`. A self-signed "verdict" is reported as INVALID | the event |

Exit code 0 means settled, reviewed and **scoped** (with `--args`: the verdict was for this payer, payee and amount); 3 means settled and
reviewed but **unscoped** (REVIEWED UNSCOPED: a trusted verdict came first, but the verdict commits only to a hash of the bound args, so
without them nothing shows it was for these terms rather than spent as the nonce of a different payment); 2 means settled but **not
reviewed** (nothing shows a check before the money moved); and 1 means something presented does not verify. "Settled" and "reviewed" are different claims, and most payments today are only the first.

To make a payment come out reviewed: `POST https://api.babyblueviper.com/review` with `sign=true` over the exact payment (payer,
payee, amount, validity window, resource), then sign the EIP-3009 authorization with nonce = the verdict's `decision_ref`. The first
calls are free.

`python3 test_check_payment.py` runs 11 offline cases on the real payment below: it must verify, and it must reject an edited verdict, a
self-signed one, another payment's nonce, a settlement before the verdict, edited or mismatched bound args, and a paid `reject`.

What it does not show: that the verdict was right, that the delivered output was correct (see `delivered-resource/` for output
binding), or that the checker and the buyer are independent organisations. It shows the order of events and whose key signed.

---

## Payment receipt fixture

`exhibit3_settled_receipt.json` is a signed `invinoveritas.payment_receipt.v1` for a real settled payment: pilot exhibit 3, a 1 USDC
EIP-3009 transfer on Base (tx `0x2afb35e24a20fdee74c35937feb59b86358d45c8029a91d065d59825c3e7c4a7`) that a prior signed review verdict
governed. The request is the verdict event, the payment args it bound and the tx hash, taken from
`../l402-verdict-gate/tests/fixtures/exhibit3_approve_settled.json`.

The receipt attests the settlement event against the terms the verdict bound: `settlement_status`, `amount_matches`, `payee_matches`,
`settlement_id`, `retry_state` (read from the authorization state on chain, so the same nonce cannot pay twice) and the governing
`facilitator_verdict`. It is a Nostr event signed with BIP-340 by the published verifier key, with an ML-DSA-65 companion signature.

Check it without trusting us: POST `response.event` to `https://api.babyblueviper.com/verify-proof` (free), or verify the BIP-340
signature offline against `response.receipt.verifier_pubkey`, and recompute the on-chain facts from the tx on Base.

## Settlement amount vectors

`settlement-amount/`: five cases that compare a mandate amount, a receipt amount and the transaction the receipt cites, on the real
1 USDC payment above. In `settlement_differs_from_receipt` the mandate and the receipt agree and the transaction moved a different
amount, so comparing the two documents alone passes it. `python3 settlement-amount/check_vectors.py` runs offline; `--rpc <url>`
re-reads the transaction from the chain. The mandate and receipt amounts are test inputs, and fee splits are not covered.

holistis [reports](https://github.com/google-agentic-commerce/AP2/issues/424#issuecomment-8142324456) that the amount reader in
[agent-receipt-verify](https://github.com/holistis/agent-receipt-verify) gives the expected receipt vs settlement result on all five, from the logs in the
file and from a public Base RPC (2026-12-28; their run, not repeated by us).

## Delivered resource

`delivered-resource/`: a real purchase from an outside x402 seller (OneSource, 0.001 USDC on Base). The verdict binds the seller's terms hash, the payment nonce is the verdict's `decision_ref`, and the receipt records `output_hash` over the delivered bytes (`job_state: paid_output_recorded`). `python3 check.py --rpc https://mainnet.base.org` recomputes it.
