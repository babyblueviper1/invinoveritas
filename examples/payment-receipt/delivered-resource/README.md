# Delivered-resource payment receipt

One real purchase from an outside x402 seller, governed by a verdict and closed by a signed receipt that binds the settlement to what was delivered.

- Seller: `https://api.onesource.io/api/chain/block-number` (x402 v2, scheme `exact`, listed in the Coinbase CDP x402 Bazaar), payTo `0x52E29e0d2Aa49bfBfC548C0A9F2196F4aa51f3ea`
- Price: 1000 atomic USDC (0.001 USDC) on Base
- Payer: `0x161DbdD73D025E9aEdd4918a67c28e5bf9A87Fb9`
- Settlement: Base tx `0x596203b4a4150aebc967fa414834b7f13b7b3ea72c11a806104d94e6fcc5f022` (block 63,628,318), settled by the seller's facilitator
- 2026-11-29, 01:33:58Z verdict, 01:33:59Z delivery, 01:34:06Z receipt

## Order of events

1. `terms.json`: the seller's 402 offer, as served. `terms_hash` is sha256 over the accepted requirement as JSON with sorted keys and no whitespace.
2. `verdict.json`: `POST /review` with `sign=true` over the exact purchase, before anything was signed. The verdict's action binding commits to chain, token, payer, payTo, amount, validity window, `resource_url` and `terms_hash`. Verdict: `approve_with_concerns`. Its concerns are left in the file.
3. The EIP-3009 authorization is signed with nonce = the verdict's `decision_ref`, so it cannot predate the verdict. It is sent to the seller.
4. `delivered_body.json`: the bytes the seller returned, as delivered (HTTP 200). `output_hash` is their sha256.
5. `receipt.json`: `POST /payment-receipt` with the verdict event, the bound args, `tx_hash`, `terms_hash` and `output_hash`. It returns `settlement_status: valid`, `amount_matches` and `payee_matches` true (from the tx's Transfer logs), `job_state: paid_output_recorded` and no denial codes. The receipt is a Nostr event signed with BIP-340.
6. `trace.json`: the timestamped steps.

## Check it

```
python3 check.py                               # offline: hashes, bindings, nonce == decision_ref, receipt fields, event id
python3 check.py --rpc https://mainnet.base.org   # also reads the tx: AuthorizationUsed(payer, decision_ref), Transfer(payer -> payTo, 1000)
```

`check.py` uses the standard library only. It checks the event id, not the BIP-340 signature. For the signature, use `POST https://api.babyblueviper.com/verify-proof` or any Nostr library.

## What this does not show

- **Correctness of the output.** `output_hash` shows that these bytes were received for this settled payment. It does not show that they are a correct answer, or that the seller would serve the same bytes again: a block height changes every few seconds. Whether an output is what was paid for is a separate judgment.
- **That the seller sent these bytes.** The bytes are the buyer's record. The seller did not sign them, so this rests on the buyer's copy.
- **Independence.** One key signs both the verdict and the receipt. Nothing here shows whether the reviewer and the buyer operate independently.
