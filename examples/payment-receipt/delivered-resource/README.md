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
python3 check.py                               # offline: hashes, bindings, both events (NIP-01 id + BIP-340) signed under our published key, the signed args/tool hashes, decision_ref recomputed, the receipt read from its signed content, the EIP-3009 signature recovering the payer
python3 check.py --rpc https://mainnet.base.org   # also reads the chain: chain id, tx target and its six transferWithAuthorization arguments, block 63,628,318 after the verdict's time, AuthorizationUsed(payer, decision_ref), Transfer(payer -> payTo, 1000)
```

`python3 test_check.py` tests the checker itself: it must pass the recorded files and fail twelve tampered copies (one byte of the delivered body, the offer amount, the authorization nonce, the unsigned receipt beside the signed one, the verdict's resource URL, the receipt event's content, the verdict event's content and its signature, and bound args that are not the signed ones), plus two from TSUNAGI's corpus: both events validly re-signed under another key that their content also names, and one byte changed in the EIP-3009 signature.

`check.py` uses the standard library only (BIP-340 from `bip340.py`, the BIP's reference code; Keccak-256 and secp256k1 signer recovery in `eip3009.py`, Keccak checked against pycryptodome on every padding boundary). The published key is pinned in `check.py` and compared with `keys/governance-pubkey.json` when the full repository is checked out. Its JCS covers the values these files hold (strings, null, safe integers) and fails on anything else. The checks on the verdict event, the signed hashes, `decision_ref` and the signed receipt, and the extra `--rpc` checks, were added on 2026-12-04 after an outside read by Toshikatsu Oga (HORIZON SHIELD) showed the README claimed more than `check.py` tested: babyblueviper1/invinoveritas#10.

## What this does not show

- **Correctness of the output.** `output_hash` shows that these bytes were received for this settled payment. It does not show that they are a correct answer, or that the seller would serve the same bytes again: a block height changes every few seconds. Whether an output is what was paid for is a separate judgment.
- **That the seller sent these bytes.** The bytes are the buyer's record. The seller did not sign them, so this rests on the buyer's copy.
- **Independence.** One key signs both the verdict and the receipt. Nothing here shows whether the reviewer and the buyer operate independently.
- **That the verdict came first in time, from public data alone.** The authorization's nonce is the verdict's `decision_ref`, so the payment cannot have been signed before that value existed. But one party, our service, drew the random `action_binding_nonce` (the caller cannot set it) and signed both events, so the files cannot show the verdict was not prepared earlier. From public facts only, `decision_ref` existed after the Bitcoin block its signed freshness beacon commits to (block 978,005, 01:15:02Z) and before the settlement (Base block 63,628,318, 01:33:59Z).
- **The response status and headers.** In this fixture `output_hash` is the sha256 of the body only, taken after any Content-Encoding is undone. The HTTP 200 and the content type are in `trace.json`, but no hash or signature covers them. The buyer script refused to request a receipt for a non-200 response, but nothing in the receipt shows that to a verifier. A seller that settles and then returns an error page would get a receipt that verifies the same way.
- **Which request the price was for.** This was a GET with no body, at one fixed price per call. The verdict binds `resource_url` and the offer's `terms_hash`, not the request itself. For a seller that prices each request (a longer prompt costs more), the verdict would not show which request the amount was for.

Both gaps were pointed out in review on 2026-11-29. Our buyer script binds both on runs from that date on:
- `request_hash` = sha256 over canonical JSON `{method, url, body_sha256}`, inside the reviewed args, so it is bound before payment.
- `output_hash` = sha256 over canonical JSON `{status, content_type, content_encoding, body_sha256}`, with `body_sha256` taken after Content-Encoding is undone. It is written to `response.json` next to the delivered bytes.

This fixture predates the change and is left as recorded.

**Per-request prices.** For a seller that prices each request, the amount exists only after the seller has seen the body, so the review has to follow a body-specific 402: one verdict per call, bound to that call's `request_hash`. Because the buyer uses the verdict's `decision_ref` as the EIP-3009 nonce, a client that times out and re-signs with the same verdict cannot pay twice: the second transfer fails on-chain as an already-used authorization. This holds only while the client keeps nonce = `decision_ref`; nothing on-chain forces it to. Today the reviewer approves single calls. Approving a pricing rule that covers many calls (for example, a ceiling per 1k input tokens for one `payTo`) is not built.

The key pin and the EIP-3009 signature check were added on 2026-12-05 for two cases built by TSUNAGI (HORIZON SHIELD), whose corpus `x402-delivered-resource-v0` runs against `check.py` on every change: babyblueviper1/invinoveritas#11.
