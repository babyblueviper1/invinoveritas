# Lumi Trades delivery receipt, checked independently

Lumi Trades (lumitrades.io) runs paid daily test-buys against x402 sellers and signs a receipt for each one. On 2026-12-10 they sent us one of their receipts for a purchase from our own endpoint and asked for an independent check, with the result published either way. This directory holds that receipt as sent (`receipt.json`) and a standard-library checker (`check.py`, Ed25519 in `ed25519.py` after RFC 8032's reference code).

- Purchase: `GET https://api.babyblueviper.com/signals/full`, 23,970 drops (0.02397 XRP)
- Payment: XRPL tx `1DA6FB09A5C9CD23880F2B93883DEC8C70A143D067E6601ADE02A784971F2376`, ledger 108,891,136
- Payer and receipt signer: `rM8kmmnz5qPMg7V3r7SHYXgDGvm8PhzLvM`. Pay-to: `rhFHztjS63h6fs5vXgTotuL7jsuryUvDSF` (ours)

## Check it

```
python3 check.py                                   # offline: receipt_hash, the signed message, the Ed25519 signature
python3 check.py --rpc https://xrplcluster.com     # also reads the payment from the XRP Ledger
```

## Result (2026-12-10)

All six checks pass:

1. `receipt_hash` recomputes. It is the SHA-256 of the receipt without `receipt_hash` and `signer`, with sorted keys and no whitespace. Lumi's methodology says "canonical JSON body"; this is the form that matches.
2. The signed message is `lumi-receipt:xrpl:0:<tx_hash>:<receipt_hash>`.
3. The Ed25519 signature over the UTF-8 message verifies under the receipt's public key.
4. The ledger has a validated `Payment` with `tesSUCCESS` at ledger 108,891,136.
5. Payer to pay-to, 23,970 drops delivered.
6. The payment's `SigningPubKey` is the receipt's key, so the ledger itself shows that the key that signed the receipt also signed the payment.

Changing any receipt field (latency, outcome, pay-to, the hash or one byte of the signature) makes the check fail.

## The seller's side

We are the seller here, so we can compare the receipt with our own records. Our server logged the payment as settled at 10:32:47Z. It then answered the paid `GET /signals/full` with HTTP 200 at 10:32:49Z, after 7,084 ms. Lumi's receipt says 200, delivered, 7,242 ms. The two agree; the 158 ms difference is network time on their side.

One field reads differently from what its name suggests: `delivery.observed_at` is 10:32:42.000Z, the ledger's close time for the payment. Our 200 went out about 7 seconds later. So `observed_at` marks when the payment closed, not when the response arrived.

## What this does not show

- **What was delivered.** The receipt says `data_returned: true` and `outcome: delivered`, but it carries no hash of the bytes received, so nothing here binds a particular response to this payment. A `sha256` of the response body (and status and content type) in the signed body would close it. That is the field our own [delivered-resource receipt](../delivered-resource/) binds, and `check.py` would check it the same way.
- **That the seller agrees.** The receipt is the buyer's record, signed by the buyer. Our log above is the seller's side, but we did not sign it, and it is not in the receipt.
- **Independence of the test-buyer.** One wallet pays and signs. That is Lumi's stated design (the paying wallet signs), and it means the receipt shows what Lumi's own client recorded.
