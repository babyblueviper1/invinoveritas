"""Trade binding: prove that a Hyperliquid trade was governed by a specific prior verdict (2026-12-24).

The payment version is services/execution_binding.py. Here the carrier is the order's own client order id (`cloid`, 16 bytes):
the agent places the order with cloid = the first 16 bytes of the verdict's `decision_ref`. The decision_ref is a sha256 over the
verdict's fields, one of them a 128-bit random nonce our server draws for each verdict, so the id could not have been worked out
before the verdict was issued, and Hyperliquid's public API returns the cloid with the order and with every fill. Nobody has to trust us or the agent for that part.

Privacy: signed verdicts are published, so an unsalted cloid lets anyone tie the verdict to the trading account. Put a random
`salt` (openssl rand -hex 16) in the args and it goes into the cloid too; only those given the args can make the link.

The verdict binds these args (sha256 over RFC 8785 JCS, /review's action_binding.args). Numbers are STRINGS:
  {"venue": "hyperliquid", "network": "mainnet" | "testnet", "account": "0x...", "coin": "BTC", "side": "buy" | "sell",
   "size": "0.01", "limit_px": "50000", "reduce_only": false}
  size is the most that may trade in total, limit_px the worst price allowed. Optional: salt, trigger_px (needed for a trigger order),
  max_verdict_age_seconds, valid_before, proceed_on, accountable_party, and anything else you want on the record.

Checks: proof_valid, args_bound, order_found, order_matches (coin, side, size, limit, reduce-only, trigger; every order that traded
under this cloid), after_verdict (no order or fill is older than the verdict), fills_within_size (everything traded under this
cloid, over all its orders), fills_within_limit, fills_match_market, verdict_permits (the verdict is in the signed proceed_on, or
is approve / approve_with_concerns when none was signed; a reject never permits).
status: unsigned | invalid | no_order | unconfirmed | unfilled | not_approved | stale | valid, in that order of precedence.
2026-12-24, after an outside review of the first version: after_verdict, verdict_permits and the check of every order are new.
`valid` is true only when something traded, every check passed and the fill history could be read in full (`stale` keeps it true:
the trade is the one approved, but the order was placed or last changed after the verdict's freshness window).
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.request
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Optional

INFO_URLS = {"mainnet": "https://api.hyperliquid.xyz/info", "testnet": "https://api.hyperliquid-testnet.xyz/info"}
DEFAULT_MAX_VERDICT_AGE_S = 120
MAX_VERDICT_AGE_CAP_S = 86_400
PAGE, MAX_PAGES = 2000, 4             # userFillsByTime returns at most 2000 fills a call
CLOCK_SLACK_MS = 300_000              # fills are read from this long before the verdict, so an early one is seen and refused
EARLY_SLACK_MS = 2_000                # our clock against Hyperliquid's block time
MAX_ORDERS = 10                       # other orders under the same id that are looked up
PERMITTING = ("approve", "approve_with_concerns")

ESTABLISHES = [
    "the verdict was issued by the published invinoveritas key and has not been altered",
    "the verdict committed to these exact order terms (account, coin, side, largest size, worst price)",
    "the verdict was one that permits the trade, and no order or fill under its id is older than the verdict",
    "the order carries the verdict's fingerprint as its client order id, so that id was chosen after the verdict existed",
    "every order that traded under that id had the approved terms, and together they stayed within the approved size and price",
]
DOES_NOT_ESTABLISH = [
    "that the reviewer saw complete and accurate context (the artifact is caller-supplied)",
    "that the verdict was correct, or that the trade was a good one",
    "that the account placed no other orders without a verdict (enforcement is the trader's)",
    "which key signed the order: Hyperliquid's public order data names the account, not the agent wallet",
    "anything beyond what Hyperliquid's API reports; it is the only source for the order and its fills",
]


def trade_cloid(decision_ref: str, salt: Optional[str] = None) -> str:
    """The Hyperliquid client order id that binds an order to a verdict: the first 16 bytes of the decision_ref digest, or, with
    a salt (32+ hex characters, bound in the args), of sha256("<decision_ref hex>:<salt>") so that nobody without the salt can
    connect the public verdict to the public order."""
    h = str(decision_ref or "").split(":", 1)[-1].lower().removeprefix("0x")
    if len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
        raise ValueError("decision_ref is not a 32-byte hex digest")
    if salt is None:
        return "0x" + h[:32]
    if not (isinstance(salt, str) and 32 <= len(salt) <= 128 and all(c in "0123456789abcdef" for c in salt)):
        raise ValueError("salt must be 32 to 128 lowercase hex characters")
    return "0x" + hashlib.sha256(f"{h}:{salt}".encode()).hexdigest()[:32]


def args_hash(args: dict) -> str:
    """sha256 over RFC 8785 JCS. Uses rfc8785 when installed; the fallback is exact for ASCII keys without floats."""
    try:
        import rfc8785
        raw = rfc8785.dumps(args)
    except ImportError:
        def ok(x: Any) -> bool:
            if isinstance(x, dict):
                return all(isinstance(k, str) and k.isascii() and ok(v) for k, v in x.items())
            return all(ok(v) for v in x) if isinstance(x, list) else not isinstance(x, float)
        if not ok(args):
            raise ValueError("these args need `pip install rfc8785` (floats or non-ASCII keys)")
        raw = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _dec(x: Any) -> Optional[Decimal]:
    if isinstance(x, (bool, float)) or x is None:
        return None
    try:
        d = Decimal(str(x))
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _int(x: Any) -> Optional[int]:
    try:
        return int(str(x))
    except (TypeError, ValueError):
        return None


def args_error(args: dict) -> Optional[str]:
    if args.get("venue") != "hyperliquid":
        return "args.venue must be \"hyperliquid\""
    if args.get("network", "mainnet") not in INFO_URLS:
        return "args.network must be mainnet or testnet"
    a = args.get("account")
    if not (isinstance(a, str) and len(a) == 42 and a.startswith("0x") and all(c in "0123456789abcdef" for c in a[2:].lower())):
        return "args.account must be a 0x address"
    if not (isinstance(args.get("coin"), str) and 0 < len(args["coin"]) <= 40):
        return "args.coin is missing"
    if args.get("side") not in ("buy", "sell"):
        return "args.side must be buy or sell"
    for k in ("size", "limit_px") + (("trigger_px",) if args.get("trigger_px") is not None else ()):
        d = _dec(args.get(k)) if isinstance(args.get(k), str) else None
        if d is None or d <= 0:
            return f"args.{k} must be a positive number written as a string"
    if not isinstance(args.get("reduce_only", False), bool):
        return "args.reduce_only must be true or false"
    return None


def _info_call(network: str, body: dict, timeout: float = 10.0) -> Any:
    try:
        req = urllib.request.Request(INFO_URLS[network], data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "invinoveritas-verify-trade"})
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except Exception as e:
        raise RuntimeError(f"Hyperliquid read failed: {type(e).__name__}") from e


def _fills(call: Callable[[dict], Any], account: str, cloid: str, start_ms: int) -> tuple[list, bool]:
    """Every fill under this cloid since start_ms, and whether the history could be read to its end."""
    found, seen = [], set()
    for _ in range(MAX_PAGES):
        page = call({"type": "userFillsByTime", "user": account, "startTime": start_ms}) or []
        for f in page:
            if str(f.get("cloid") or "").lower() == cloid and (f.get("tid"), f.get("oid")) not in seen:
                seen.add((f.get("tid"), f.get("oid")))
                found.append(f)
        if len(page) < PAGE:
            return found, True
        nxt = max(int(f["time"]) for f in page)
        if nxt <= start_ms:
            return found, False
        start_ms = nxt                       # same millisecond again: duplicates are dropped by trade id
    return found, False


def _window(content: dict, args: dict, override: Any) -> tuple[Optional[int], str]:
    at = _int(content.get("verified_at"))
    if at is None:
        return None, "verdict has no verified_at"
    bound, req = _int(args.get("max_verdict_age_seconds")), _int(override)
    if bound and bound > 0:
        age, why = bound, "max_verdict_age_seconds bound in the signed args"
    elif req and req > 0:
        age, why = req, "max_verdict_age_seconds from this request (verifier policy)"
    else:
        age, why = DEFAULT_MAX_VERDICT_AGE_S, f"default {DEFAULT_MAX_VERDICT_AGE_S} s"
    exp, vb = at + min(age, MAX_VERDICT_AGE_CAP_S), _int(args.get("valid_before"))
    return (vb, "valid_before bound in the signed args") if vb is not None and vb < exp else (exp, why)


RECORD_SCHEMA = "invinoveritas.trade_record.v1"


def recordable(r: dict) -> bool:
    """A result worth signing: the verdict and args are ours to speak for, and there is an order with a settled answer. A
    mismatch counts; a missing order, an unfilled one or an unreadable history does not."""
    c = r.get("checks") or {}
    return bool(c.get("proof_valid") and c.get("args_bound") and c.get("order_found") and r.get("status") in ("valid", "stale", "invalid", "not_approved"))


def record_body(event: dict, args: dict, r: dict, now: Optional[int] = None) -> dict:
    """The unsigned trade record: what the verdict approved, what Hyperliquid reports, and whether they match, as of checked_at."""
    if not recordable(r):
        raise ValueError(f"nothing to record: status is {r.get('status')}")
    keep = ("valid", "status", "status_reasons", "checks", "cloid", "order", "fills", "fills_complete", "verdict_expires_at", "freshness_basis", "seconds_late", "executed_despite_reject",
            "declared_execution_policy")
    return {"schema": RECORD_SCHEMA, "platform": "invinoveritas", "checked_at": int(now if now is not None else time.time()),
            "source": INFO_URLS[args.get("network", "mainnet")], # nested: a top-level decision_ref means "this event's own" to /verify-proof and the offline verifiers
            "approval": {"issuer": "invinoveritas", "verdict": r.get("verdict"), "decision_ref": r.get("decision_ref"),
                         "verified_at": r.get("verified_at"), "verdict_event_id": event.get("id")},
            "approved_terms": args, "approved_terms_sha256": args_hash(args), **{k: r[k] for k in keep if k in r},
            "establishes": ([x for x in ESTABLISHES] if r["valid"] else
                            ["the verdict committed to the terms above, and the trade carrying its fingerprint is not one this "
                             "verdict approved, for the reasons in status_reasons"]),
            "does_not_establish": DOES_NOT_ESTABLISH + ["anything traded under this client order id after checked_at"]}


def verify_trade(event: dict, args: dict, verify_fn: Callable[[dict], dict], info: Optional[Callable[[dict], Any]] = None,
                 *, max_verdict_age_seconds: Any = None) -> dict:
    """verify_fn(event) -> {"valid": bool}; info(body) -> Hyperliquid's /info answer (tests inject it)."""
    checks: dict[str, bool] = {}
    out: dict[str, Any] = {"schema": "invinoveritas.trade_binding.v1", "valid": False, "status": None, "status_reasons": [],
                           "checks": checks, "establishes_if_valid": ESTABLISHES, "does_not_establish": DOES_NOT_ESTABLISH}

    def done(status: str, *why: str) -> dict:
        out["status"], out["valid"] = status, status in ("valid", "stale")
        out["status_reasons"] = [w for w in why if w]
        out["executed_despite_reject"] = bool(status == "not_approved" and out.get("verdict") == "reject")
        return out

    checks["proof_valid"] = bool((verify_fn(event) or {}).get("valid"))
    try:
        content = json.loads(event.get("content") or "{}")
    except (TypeError, ValueError):
        content = {}
    content = content if isinstance(content, dict) else {}
    out.update(verdict=content.get("verdict"), verified_at=content.get("verified_at"), decision_ref=content.get("decision_ref"))
    if not checks["proof_valid"]:
        return done("unsigned", "the verdict proof does not verify")
    bound = content.get("action_binding_args_hash")
    try:
        checks["args_bound"] = bool(bound) and args_hash(args) == bound
    except Exception:
        checks["args_bound"] = False
    if not checks["args_bound"]:
        return done("invalid", "these args are not the ones the verdict bound")
    err = args_error(args)
    if err:
        return done("invalid", err)
    try:
        cloid = trade_cloid(content.get("decision_ref"), args.get("salt"))
    except ValueError as e:
        return done("invalid", str(e))
    out["cloid"] = cloid
    po, who = args.get("proceed_on"), args.get("accountable_party")
    allowed = PERMITTING if po is None else po if isinstance(po, list) else []
    checks["verdict_permits"] = out["verdict"] != "reject" and out["verdict"] in allowed
    out["declared_execution_policy"] = (
        {"proceed_on": po, "accountable_party": who, "followed": (out["verdict"] in po) if isinstance(po, list) else None}
        if po is not None or who is not None else
        "none declared: which verdicts permitted execution, and who decided, is not in the signed record")

    account = args["account"].lower()
    call = info or (lambda b: _info_call(args.get("network", "mainnet"), b))
    st = call({"type": "orderStatus", "user": account, "oid": cloid}) or {}
    wrap = st.get("order") if st.get("status") == "order" else None
    checks["order_found"] = isinstance(wrap, dict) and isinstance(wrap.get("order"), dict)
    if not checks["order_found"]:
        return done("no_order", "this account has no order with the verdict's client order id (not placed, or no longer in "
                                "Hyperliquid's history)")
    o = wrap["order"]
    buy, size, limit = args["side"] == "buy", _dec(args["size"]), _dec(args["limit_px"])
    side = "B" if buy else "A"
    within = lambda px: px is not None and (px <= limit if buy else px >= limit)
    trig, at = _dec(args.get("trigger_px")), _int(content.get("verified_at"))
    not_before = at * 1000 - EARLY_SLACK_MS if at is not None else None

    def problems(o: dict) -> list:
        """Where an order under this id departs from the approved terms."""
        bad, sz = [], _dec(o.get("origSz"))
        if str(o.get("cloid") or "").lower() != cloid: bad.append("client order id")
        if o.get("coin") != args["coin"]: bad.append(f"coin is {o.get('coin')}")
        if o.get("side") != side: bad.append("side is " + {"B": "buy", "A": "sell"}.get(o.get("side"), "unknown"))
        if sz is None or sz > size: bad.append(f"size {o.get('origSz')} is over {args['size']}")
        if not within(_dec(o.get("limitPx"))): bad.append(f"limit {o.get('limitPx')} is worse than {args['limit_px']}")
        if bool(o.get("reduceOnly")) != args.get("reduce_only", False): bad.append(f"reduce-only is {bool(o.get('reduceOnly'))}")
        if bool(o.get("isTrigger")) != (trig is not None) or (trig is not None and _dec(o.get("triggerPx")) != trig):
            bad.append("trigger differs from the approved one")
        return bad

    def early(ms: Any) -> bool:
        ms = _int(ms)
        return not_before is None or ms is None or ms < not_before

    o_sz, bad = _dec(o.get("origSz")), problems(o)
    placed = (_int(o.get("timestamp")) or 0) // 1000 or None
    out["order"] = {"oid": o.get("oid"), "coin": o.get("coin"), "side": {"B": "buy", "A": "sell"}.get(o.get("side")),
                    "size": o.get("origSz"), "limit_px": o.get("limitPx"), "reduce_only": bool(o.get("reduceOnly")),
                    "status": wrap.get("status"), "placed_or_changed_at": placed}

    start = (_int(content.get("verified_at")) or placed or 0) * 1000 - CLOCK_SLACK_MS
    fills, complete = _fills(call, account, cloid, max(0, start))
    szs = [_dec(f.get("sz")) for f in fills]
    pxs = [_dec(f.get("px")) for f in fills]
    readable = all(s is not None and s > 0 for s in szs) and all(p is not None and p > 0 for p in pxs)
    total = sum((s for s in szs if s is not None), Decimal(0))
    checks["fills_within_size"] = readable and total <= size
    checks["fills_within_limit"] = readable and all(within(p) for p in pxs)
    checks["fills_match_market"] = all(f.get("coin") == args["coin"] and f.get("side") == side for f in fills)
    if fills and readable:
        avg = sum((s * p for s, p in zip(szs, pxs)), Decimal(0)) / total
        out["fills"] = {"count": len(fills), "size": format(total, "f"), "avg_px": format(avg.quantize(Decimal("1e-8")).normalize(), "f"),
                        "worst_px": format(max(pxs) if buy else min(pxs), "f"), "order_ids": sorted({f.get("oid") for f in fills}),
                        "first_at_ms": min(int(f["time"]) for f in fills), "last_at_ms": max(int(f["time"]) for f in fills)}
    else:
        out["fills"] = {"count": len(fills), "size": format(total, "f")}
    out["fills_complete"] = complete
    exp, basis = _window(content, args, max_verdict_age_seconds)
    out.update(verdict_expires_at=exp, freshness_basis=basis)

    # The id can carry more than one order (a changed order gets a new number): each one that traded must have the approved terms.
    others, unread, late_first = sorted({f.get("oid") for f in fills} - {o.get("oid")}, key=str), [], [o.get("timestamp")]
    for oid in others[:MAX_ORDERS]:
        x = call({"type": "orderStatus", "user": account, "oid": oid}) or {}
        x = ((x.get("order") or {}).get("order") if x.get("status") == "order" else None) or None
        if not isinstance(x, dict):
            unread.append(oid)
            continue
        late_first.append(x.get("timestamp"))
        bad += [f"order {oid}: {w}" for w in problems(x)]
    unread += others[MAX_ORDERS:]
    checks["order_matches"] = not bad and not unread
    checks["after_verdict"] = not any(early(t) for t in late_first) and not any(early(f.get("time")) for f in fills)
    failed = [k for k in ("after_verdict", "fills_within_size", "fills_within_limit", "fills_match_market") if not checks[k]]
    if bad or failed:
        return done("invalid", ("order does not match: " + "; ".join(bad)) if bad else "", ("failed " + ", ".join(failed)) if failed else "")
    # A filled order must have its fills in the history we read, or the total above means nothing.
    of_order = sum((s for f, s in zip(fills, szs) if f.get("oid") == o.get("oid")), Decimal(0))
    if unread:
        return done("unconfirmed", f"Hyperliquid did not return {len(unread)} other order(s) that traded under this id, so their terms are unknown")
    if not complete:
        return done("unconfirmed", "the account's fill history is too long to read to its end here")
    # "filled" also covers an IOC that traded only partly: `sz` is what was left, so origSz - sz is what traded.
    if wrap.get("status") == "filled" and of_order < o_sz - (_dec(o.get("sz")) or 0):
        return done("unconfirmed", "Hyperliquid reports more traded on this order than its fill history shows")
    if not fills:
        return done("unfilled", f"the order matches the verdict; nothing has traded (order is {wrap.get('status')})")
    if not checks["verdict_permits"]:
        return done("not_approved", f"the order and its fills match the terms, but the verdict was {out['verdict']}"
                                    + ("" if po is None else f" and the signed proceed_on is {po}"))
    if exp is not None and placed and placed > exp:
        out["seconds_late"] = placed - exp
        return done("stale", f"order placed or last changed {placed - exp} s after the verdict's freshness window")
    return done("valid")
