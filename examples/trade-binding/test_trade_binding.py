"""Run: python3 test_trade_binding.py (no network; needs `pip install rfc8785`). Every tamper must fail its own check; Hyperliquid's answers are injected (shapes copied from the live API)."""
import copy
import json
import unittest

import trade_binding as tb

ACC, DREF, T0 = "0x" + "ab" * 20, "sha256:" + "c1" * 32, 1_798_000_000
CLOID = "0x" + "c1" * 16
ARGS = {"venue": "hyperliquid", "network": "mainnet", "account": ACC, "coin": "BTC", "side": "buy", "size": "0.02",
        "limit_px": "50000", "reduce_only": False}


def event(args=ARGS, verdict="approve", **kw):
    return {"content": json.dumps(dict({"decision_ref": DREF, "action_binding_args_hash": tb.args_hash(args), "verdict": verdict,
                                        "verified_at": T0}, **kw))}


def order(status="filled", t=T0 + 5, **kw):
    o = {"coin": "BTC", "side": "B", "limitPx": "50000.0", "sz": "0.0", "oid": 7, "timestamp": t * 1000, "isTrigger": False,
         "triggerPx": "0.0", "reduceOnly": False, "origSz": "0.02", "tif": "Ioc", "cloid": CLOID}
    o.update(kw)
    return {"status": "order", "order": {"order": o, "status": status, "statusTimestamp": t * 1000}}


def fill(sz="0.02", px="49990.0", tid=1, oid=7, cloid=CLOID, coin="BTC", side="B", t=T0 + 5):
    return {"coin": coin, "px": px, "sz": sz, "side": side, "time": t * 1000, "oid": oid, "tid": tid, "cloid": cloid}


def run(st=None, fills=None, args=ARGS, ev=None, signed=True, pages=None, others=None, **kw):
    pages = iter(pages) if pages else None
    def info(b):
        if b["type"] == "orderStatus":
            assert b["user"] == ACC
            if b["oid"] != CLOID:
                return (others or {}).get(b["oid"], {"status": "unknownOid"})
            return st if st is not None else order()
        return next(pages) if pages else ([fill()] if fills is None else fills)
    return tb.verify_trade(ev or event(args), args, lambda e: {"valid": signed}, info, **kw)


class TestTradeBinding(unittest.TestCase):
    def fails(self, r, status, check=None):
        self.assertEqual(r["status"], status, r["status_reasons"])
        self.assertIs(r["valid"], False)
        self.assertTrue(r["status_reasons"])
        if check:
            self.assertIs(r["checks"][check], False)

    def test_valid(self):
        r = run()
        self.assertEqual((r["valid"], r["status"], r["cloid"]), (True, "valid", CLOID))
        self.assertTrue(all(r["checks"].values()))
        self.assertEqual((r["fills"]["size"], r["fills"]["avg_px"]), ("0.02", "49990"))

    def test_partial_fills_and_other_orders_ignored(self):
        r = run(fills=[fill("0.01", tid=1), fill("0.01", "49980", tid=2), fill("9", tid=3, cloid=None), fill("9", tid=4, cloid="0x" + "d" * 32)])
        self.assertEqual((r["status"], r["fills"]["size"], r["fills"]["count"]), ("valid", "0.02", 2))

    def test_unsigned_and_wrong_args(self):
        self.fails(run(signed=False), "unsigned", "proof_valid")
        self.fails(run(args=dict(ARGS, size="0.03"), ev=event()), "invalid", "args_bound")

    def test_order_mismatches(self):
        for kw in ({"coin": "ETH"}, {"side": "A"}, {"origSz": "0.021"}, {"limitPx": "50000.1"}, {"reduceOnly": True}, {"isTrigger": True},
                   {"cloid": "0x" + "d" * 32}, {"origSz": None}, {"limitPx": "NaN"}):
            with self.subTest(kw):
                self.fails(run(order(**kw)), "invalid", "order_matches")

    def test_sell_limit_is_a_floor(self):
        a = dict(ARGS, side="sell")
        self.assertEqual(run(order(side="A", limitPx="50010"), [fill(side="A", px="50010")], a)["status"], "valid")
        self.fails(run(order(side="A"), [fill(side="A", px="49999")], a), "invalid", "fills_within_limit")

    def test_id_reused_past_the_approved_size(self):
        self.fails(run(fills=[fill(tid=1), fill("0.001", tid=2, oid=8)], others={8: order(oid=8, origSz="0.001")}), "invalid", "fills_within_size")

    def test_modified_order_within_size(self):
        r = run(order(origSz="0.01"), [fill("0.01", tid=1, oid=6), fill("0.01", tid=2)], others={6: order(oid=6, origSz="0.01")})
        self.assertEqual((r["status"], r["fills"]["order_ids"]), ("valid", [6, 7]))

    def test_fill_outside_terms(self):
        self.fails(run(fills=[fill(px="50001")]), "invalid", "fills_within_limit")
        self.fails(run(fills=[fill(), fill("0.0", tid=2)]), "invalid", "fills_within_size")
        self.fails(run(fills=[fill(coin="ETH")]), "invalid", "fills_match_market")

    def test_no_order_unfilled_and_missing_history(self):
        self.fails(run({"status": "unknownOid"}), "no_order", "order_found")
        self.fails(run(order("open", sz="0.02"), []), "unfilled")
        self.fails(run(fills=[]), "unconfirmed")
        self.fails(run(fills=[fill("0.01")]), "unconfirmed")

    def test_partly_filled_ioc_is_reported_filled_with_a_remainder(self):
        self.assertEqual(run(order(sz="0.01"), [fill("0.01")])["status"], "valid")
        self.fails(run(order(sz="0.01"), [fill("0.009")]), "unconfirmed")

    def test_long_history(self):
        noise = lambda a: [fill("1", tid=a + i, cloid=None, t=T0 + a + i) for i in range(tb.PAGE)]
        ok = run(pages=[noise(10), noise(5000), [fill()]])
        self.assertEqual((ok["status"], ok["fills_complete"]), ("valid", True))
        self.fails(run(pages=[noise(10 + 3000 * k) for k in range(tb.MAX_PAGES)]), "unconfirmed")

    def test_page_overlap_not_counted_twice(self):
        page = [fill("1", tid=100 + i, cloid=None, t=T0) for i in range(tb.PAGE - 1)] + [fill()]
        self.assertEqual(run(pages=[page, [fill()]])["fills"]["count"], 1)

    def test_stale(self):
        r = run(order(t=T0 + 121))
        self.assertEqual((r["status"], r["valid"], r["seconds_late"]), ("stale", True, 1))
        self.assertEqual(run(order(t=T0 + 121), max_verdict_age_seconds=300)["status"], "valid")
        a = dict(ARGS, max_verdict_age_seconds=60)          # the signed window beats the caller's
        self.assertEqual(run(order(t=T0 + 90), args=a, max_verdict_age_seconds=300)["status"], "stale")

    def test_verdict_must_permit_the_trade(self):
        a = dict(ARGS, proceed_on=["approve"], accountable_party="desk")
        r = run(args=a, ev=event(a, "reject"))
        self.fails(r, "not_approved", "verdict_permits")
        self.assertEqual((r["executed_despite_reject"], r["declared_execution_policy"]["followed"]), (True, False))
        self.fails(run(ev=event(verdict="reject")), "not_approved")
        self.fails(run(args=a, ev=event(a, "approve_with_concerns")), "not_approved")
        self.assertEqual(run(ev=event(verdict="approve_with_concerns"))["status"], "valid")
        for po in (["reject"], ["approve", "reject"], [], "reject"):        # nothing signed makes a reject count as an approval
            b = dict(ARGS, proceed_on=po)
            self.fails(run(args=b, ev=event(b, "reject")), "not_approved")
        self.fails(run(ev=event(verdict=None)), "not_approved")
        self.fails(run(order(t=T0 + 500), ev=event(verdict="reject")), "not_approved")      # not hidden behind stale

    def test_nothing_under_the_id_may_be_older_than_the_verdict(self):
        self.fails(run(order(t=T0 - 299), [fill(t=T0 - 299)]), "invalid", "after_verdict")
        self.fails(run(order(t=T0 - 3), [fill()]), "invalid", "after_verdict")
        self.fails(run(fills=[fill("0.01", tid=1, t=T0 - 3), fill("0.01", tid=2)]), "invalid", "after_verdict")
        self.fails(run(order(origSz="0.01"), [fill("0.01", oid=6), fill("0.01", tid=2)], others={6: order(oid=6, origSz="0.01", t=T0 - 60)}),
                   "invalid", "after_verdict")
        self.assertEqual(run(order(t=T0), [fill(t=T0)])["status"], "valid")

    def test_every_order_under_the_id_needs_the_approved_terms(self):
        a = dict(ARGS, size="1", reduce_only=True)
        two = [fill("0.01", tid=1), fill("0.99", tid=2, oid=8)]
        st = order(origSz="0.01", reduceOnly=True)
        r = run(st, two, args=a, others={8: order(oid=8, origSz="0.99", reduceOnly=False)})
        self.fails(r, "invalid", "order_matches")
        self.assertIn("order 8: reduce-only is False", r["status_reasons"][0])
        self.assertEqual(run(st, two, args=a, others={8: order(oid=8, origSz="0.99", reduceOnly=True)})["status"], "valid")
        self.fails(run(st, two, args=a), "unconfirmed", "order_matches")
        many = [fill("0.01", tid=i, oid=100 + i) for i in range(tb.MAX_ORDERS + 1)]
        self.fails(run(st, [fill("0.01", tid=99)] + many, args=a, others={100 + i: order(oid=100 + i, origSz="0.01", reduceOnly=True) for i in range(20)}), "unconfirmed")

    def test_bad_args_never_pass(self):
        for kw in ({"venue": "x"}, {"network": "x"}, {"account": "0x1"}, {"side": "B"}, {"size": 0.02}, {"size": "0"}, {"size": "NaN"},
                   {"limit_px": "Infinity"}, {"limit_px": None}, {"reduce_only": "no"}, {"trigger_px": 5}):
            a = dict(ARGS, **kw)
            with self.subTest(kw):
                self.fails(run(args=a), "invalid")

    def test_trigger_order(self):
        a = dict(ARGS, trigger_px="49000")
        self.assertEqual(run(order(isTrigger=True, triggerPx="49000.0"), args=a)["status"], "valid")
        self.fails(run(order(isTrigger=True, triggerPx="49001"), args=a), "invalid", "order_matches")

    def test_cloid(self):
        self.assertEqual(tb.trade_cloid(DREF), CLOID)
        for x in ("", None, "sha256:12", "sha256:" + "z" * 64):
            self.assertRaises(ValueError, tb.trade_cloid, x)

    def test_salt_unlinks_the_order_from_the_public_verdict(self):
        salt = "5a" * 16
        c = tb.trade_cloid(DREF, salt)
        self.assertNotEqual(c, CLOID)
        self.assertNotEqual(c, tb.trade_cloid(DREF, "5b" * 16))
        a = dict(ARGS, salt=salt)
        info = lambda b: order(cloid=c) if b["type"] == "orderStatus" and b["oid"] == c else [fill(cloid=c)] if b["type"] != "orderStatus" else {}
        self.assertEqual(tb.verify_trade(event(a), a, lambda e: {"valid": True}, info)["status"], "valid")
        self.fails(run(args=dict(ARGS, salt="short")), "invalid")
        for x in ("", 5, "Z" * 32, "5A" * 16):
            self.assertRaises(ValueError, tb.trade_cloid, DREF, x)

    def test_fallback_hash_matches_rfc8785(self):
        import builtins
        real, want = builtins.__import__, tb.args_hash(ARGS)
        def no(name, *a, **k):
            if name == "rfc8785":
                raise ImportError
            return real(name, *a, **k)
        builtins.__import__ = no
        try:
            self.assertEqual(tb.args_hash(copy.deepcopy(ARGS)), want)
            self.assertRaises(ValueError, tb.args_hash, {"a": 1.5})
        finally:
            builtins.__import__ = real

    def test_record_only_for_settled_answers_and_keeps_mismatches(self):
        good, bad = run(), run(fills=[fill(px="50001")])
        rec = tb.record_body({"id": "e1"}, ARGS, good, now=5)
        self.assertEqual((rec["valid"], rec["status"], rec["checked_at"], rec["approved_terms"], rec["approval"]["verdict_event_id"]),
                         (True, "valid", 5, ARGS, "e1"))
        r2 = tb.record_body({"id": "e1"}, ARGS, bad)
        self.assertEqual((r2["valid"], r2["status"]), (False, "invalid"))
        self.assertNotIn(tb.ESTABLISHES[3], r2["establishes"])
        for r in (run(signed=False), run({"status": "unknownOid"}), run(order("open", sz="0.02"), []), run(fills=[]),
                  run(args=dict(ARGS, size="0.03"), ev=event())):
            self.assertRaises(ValueError, tb.record_body, {"id": "e1"}, ARGS, r)


if __name__ == "__main__":
    unittest.main()
