# Trade binding: was this trade the one that was approved?

A signed verdict given before a trade proves someone looked. It does not show that the trade that followed was the one they looked at.
This ties the two together on Hyperliquid, and anyone can check it without trusting the trader or us.

1. **Bind the terms.** Send the trade to `POST /review` with `sign: true` and the exact order terms, numbers as strings:

   ```json
   {"action_binding": {"tool": "hyperliquid.order", "args": {
     "venue": "hyperliquid", "network": "mainnet", "account": "0x...", "coin": "BTC", "side": "buy",
     "size": "0.01", "limit_px": "50000", "reduce_only": false, "salt": "<openssl rand -hex 16>"}}}
   ```

   `size` is the most that may trade, `limit_px` the worst price allowed.
2. **Mark the order.** `POST /verify-trade/cloid` with the signed event (and the salt) returns a client order id. It is a hash over the
   verdict's fields, including a 128-bit random nonce our server draws for each verdict, so it cannot be worked out before the verdict
   is issued. Place the order with it.
3. **Check it.** `POST /verify-trade` with the event and the args (free, no account), or run it yourself:

   ```bash
   pip install invinoveritas-verify rfc8785
   python3 check_trade.py bundle.json        # {"event": ..., "args": ...}
   ```

| status | meaning |
|---|---|
| `valid` | the verdict permits it, and it traded after the verdict, within the approved size and price |
| `stale` | same, but the order was placed or last changed after the verdict's freshness window (120 s unless the args set one) |
| `unfilled` | the order matches; nothing has traded |
| `unconfirmed` | the fill history, or another order under the id, could not be read, so no answer is given |
| `not_approved` | the trade matches the terms, but the verdict did not permit it: a reject, or a verdict outside the signed `proceed_on` |
| `no_order` | the account has no order with this id |
| `invalid` | an order or fill is outside the approved terms, or older than the verdict; `status_reasons` says how |
| `unsigned` | the verdict itself does not verify |

Fills are added up over everything that traded under the id, and every order that traded under it must have the approved terms, so
changing the order or reusing the id cannot take more, or something else, than was approved. Without a signed `proceed_on`, `approve`
and `approve_with_concerns` permit the trade. A `reject` never does.

**Privacy.** Signed verdicts are published. Without a salt, anyone can tie the verdict to the trading account through the order id. With one,
only the people you give the args to can.

**What it does not show:** that the verdict was right, that the account made no other trades without one, or which key signed the order
(Hyperliquid's public data names the account, not the agent wallet). Hyperliquid's API is the only source for the order and its fills.

**A signed copy.** `POST /trade-record` (100 sats, same input) returns the result as a record signed by our key. It is checked before
charging: no order or no fill costs nothing, and a trade that broke its terms is recorded as such.

**Changed 2026-12-24.** The first version returned `valid` in three cases it should not have: an order placed up to 300 s before the
verdict, a second order under the same id that was not reduce-only when the approval was, and a trade made on a `reject`. Tiago Pinto
found all three and wrote `trade-binding-probe.py`, which replays them against any copy of the module. Each now fails, with a test.

`trade_binding.py` is the same file our service runs. `test_trade_binding.py` changes one thing at a time and expects each check to fail.
