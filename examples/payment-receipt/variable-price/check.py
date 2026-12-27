#!/usr/bin/env python3
"""Check the variable-price x402 fixture (Synap402, 2026-12-01) from the files in this directory, standard library only.

For each paid run (runs/4-short, runs/5-long):
  1. terms_hash   = sha256 over the accepted x402 requirement (terms.json "accepted", sorted keys, no whitespace)
  2. request_hash = sha256 over canonical JSON {method, url, body_sha256}, body_sha256 over request-<short|long>.json byte for byte
  3. output_hash  = sha256 over canonical JSON {status, content_type, content_encoding, body_sha256}, body_sha256 over
                    delivered_body.json (the body after Content-Encoding is undone)
  4. the verdict's bound args carry terms_hash, request_hash, the seller's payTo, the amount and the resource URL; the
     authorization nonce equals the verdict's decision_ref; the authorization fields equal the bound args
  5. the receipt's terms_hash / output_hash / payee / amount / settlement match the above; receipt and verdict event ids
     = sha256 of their NIP-01 serialization (signatures: POST https://api.babyblueviper.com/verify-proof or any Nostr library)
Across runs: the same seller, model and max_tokens; the amount differs and is bound to the request that priced it.
runs/3-free-first-call: an authorization was signed (nonce = decision_ref) and nothing settled; the seller's body says
first-call free. With --rpc the nonce is shown unused on chain.

With --rpc <Base JSON-RPC URL>: for each paid run, AuthorizationUsed(payer, decision_ref) and Transfer(payer -> payTo, amount)
in the settlement tx; for the free call, USDC authorizationState(payer, nonce) == 0 after validBefore (inside the window it is OPEN: still spendable); and the credit chain replayed in chain
order (settlement block, log index), naming the first divergent receipt and whether the offset closes (local reorder) or
persists (a settlement never credited, or a credit with no on-chain transfer).

usage: python3 check.py [--rpc https://base-rpc.publicnode.com] [--accept-safe | --accept-head-margin <seconds>]
"""
import hashlib, json, sys, time, urllib.error, urllib.request
from pathlib import Path

H = Path(__file__).resolve().parent
ok = True
canon = lambda o: json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
sha = lambda b: "sha256:" + hashlib.sha256(b).hexdigest()
RPC = sys.argv[sys.argv.index("--rpc") + 1] if "--rpc" in sys.argv else None
ACCEPT_HEAD_S = int(sys.argv[sys.argv.index("--accept-head-margin") + 1]) if "--accept-head-margin" in sys.argv else None
ACCEPT_SAFE = "--accept-safe" in sys.argv   # 12-07 (Linkrra): "safe" = the L2 batch is already posted on L1, ~1-2 min behind the head
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bip340, eip3009   # standard library only, copied beside this script
PUBLISHED_KEY = "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7"   # keys/governance-pubkey.json, active since 2026-05-20
AU = "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5"  # AuthorizationUsed(address,bytes32)
TR = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"  # Transfer(address,address,uint256)
CHAINPOS = {}  # run -> (block, logIndex) of its settlement Transfer (--rpc); the chain order a third party can recompute


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def rpc(method, params, soft=False):
    """One JSON-RPC call. A public RPC drops calls as HTTP 429/502 (urlopen raises) or as a JSON-RPC error: retry once either way
    (Linkrra, 12-06), then say what failed. soft=True returns (None, error) instead of exiting, for the caller to decide."""
    q = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(RPC, data=q, headers={"Content-Type": "application/json", "User-Agent": "receipt-check/1"})
    err = None
    for attempt in (1, 2):
        try:
            out = json.loads(urllib.request.urlopen(req, timeout=30).read())
        except (urllib.error.URLError, TimeoutError, ValueError) as e:      # HTTPError is a URLError
            err = {"http": f"{type(e).__name__}: {str(e)[:120]}"}; time.sleep(1.5); continue
        if "result" in out:
            return (out["result"], None) if soft else out["result"]
        err = out.get("error") or {"message": "no result"}
        if soft: return None, err
        time.sleep(1.5)
    if soft: return None, err
    raise SystemExit(f"RPC error on {method}: {err} -- cannot check against the chain, re-run (nothing was concluded)")


def nip01(e):
    ser = json.dumps([0, e["pubkey"], e["created_at"], e["kind"], e["tags"], e["content"]], separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(ser.encode()).hexdigest()


def load(run):
    d = H / "runs" / run
    j = lambda f: json.loads((d / f).read_text())
    return d, j("terms.json"), j("verdict.json"), {t["step"]: t for t in j("trace.json")}


amounts = {}
for run, req_file in (("4-short", "request-short.json"), ("5-long", "request-long.json")):
    print(f"== {run}")
    d, terms, verdict, step = load(run)
    acc = terms["accepted"]
    args = verdict["action_binding"]["args"]
    body = (d / "delivered_body.json").read_bytes()
    resp = json.loads((d / "response.json").read_text())
    rec = json.loads((d / "receipt.json").read_text())
    receipt = rec["response"]["receipt"]
    req_body = (H / req_file).read_bytes()
    terms_hash = sha(canon(acc))
    request_hash = sha(canon({"method": "POST", "url": terms["resource"]["url"], "body_sha256": hashlib.sha256(req_body).hexdigest()}))
    body_sha = hashlib.sha256(body).hexdigest()
    output_hash = sha(canon({"status": resp["status"], "content_type": resp["content_type"],
                             "content_encoding": resp["content_encoding"], "body_sha256": body_sha}))
    check("1 terms_hash recomputes from terms.json", terms_hash == terms["terms_hash"] == args["terms_hash"], terms_hash)
    check(f"2 request_hash recomputes from {req_file}", request_hash == args["request_hash"], request_hash)
    check("3 delivered_body.json sha256 == response.json body_sha256", body_sha == resp["body_sha256"])
    check("3 output_hash recomputes from response.json + delivered_body.json", output_hash == step["delivered"]["output_hash"], output_hash)
    check("4 verdict binds payTo, amount and resource url", args["to"].lower() == acc["payTo"].lower()
          and args["amount_atomic"] == str(acc["amount"]) and args["resource_url"] == terms["resource"]["url"])
    content = json.loads(verdict["proof_event"]["content"])
    check("4 verdict was not reject", verdict["verdict"] != "reject", verdict["verdict"])
    dref = step["verdict"]["decision_ref"].split(":", 1)[1]
    auth = step["authorization_signed"]["authorization"]
    check("4 authorization nonce == decision_ref", auth["nonce"].lower().removeprefix("0x") == dref)
    check("4 authorization fields == bound args", (auth["from"].lower(), auth["to"].lower(), str(auth["value"]), str(auth["validAfter"]), str(auth["validBefore"]))
          == (args["from"].lower(), args["to"].lower(), args["amount_atomic"], args["valid_after"], args["valid_before"]))
    check("4 verdict event id = sha256(NIP-01)", nip01(verdict["proof_event"]) == verdict["proof_event"]["id"])
    pf = content["decision_ref_preimage_fields"]
    check("4 decision_ref recomputes from the signed content", content["decision_ref"] == "sha256:" + dref
          and {"verdict", "verified_at", "action_binding_args_hash"} <= set(pf) and sha(canon({k: content.get(k) for k in pf})) == content["decision_ref"])
    check("5 receipt request carries terms_hash and output_hash", rec["request"]["terms_hash"] == terms_hash and rec["request"]["output_hash"] == output_hash)
    check("5 receipt observed amount and payee on chain", receipt.get("amount_matches") is True and receipt.get("payee_matches") is True
          and receipt.get("observed_amount") == args["amount_atomic"])
    tx = step["delivered"]["settlement"]["transaction"]
    check("5 receipt tx == the seller's settlement tx", rec["request"]["tx_hash"].lower() == tx.lower(), tx)
    check("5 receipt event id = sha256(NIP-01)", nip01(rec["response"]["event"]) == rec["response"]["event"]["id"])
    delivered = json.loads(body)
    amounts[run] = (int(args["amount_atomic"]), delivered["usage"]["prompt_tokens"], delivered["usage"]["completion_tokens"],
                    delivered.get("payment", {}).get("creditsGranted"), json.loads(req_body)["model"], json.loads(req_body)["max_tokens"])
    if RPC:
        r = rpc("eth_getTransactionReceipt", [tx])
        usdc = args["token"].lower()
        check("rpc tx succeeded", r["status"] == "0x1")
        check("rpc AuthorizationUsed(payer, decision_ref)", any(l["address"].lower() == usdc and l["topics"][0] == AU
              and l["topics"][1][-40:] == args["from"].lower()[2:] and l["topics"][2][2:] == dref for l in r["logs"]))
        check("rpc Transfer(payer -> payTo, amount)", any(l["address"].lower() == usdc and l["topics"][0] == TR
              and l["topics"][1][-40:] == args["from"].lower()[2:] and l["topics"][2][-40:] == args["to"].lower()[2:]
              and int(l["data"], 16) == int(args["amount_atomic"]) for l in r["logs"]))
        for l in r["logs"]:
            if l["address"].lower() == usdc and l["topics"][0] == TR and int(l["data"], 16) == int(args["amount_atomic"]):
                CHAINPOS[run] = (int(r["blockNumber"], 16), int(l["logIndex"], 16))

print("== across runs")
s, l = amounts["4-short"], amounts["5-long"]
check("same model and max_tokens in both requests", s[4:] == l[4:], f"{s[4]}, max_tokens {s[5]}")
check("amount differs with the request", s[0] != l[0], f"short {s[0]} atomic for {s[1]} prompt tokens, long {l[0]} for {l[1]}")
print(f"     usage: short {s[1]} in / {s[2]} out; long {l[1]} in / {l[2]} out")
# seller's off-chain credit ledger for the paying wallet: granted = whole payment in credits, charged = this call,
# remaining = running balance. Same wallet in both runs, so the long run opens at the short run's remaining balance.
# The chain opens at run 3 (Linkrra, 2026-12-01): same payer, free first call (granted once to a wallet with no prior
# payment on the seller's ledger), credits nothing, so the opening balance is 0 by the seller's published rule, not by
# assumption. Still the seller's word for anything before run 3 (e.g. a card top-up).
free = json.loads((H / "runs" / "3-free-first-call" / "delivered_body.json").read_text())["payment"]
payers = {json.loads((H / "runs" / r / "delivered_body.json").read_text())["payment"]["payerAddress"].lower()
          for r in ("3-free-first-call", "4-short", "5-long")}
check("credits open at run 3: same payer, free first call, nothing charged or granted",
      len(payers) == 1 and free.get("free") is True and free.get("reason") == "first-call"
      and free.get("charged") is False and not free.get("creditsGranted"), f"payer {payers.pop()}")
# 2026-12-04 (Linkrra): calls from one wallet can be in flight at once, so the order responses ARRIVE in is not the order the
# seller CHARGED them. The chain is therefore not walked in run order: credit_order() finds every order of the paid calls in
# which each call opens at the previous call's remaining balance (from 0 after the free first call). Exactly one such order
# = the charge order, recovered from the numbers alone; none = a real gap in the chain; more than one = the receipts cannot
# say which call was charged first (a balance-before or per-wallet sequence field from the seller would settle it).
from itertools import permutations
def credit_order(pays, opening=0):
    """pays: {run: payment block}. -> list of run orders whose credit arithmetic closes from `opening`."""
    ok = []
    for order in permutations(sorted(pays)):
        bal = opening
        for r in order:
            p = pays[r]
            if bal + p["creditsGranted"] - p["creditsCharged"] != p["creditsRemaining"]:
                break
            bal = p["creditsRemaining"]
        else:
            ok.append(list(order))
    return ok
paid = {r: json.loads((H / "runs" / r / "delivered_body.json").read_text())["payment"] for r in ("4-short", "5-long")}
orders = credit_order(paid)
check("credit chain closes in exactly one charge order, found from the numbers, not from arrival order",
      len(orders) == 1, f"orders that close: {orders}")
if len(orders) == 1:
    bal = 0
    for run in orders[0]:
        p = paid[run]
        print(f"     {run}: {bal} + granted {p['creditsGranted']} - charged {p['creditsCharged']} = remaining {p['creditsRemaining']}"
              f" (unused part of this payment {p['creditsGranted'] - p['creditsCharged']})")
        bal = p["creditsRemaining"]
# self-test of the ordering rule on the same numbers: presenting the two calls in reverse still recovers the one order,
# a tampered remaining balance closes in no order, and two calls with identical credit figures are reported ambiguous.
_rev = dict(reversed(list(paid.items())))
_bad = {r: dict(p) for r, p in paid.items()}; _bad["5-long"]["creditsRemaining"] += 1
# remaining is an absolute running balance, so the numbers fix the order unless calls leave it unchanged; two such calls
# (each granted exactly what it was charged) are the case the receipts cannot order
_twin = {"a": {"creditsGranted": 5, "creditsCharged": 5, "creditsRemaining": 0},
         "b": {"creditsGranted": 7, "creditsCharged": 7, "creditsRemaining": 0}}
check("ordering rule: reversed arrival -> same single order; tampered balance -> no order; ambiguous pair -> 2 orders",
      credit_order(_rev) == orders and credit_order(_bad) == [] and len(credit_order(_twin)) == 2)

# 2026-12-05 (Linkrra): when the chain does not close, say WHICH receipt diverges and WHAT KIND of divergence it is. Walk the
# receipts in CHAIN order (settlement block, then log index: recomputable without trusting buyer or seller), keep our own
# running balance from the grants and charges, and compare it with each receipt's stated remaining balance.
#   offset 0 everywhere                      -> consistent
#   offset appears, then returns to 0        -> local reorder: the seller applied adjacent calls in another order; their
#                                               combined change matches and the replay lines up again (no money missing)
#   offset appears and never returns to 0    -> persistent offset: a settlement never credited, or a credit with no
#                                               on-chain transfer -- money is unaccounted for from that receipt on
#   offset appears at one of the last two     -> open: a reorder of the last pair and a missing credit look the same until
#   receipts and has not returned to 0           the next receipt; it decides (reported as such, never as either)
def replay(pays, order, opening=0):
    """-> (kind, first divergent run or None, run where it closes or None, final offset)."""
    bal, first, closed, off, pos = opening, None, None, 0, {}
    for i, r in enumerate(order):
        pos[r] = i
        p = pays[r]
        bal += p["creditsGranted"] - p["creditsCharged"]
        off = p["creditsRemaining"] - bal
        if off and first is None:
            first = r
        if not off and first is not None and closed is None:
            closed = r
        if off and closed is not None:            # diverged again after closing: report the persistent part
            closed = None
    if first is None:
        return "consistent", None, None, 0
    if off == 0 and closed is not None:
        return "local reorder", first, closed, 0
    if pos[first] >= len(order) - 2:
        return "open", first, None, off
    return "persistent offset", first, None, off

# self-test on synthetic receipts (seller-stated remaining computed in the seller's own order)
def _seller(rows, seller_order, extra=None, skip=None):
    out, bal = {}, 0
    for k in seller_order:
        g, c = rows[k]
        if k == skip: g = 0                      # settlement never credited
        bal += g - c + (extra.get(k, 0) if extra else 0)
        out[k] = {"creditsGranted": rows[k][0], "creditsCharged": c, "creditsRemaining": bal}
    return out
_rows = {"r1": (1000, 400), "r2": (1367, 900), "r3": (1000, 700), "r4": (1200, 1100)}
_chain = ["r1", "r2", "r3", "r4"]
_t = {"honest": replay(_seller(_rows, _chain), _chain),
      "reorder": replay(_seller(_rows, ["r1", "r3", "r2", "r4"]), _chain),
      "missing": replay(_seller(_rows, _chain, skip="r2"), _chain),
      "extra":   replay(_seller(_rows, _chain, extra={"r3": 250}), _chain),
      "tail":    replay(_seller(_rows, ["r1", "r2", "r4", "r3"]), _chain)}
check("divergence rule: honest -> consistent; adjacent reorder -> local reorder, lines up after the pair; uncredited "
      "settlement -> persistent offset from that receipt; a divergence in the last two receipts -> open (next receipt decides)",
      _t["honest"][0] == "consistent" and _t["reorder"][:3] == ("local reorder", "r2", "r4")
      and _t["missing"][:2] == ("persistent offset", "r2") and _t["missing"][3] == -1367
      and _t["extra"][:2] == ("open", "r3") and _t["extra"][3] == 250 and _t["tail"][:2] == ("open", "r3"), json.dumps(_t))
if CHAINPOS and len(CHAINPOS) == len(paid):
    chain = sorted(paid, key=lambda r: CHAINPOS[r])
    kind, first, closed, off = replay(paid, chain)
    print(f"     chain order (block, logIndex): {[(r, CHAINPOS[r]) for r in chain]} -> {kind}"
          + (f", first divergent receipt {first}" if first else "") + (f", closes at {closed}" if closed else "")
          + (f", offset {off}" if off else ""))
    check("credits replayed in chain order: no persistent offset", kind != "persistent offset", kind)
else:
    print("     chain-order replay needs --rpc (settlement block + log index); the order-search above runs without it")

print("== verdict binding (all runs with a verdict)")
for _run in sorted(p.name for p in (H / "runs").iterdir() if (p / "verdict.json").exists()):
    _v = json.loads((H / "runs" / _run / "verdict.json").read_text())
    if "action_binding" not in _v: continue
    _c = json.loads(_v["proof_event"]["content"])
    # 12-07: the args the authorization is compared with must themselves be the signed ones (found while testing Linkrra's case:
    # an edited validBefore in trace.json passed). Canonical JSON = sorted keys, no whitespace, as the server hashes it.
    check(f"{_run}: signed action_binding_args_hash = sha256(canonical args)",
          _c.get("action_binding_args_hash") == "sha256:" + hashlib.sha256(json.dumps(_v["action_binding"]["args"], sort_keys=True,
          separators=(",", ":"), ensure_ascii=False).encode()).hexdigest())
    check(f"{_run}: verdict event id = sha256(NIP-01)", nip01(_v["proof_event"]) == _v["proof_event"]["id"])
    # 12-07 (Linkrra): a CONSISTENT edit (args, args hash, event id and trace all changed, old signature kept) passed every hash check
    # above. Only the signatures catch it, so both are verified here, offline: the verdict's BIP-340 signature under our published key,
    # and the payer's EIP-3009 (EIP-712) signature, which must recover the payer the verdict bound.
    _e = _v["proof_event"]
    check(f"{_run}: verdict event BIP-340 signature under the published key", _e["pubkey"] == PUBLISHED_KEY
          and bip340.verify(bytes.fromhex(_e["pubkey"]), bytes.fromhex(_e["id"]), bytes.fromhex(_e["sig"])), _e["pubkey"][:16] + "..")
    check(f"{_run}: every key the signed content names is the published key",
          all(k in (None, PUBLISHED_KEY) for k in (_c.get("key_id"), _c.get("verifier_pubkey"))))
    _t = {x["step"]: x for x in json.loads((H / "runs" / _run / "trace.json").read_text())}
    if "authorization_signed" in _t:
        _a, _ba = _t["authorization_signed"]["authorization"], _v["action_binding"]["args"]
        try:
            _signer = eip3009.ecrecover(eip3009.transfer_with_authorization_digest(_a, int(_ba["chain"].split(":")[1]), _ba["token"]),
                                        bytes.fromhex(_t["authorization_signed"]["signature"].lower().removeprefix("0x")))
        except (ValueError, KeyError) as _err:
            _signer = f"unrecoverable: {_err}"
        check(f"{_run}: EIP-3009 signature recovers the bound payer (USDC EIP-712 domain, bound chain + token)",
              _signer == _ba["from"].lower(), _signer)
    _rf = H / "runs" / _run / "receipt.json"
    if _rf.exists():
        _re = json.loads(_rf.read_text())["response"]["event"]
        check(f"{_run}: receipt event BIP-340 signature under the published key", _re["pubkey"] == PUBLISHED_KEY
              and nip01(_re) == _re["id"] and bip340.verify(bytes.fromhex(_re["pubkey"]), bytes.fromhex(_re["id"]), bytes.fromhex(_re["sig"])))

OPEN = []
print("== 3-free-first-call")
d, terms, verdict, step = load("3-free-first-call")
free = json.loads((d / "delivered_body.json").read_text()).get("payment", {})
dref = step["verdict"]["decision_ref"].split(":", 1)[1]
auth = step["authorization_signed"]["authorization"]
check("authorization signed with nonce == decision_ref", auth["nonce"].lower().removeprefix("0x") == dref)
_fa = verdict["action_binding"]["args"]
check("authorization fields == the verdict's signed args (from, to, value, validAfter, validBefore)",
      (auth["from"].lower(), auth["to"].lower(), str(auth["value"]), str(auth["validAfter"]), str(auth["validBefore"]))
      == (_fa["from"].lower(), _fa["to"].lower(), _fa["amount_atomic"], _fa["valid_after"], _fa["valid_before"]))
check("verdict event carries this decision_ref", dref in verdict["proof_event"]["content"])
check("seller says free first call, not charged", free.get("free") is True and free.get("charged") is False, free.get("reason"))
check("no settlement recorded", not step["delivered"].get("settlement"))
if RPC:
    usdc = verdict["action_binding"]["args"]["token"]
    data = "0xe94a0102" + auth["from"].lower()[2:].rjust(64, "0") + dref
    # authorizationState == 0 is a snapshot: until validBefore passes, a signed unsettled authorization can still be submitted by
    # whoever holds it (EIP-3009 requires block.timestamp < validBefore, so at equality it is dead). Both facts must describe the SAME
    # state: read ONE block, keep its number and timestamp, and run the eth_call at that number (two "latest" reads can straddle a new
    # head, or hit different backends behind a load-balanced RPC -- Linkrra, 12-06). "final" is claimed only at the FINALIZED block,
    # so a reorg cannot undo it; if only the head is past validBefore, the result stays OPEN until finality catches up.
    vb = int(auth["validBefore"])
    # The eth_call is pinned by block HASH (EIP-1898, requireCanonical): behind a load-balanced RPC, backends disagree on the head (and
    # even on "finalized" -- Linkrra saw it step back 1,826 blocks between two calls), so a call by NUMBER can be answered for another
    # block at that height. By hash, a backend without that exact block errors instead; then fetch the block again (up to 3 tries).
    def state_at(tag):
        # Pinned by hash; refetch the block ONLY when the backend says it does not have it (-32001 "block not found", both public
        # endpoints answer an unknown hash that way -- Linkrra 12-07). Any other error (HTTP 429/502 after rpc()'s own retry, a
        # different JSON-RPC error) is named and the run stops: re-running is then the only remedy, and the message says so.
        last = None
        for _ in range(3):
            blk = rpc("eth_getBlockByNumber", [tag, False])
            st, err = rpc("eth_call", [{"to": usdc, "data": data}, {"blockHash": blk["hash"], "requireCanonical": True}], soft=True)
            if st is not None:
                return int(st, 16), int(blk["number"], 16), int(blk["timestamp"], 16)
            last = err
            if not (isinstance(err, dict) and err.get("code") == -32001):
                raise SystemExit(f"RPC error on eth_call at the {tag} block {blk['number']}: {err} -- re-run (nothing was concluded)")
            time.sleep(1.0)
        raise SystemExit(f"RPC never held the {tag} block it reported (3 x -32001 block not found: {last}) -- re-run (nothing was concluded)")
    st_f, n_f, t_f = state_at("finalized")
    st_h, n_h, t_h = state_at("latest")
    st_s, n_s, t_s = state_at("safe") if ACCEPT_SAFE else (None, None, None)
    if st_f != 0 or st_h != 0 or st_s not in (None, 0):
        check("rpc authorizationState(payer, nonce) == 0", False, f"used on chain (finalized block {n_f}: {st_f}, head {n_h}: {st_h})")
    elif t_f >= vb:
        check("rpc authorizationState(payer, nonce) == 0 at a finalized block past validBefore: never used, final", True,
              f"block {n_f} time {t_f} >= validBefore {vb}")
    elif ACCEPT_SAFE and t_s >= vb:
        # Opt-in (--accept-safe): the "safe" block's batch is already on L1, so only an L1 reorg could undo it (Linkrra 12-07).
        check(f"rpc authorizationState(payer, nonce) == 0 at the safe block (batch on L1), {t_s - vb} s past validBefore: never used at safe "
              f"depth, NOT finalized (finalized lags the head by {t_h - t_f} s)", True, f"safe block {n_s} time {t_s}")
    elif ACCEPT_HEAD_S is not None and t_h >= vb + ACCEPT_HEAD_S:
        # Opt-in (--accept-head-margin S): a small authorization may not be worth hours of finality wait (Linkrra 12-07). Labelled as
        # what it is -- final at the head with a margin, NOT at a finalized block -- so a reader knows the reorg risk was accepted.
        check(f"rpc authorizationState(payer, nonce) == 0 at the head, {t_h - vb} s past validBefore (>= --accept-head-margin {ACCEPT_HEAD_S}): "
              f"never used at head depth, NOT finalized (finalized block {n_f} lags the head by {t_h - t_f} s)", True,
              f"head block {n_h} time {t_h}")
    else:
        OPEN.append("free-call authorization unused, not yet final")
        lag = n_h - n_f
        why = (f"head block {n_h} is past validBefore but finalized block {n_f} (time {t_f}) is not yet; finalized lags the head by "
               f"{t_h - t_f} s ({lag} blocks; measured from the two blocks' timestamps, no block time assumed), so a re-run returns final only after that"
               if t_h >= vb else f"still spendable for {vb - t_h} s, then final once finalized passes validBefore (now {t_h - t_f} s behind the head)")
        print(f"  OPEN rpc authorizationState(payer, nonce) == 0 at finalized block {n_f} and head {n_h}, validBefore {vb}: {why}; "
              f"not a final result (opt-in: --accept-safe accepts the safe block, --accept-head-margin <seconds> a head-depth result; each labelled as such)")

OPEN = globals().get("OPEN", [])
print(("ALL PASS" + (f", {len(OPEN)} OPEN (re-run after validBefore)" if OPEN else "")) if ok else "SOME CHECKS FAILED")
sys.exit((3 if OPEN else 0) if ok else 1)   # 3 = everything checked passes but a result is still open
