# Six x402 sellers, one verdict-bound purchase each (2026-12-07)

One minimum-price call to each of six live sellers listed in the Coinbase CDP x402 Bazaar, on Base. Each purchase was reviewed before anything was signed, paid with an EIP-3009 authorization whose nonce is the verdict's `decision_ref`, and closed by a signed receipt that ties the settlement to the bytes the seller returned.

| seller | endpoint | price (USDC) | settlement tx |
|---|---|---|---|
| BlockRun | `POST blockrun.ai/api/v1/chat/completions` | 0.002 | `0x467b71290ac237832261544b660b354d3bbab697ae4a8c73d01273e0e8675e03` |
| Exa | `POST api.exa.ai/search` | 0.007 | `0x67f051742282e27eff501e9fc1c4f9dff1ca20354f634807f2e5d6a48407d8c6` |
| Telnyx | `POST x402.telnyx.com/v1/chat/completions/...` | 0.002 | `0x13d6adf60a31a1578e8e64cdffb92ee2340062f6cfad528ae30a19a6c312c790` |
| CoinGecko | `GET pro-api.coingecko.com/api/v3/x402/onchain/search/pools` | 0.005 | `0xd0d7bb05c895d5a33230abf391e98b86b64a55f44f3997c164178a38f764673f` |
| Bitrefill | `GET api.bitrefill.com/x402/gift-cards/search` | 0.002 | `0xa847a499666d4dcc0d46f3d53dfe416e072d8068d2f81de54dca8f956129912f` |
| Grey Ridge (sigrunner) | `GET x402-data-api.sigrunner.workers.dev/gate/swap` (pre-swap go/hold/block) | 0.008 | `0xe83ab5772a3367f40674e2ee60efc44e4ca2335ee76501f0737984a269399970` |

All six settled, returned HTTP 200, and pass every check below. Payer: `0x161DbdD73D025E9aEdd4918a67c28e5bf9A87Fb9`.

## Batch 2 (2026-12-09)

Same procedure, four more Bazaar sellers. All four settled, returned HTTP 200, and pass every check.

| seller | endpoint | price (USDC) | settlement tx |
|---|---|---|---|
| tbs-digital | `GET x402.tbs-digital.com/weather/current` | 0.002 | `0x7f8595d420f4184760ca96c2a3cfa444d6eba4d7bbfbec2da13cf3175a06e076` |
| agent-data-tools | `GET agent-data-tools.revmesh2074.workers.dev/weather/forecast` | 0.002 | `0x99b613827e201ded404ff7c3fee991353c704edda4e5b450dfe470c12d83b4ef` |
| api-xpay | `GET www.api-xpay.com/x402/ping` | 0.005 | `0x47f33dc8bea238c07fd821246c57129be12122981d83b1e3ad5f13dd0c409539` |
| tick | `GET tick.hugen.tokyo/tick/all` | 0.005 | `0x347a5555b699bcb8b3bc0deef63b5b8ba9bb83f37d28c1319289443d97841a57` |

## Batch 4 (2026-12-14)

| seller | endpoint | price (USDC) | settlement tx |
|---|---|---|---|
| Pocket Network (`runs/agent`) | `POST agent.pocket.network/v1/table-extraction` | 0.005 | `0xd4bc4e11988501ebabb51df8211ac37b5fe8d985b6b9340052da93f9445f3c9c` |
| kari | `POST kari.mayim-mayim.com/api/bazaar/omikuji` | 0.010 | `0xcee186117a11c58a0ee62b01fe34d3fd84fa67d0a2dd2bef425bee238c6e5f3e` |
| Oblique Markets | `GET api.oblique.markets/api/v1/paid/base-gas-price` | 0.002 | `0xc0115d7e5b77935fc60fb8dfa9807a1457f9c3fa97418849b882389f7474adaa` |

For kari and Oblique, our receipt service first refused to sign: our own verifier wrongly reported the verdict
proof as backdated, because the Bitcoin block it cites carries a miner-set timestamp 422 s later than the proof's
creation time (Bitcoin nodes accept timestamps up to 2 h ahead). We fixed the verifier the same day and the receipt
was then issued from the same saved request; its `checked_at` (and the signed event's `created_at`) are therefore later than the payment.

## One purchase that was refused

`runs/synap402-rejected/`: the same morning, a purchase from Synap402 was proposed with the payee address taken only from the seller's own 402 response. The review signed REJECT (confidence 0.93): "this irrevocably authorizes payment to an address supplied by an unverified external endpoint". The buyer stopped before signing any authorization, and nothing was paid. `check_run.py runs/synap402-rejected` checks that the signed reject binds those terms and that no authorization exists in the trace. The purchases above went ahead only after the payee was matched against a second source, the Bazaar catalog's listing.

## Check it

```
python3 check_run.py runs/exa                                         # offline, standard library only
python3 check_run.py runs/exa --rpc https://base-rpc.publicnode.com   # also reads the settlement on Base
```

It makes no call to us. Per run it recomputes the terms, request and output hashes; verifies the verdict's and receipt's BIP-340 signatures under our published key (`keys/governance-pubkey.json`); rebuilds the verdict's `decision_ref` from the signed content; checks the authorization equals the signed args, carries the verdict's `decision_ref` as its nonce, and that its EIP-3009 signature recovers the bound payer; and, with `--rpc`, finds `Transfer(payer -> payTo, amount)` and `AuthorizationUsed(payer, decision_ref)` in the settlement tx.

## Files per run (`runs/<seller>/`)

`terms.json` (the seller's 402 requirement as served), `verdict.json` (the signed pre-payment review), `trace.json` (timestamped steps, including the signed authorization), `request.bin` (the exact request body; empty for GET), `response.json` + `delivered.bin` (status, headers that matter, and the delivered bytes after Content-Encoding), `receipt.json` (the signed receipt).

## What this shows, and what it does not

It shows that a payment happened, that it was the payment the verdict approved, which request priced it, and which bytes came back. It does not show the bytes were correct, and it does not make them attributable to the seller: today the receipt records what the buyer received. A seller signature over the response hash would close that second part. Recipient addresses were taken from the served 402 and matched against the Bazaar catalog's listing for each resource, a source off the seller's domain.

Each seller's run is theirs to check. If you operate one of these endpoints and want signed receipts like this for your own buyers on every paid call, write to federico@invinoveritas.dev. To try the receipt endpoint yourself: `curl -X POST "https://api.babyblueviper.com/register?src=seller_runs"`, then `POST /payment-receipt` (free).
