"""Probe for examples/trade-binding/trade_binding.py in babyblueviper1/invinoveritas.

Runs verify_trade with injected Hyperliquid answers, the same way the project's own tests do.
Nothing is sent anywhere: no request to the service, no order, no call to the venue.

  python3 -I trade-binding-probe.py path/to/trade_binding.py

Written against commit 0061e2db5e911dcf631438827c4ef782dc844442, where cases A, B and C return "valid".
At commit c750323d8d26f565fb1540ebc5c6a1b4e939c72c they return "invalid", "invalid" and "not_approved".

A  the order and its fill are older than the verdict
B  the approved terms are reduce-only, and most of the size trades on a second order under the same id that is not reduce-only
C  the verdict is "reject" and the signed args say proceed_on ["approve"]
"""
import importlib.util
import json
import sys

spec = importlib.util.spec_from_file_location("tb", sys.argv[1])
tb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tb)

ACC, DREF, T0 = "0x" + "ab" * 20, "sha256:" + "c1" * 32, 1_798_000_000
CLOID = tb.trade_cloid(DREF)
BASE = {"venue": "hyperliquid", "network": "mainnet", "account": ACC, "coin": "BTC", "side": "buy", "size": "0.02",
        "limit_px": "50000", "reduce_only": False}


def event(args, verdict="approve"):
    return {"content": json.dumps({"decision_ref": DREF, "action_binding_args_hash": tb.args_hash(args), "verdict": verdict,
                                   "verified_at": T0})}


def order(status="filled", t=T0 + 5, **kw):
    o = {"coin": "BTC", "side": "B", "limitPx": "50000.0", "sz": "0.0", "oid": 7, "timestamp": t * 1000, "isTrigger": False,
         "triggerPx": "0.0", "reduceOnly": False, "origSz": "0.02", "tif": "Ioc", "cloid": CLOID}
    o.update(kw)
    return {"status": "order", "order": {"order": o, "status": status, "statusTimestamp": t * 1000}}


def fill(sz="0.02", px="49990.0", tid=1, oid=7, side="B", t=T0 + 5):
    return {"coin": "BTC", "px": px, "sz": sz, "side": side, "time": t * 1000, "oid": oid, "tid": tid, "cloid": CLOID}


def run(args, orders, fills, verdict="approve"):
    """orders: the order the venue returns for the client order id first, then any other order, looked up by its number."""
    by_oid = {o["order"]["order"]["oid"]: o for o in orders}

    def info(body):
        if body["type"] != "orderStatus":
            return fills
        return orders[0] if body["oid"] == CLOID else by_oid.get(body["oid"], {"status": "unknownOid"})

    r = tb.verify_trade(event(args, verdict), args, lambda e: {"valid": True}, info)
    return r["status"], r["valid"], r["status_reasons"]


print("control", run(BASE, [order()], [fill()]))

for early in (10, 250, 299):
    print(f"A {early:>3} s before the verdict", run(BASE, [order(t=T0 - early)], [fill(t=T0 - early)]))

RO = dict(BASE, side="sell", reduce_only=True, size="1")
second = order(side="A", reduceOnly=False, origSz="0.99", oid=6, limitPx="50000.0")
first = order(side="A", reduceOnly=True, origSz="0.01", oid=7, limitPx="50000.0")
print("B", run(RO, [first, second], [fill("0.99", "50010.0", tid=1, oid=6, side="A"), fill("0.01", "50010.0", tid=2, oid=7, side="A")]))

PO = dict(BASE, proceed_on=["approve"], accountable_party="desk")
print("C", run(PO, [order()], [fill()], verdict="reject"))
