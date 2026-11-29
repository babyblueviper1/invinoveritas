# Payment receipt fixture

`exhibit3_settled_receipt.json` is a signed `invinoveritas.payment_receipt.v1` for a real settled payment: pilot exhibit 3, a 1 USDC
EIP-3009 transfer on Base (tx `0x2afb35e24a20fdee74c35937feb59b86358d45c8029a91d065d59825c3e7c4a7`) that a prior signed review verdict
governed. The request is the verdict event, the payment args it bound and the tx hash, taken from
`../l402-verdict-gate/tests/fixtures/exhibit3_approve_settled.json`.

The receipt attests the settlement event against the terms the verdict bound: `settlement_status`, `amount_matches`, `payee_matches`,
`settlement_id`, `retry_state` (read from the authorization state on chain, so the same nonce cannot pay twice) and the governing
`facilitator_verdict`. It is a Nostr event signed with BIP-340 by the published verifier key, with an ML-DSA-65 companion signature.

Check it without trusting us: POST `response.event` to `https://api.babyblueviper.com/verify-proof` (free), or verify the BIP-340
signature offline against `response.receipt.verifier_pubkey`, and recompute the on-chain facts from the tx on Base.

## Delivered resource

`delivered-resource/`: a real purchase from an outside x402 seller (OneSource, 0.001 USDC on Base). The verdict binds the seller's terms hash, the payment nonce is the verdict's `decision_ref`, and the receipt records `output_hash` over the delivered bytes (`job_state: paid_output_recorded`). `python3 check.py --rpc https://mainnet.base.org` recomputes it.
