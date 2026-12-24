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
2. **Mark the order.** `POST /verify-trade/cloid` with the signed event (and the salt) returns a client order id. It is a hash that depends
   on the verdict, so it cannot have been chosen before the verdict existed. Place the order with it.
3. **Check it.** `POST /verify-trade` with the event and the args (free, no account), or run it yourself:

   ```bash
   pip install invinoveritas-verify rfc8785
   python3 check_trade.py bundle.json        # {"event": ..., "args": ...}
   ```

| status | meaning |
|---|---|
| `valid` | it traded, within the approved size and price |
| `stale` | same, but the order was placed or last changed after the verdict's freshness window (120 s unless the args set one) |
| `unfilled` | the order matches; nothing has traded |
| `unconfirmed` | the fill history could not be read in full, so no answer is given |
| `no_order` | the account has no order with this id |
| `invalid` | the order or its fills are outside the approved terms; `status_reasons` says how |
| `unsigned` | the verdict itself does not verify |

Fills are added up over everything that traded under the id, so changing the order or reusing the id cannot take more than was approved.

**Privacy.** Signed verdicts are published. Without a salt, anyone can tie the verdict to the trading account through the order id. With one,
only the people you give the args to can.

**What it does not show:** that the verdict was right, that the account made no other trades without one, or which key signed the order
(Hyperliquid's public data names the account, not the agent wallet). Hyperliquid's API is the only source for the order and its fills.

**A signed copy.** `POST /trade-record` (100 sats, same input) returns the result as a record signed by our key. It is checked before
charging: no order or no fill costs nothing, and a trade that broke its terms is recorded as such.

`trade_binding.py` is the same file our service runs. `test_trade_binding.py` changes one thing at a time and expects each check to fail.
