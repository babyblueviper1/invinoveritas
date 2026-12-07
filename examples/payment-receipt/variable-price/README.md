# Variable-price x402 purchase: verdict, request binding and receipt (Synap402, 2026-12-01)

Two real purchases from a per-request x402 seller, [Synap402](https://synap402.com) (LLM inference, Linkrra), on Base. Same endpoint, same model (`qwen3-coder-30b`), same `max_tokens` (64), two prompts:

| run | prompt | prompt tokens | price quoted and paid | settlement tx |
|---|---|---|---|---|
| `runs/4-short` | 3 words | 12 | 1000 atomic USDC | `0x420ea857e0a81aadf08d743ecd8d386dcc6c31798427255095abc34d7599985c` |
| `runs/5-long` | ~4,600 words | 5,145 | 1659 atomic USDC | `0xd30196f6ec9b92a1e08cd955d30d0339db47050811bd96aa6937caf2484d4acb` |

The seller suggested the case and the endpoint in public review of the [first fixture](../delivered-resource/), which used one fixed price per call.

## Reproduce

```
python3 check.py                                          # offline, standard library only
python3 check.py --rpc https://base-rpc.publicnode.com    # also reads the settlement txs and the unused nonce on Base
```

## What each paid run binds

- `terms_hash` = sha256 over the accepted x402 requirement (sorted keys, no whitespace). The requirement is in `terms.json`; the full unpaid 402 bodies the seller returned for each request are `challenge-402-short.json` and `challenge-402-long.json`, so anyone can see the quoted amount next to the request that produced it.
- `request_hash` = sha256 over canonical JSON `{method, url, body_sha256}`, with `body_sha256` over the exact request bytes (`request-short.json`, `request-long.json`). It sits inside the verdict's bound args, so the amount is tied to the request it priced. The binding covers the whole body, not the prompt alone: the price moves with `max_tokens` as well as prompt length.
- `output_hash` = sha256 over canonical JSON `{status, content_type, content_encoding, body_sha256}`, with `body_sha256` over the delivered bytes after Content-Encoding is undone (`delivered_body.json`). A paid error page cannot verify as a good call.
- The EIP-3009 authorization's nonce is the verdict's `decision_ref`, so the payment could only be signed after the verdict existed, and a retry with the same verdict fails on chain as an already-used authorization.

## What the receipt shows, and what it does not

- **Paid vs consumed.** The quote prices the output ceiling (`max_tokens`), not the output. The receipt proves what was paid; the response's `usage` block says what was consumed (short: 12 in / 3 out; long: 5,145 in / 20 out). The seller keeps a credit ledger per paying wallet, off chain. In each body's `payment` block, `creditsGranted` is the whole payment converted to credits (4,399 and 7,298), `creditsCharged` is what the call used (18 and 6,136), and `creditsRemaining` is the wallet's running balance (4,381, then 5,543). The unused part of each payment is granted − charged: 4,381 on the short call, 1,162 on the long one. Both runs come from the same wallet, so the long run opens at the short run's 4,381: `check.py` tests 0 + 4,399 − 18 = 4,381 and 4,381 + 7,298 − 6,136 = 5,543. The opening 0 is not assumed: `check.py` opens the chain at run 3, where the same wallet's free first call credits nothing (`free: true`, `reason: first-call`, `charged: false`), and the seller grants that call only to a wallet with no prior payment on its ledger (Linkrra's point). Those are still the seller's numbers, but a checker can now reject them if they do not close. Calls from one wallet can be in flight at once, so arrival order is not charge order (Linkrra, 2026-12-04): `check.py` does not walk the runs in file order but finds every order in which each call opens at the previous call's remaining balance. One order = the charge order, recovered from the numbers; none = a real gap; more than one = the receipts cannot say which was charged first, which happens only when calls leave the balance unchanged, and which a balance-before or per-wallet sequence field from the seller would settle. Its self-test feeds the runs in reverse, tampers one balance and builds an ambiguous pair. Ruling out an earlier x402 payment on chain would need a log scan from the payee's first funding (millions of blocks on a range-limited public RPC), so that part, like any card top-up, stays the seller's claim. (An earlier version of this README called `creditsGranted` the unused part; Linkrra corrected it.)
- **Correctness.** `output_hash` shows these bytes were received for this settled payment. It does not show the answer is correct.
- **Seller signature.** The seller did not sign the bytes; they are the buyer's record.
- **Independence.** One key signs the verdict and the receipt. Nothing here shows the reviewer and the buyer are independent.
- **Charge order.** Calls from one wallet can be in flight at once, so arrival order is not charge order. `check.py` finds the order(s) in which the seller's running balances close. With `--rpc` it also replays the credits in chain order (settlement block, then log index), which a third party can recompute without trusting either server. It names the first receipt that diverges and the kind of divergence:
  - **local reorder:** the offset closes again after the pair, so no money is missing
  - **persistent offset:** a settlement was never credited, or a credit has no on-chain transfer behind it
  - **open:** the divergence is in the last two receipts, so the next receipt decides (suggested by Linkrra, 2026-12-05)

## The other three runs, kept as recorded

- `runs/1-reject`: the first proposal was **rejected** by the reviewer: "an irreversible transfer to an externally supplied, independently unverified recipient". Nothing was signed or paid. The next proposals carried checked recipient evidence instead of an unchecked claim: the Coinbase CDP x402 Bazaar lists this exact resource with the same `payTo`, and `https://synap402.com/.well-known/x402` lists it too. Those verdicts were `approve_with_concerns`.
- `runs/2-header-431`: approved, signed, and the seller answered HTTP 431 (request header fields too large). Our buyer had sent the v2 payment payload twice, under both `PAYMENT-SIGNATURE` and `X-PAYMENT`. Fixed by sending only the header for the offered version. The authorization was never settled.
- `runs/3-free-first-call`: approved, signed, delivered, not charged. A new wallet's first call on a cheaper model is free (`payment.free: true, reason: first-call`). An authorization with nonce = `decision_ref` exists and was never used: `--rpc` reads `authorizationState(payer, nonce) == 0` and checks that `validBefore` has passed by the chain's clock. A receipt check that assumed every signed authorization settled would be wrong here. A state of 0 is only final after `validBefore`: inside the window the holder can still submit it, so the checker reports OPEN (unused so far, still spendable) rather than "never used", and exits 3 instead of 0. The state and the time are read at ONE block, with the eth_call pinned to that block's hash (EIP-1898, `requireCanonical`), and "final" only at the finalized block. So two `latest` reads cannot straddle a new head, a load-balanced RPC cannot answer for a different block at the same height, and a reorg cannot undo the result. An RPC that drops a call (HTTP 429/502 or a JSON-RPC error) is retried once, then named; the by-hash call refetches the block only on `-32001 block not found` (a backend without that block), and any other error stops the run with its name. On Base, "finalized" lags the head by roughly 4,400-6,700 blocks (about 2.4-3.8 h), so a re-run just after `validBefore` stays OPEN for hours; the OPEN line now says how far finality is behind. Opt-in: `--accept-head-margin <seconds>` accepts a result at the head once it is that far past `validBefore`, and labels it "NOT finalized". Raised by Linkrra. Every run's authorization is also checked against the verdict's signed args: `action_binding_args_hash` must equal sha256 of the args (canonical JSON), and for the free call each authorization field, `validBefore` included, must equal those signed args, so the window that decides "final" cannot be edited without failing.

Total spent: 0.002659 USDC.
