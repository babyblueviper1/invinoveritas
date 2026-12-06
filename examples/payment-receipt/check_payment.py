#!/usr/bin/env python3
"""check_payment.py -- check ANY EIP-3009 payment on an EVM chain (x402 "exact" payments are EIP-3009) from public data. Standard library
plus bip340.py. Three questions, each answered separately:

  1. SETTLED     the tx succeeded and its logs carry AuthorizationUsed(payer, nonce) and Transfer(payer -> payee, amount) on one token.
  2. REVIEWED    was a signed verdict issued BEFORE the payment? A verdict-bound payment uses the verdict's decision_ref as its EIP-3009
                 nonce, so the authorization cannot have been signed before the verdict existed. The verdict comes from --verdict FILE
                 or (default) from the free lookup GET /verdict-proofs/by-decision-ref/<nonce>; either way it is verified HERE:
                 NIP-01 event id, BIP-340 signature, decision_ref recomputed from its signed preimage, decision_ref == the on-chain
                 nonce, verdict not "reject", settlement block time >= verdict time. With --args FILE (the buyer's bound args) it also
                 checks payer / payee / amount / token / chain and the validity window (valid_after < block time < valid_before) against the chain and against the signed action_binding_args_hash.
  3. SIGNER      whose key signed the verdict: a trusted checker key (the published invinoveritas verdict key by default; add others
                 with --trusted-key) or an untrusted one. A self-signed "verdict" is reported, not accepted.

Outcomes: VERIFIED / UNSCOPED / INVALID (what was presented does not verify) / NOT REVIEWED (no verdict carries this nonce) /
UNVERIFIABLE (a read failed). UNSCOPED (12-06): the verdict is genuine, trusted and came first (nonce = decision_ref), but without --args
nothing shows it was issued for THIS payment's payer / payee / amount -- the verdict commits only to a hash of the bound args, so a
verdict issued for other terms could be spent as the nonce of a different payment. VERIFIED needs --args.
Exit code: 0 settled + reviewed and scoped, 3 settled + reviewed but unscoped, 2 settled + not reviewed, 1 anything invalid or unverifiable.

usage: python3 check_payment.py --tx 0x... --rpc https://mainnet.base.org [--verdict verdict.json] [--args args.json]
                                [--trusted-key <hex>]... [--offline]   (--offline: no lookup; needs --verdict to show a review)
       --record rpc.json saves every RPC answer the check read; --replay rpc.json reruns it with no network (corpus cases)
"""
import argparse, hashlib, json, os, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bip340

PUBLISHED_KEY = "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7"   # api.babyblueviper.com/.well-known/pq-key-binding.json
LOOKUP = "https://api.babyblueviper.com/verdict-proofs/by-decision-ref/"
T_AUTH_USED = "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5"   # AuthorizationUsed(address,bytes32)
T_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"    # Transfer(address,address,uint256)
UA = {"Content-Type": "application/json", "User-Agent": "check-payment/1"}


def sha(b): return "sha256:" + hashlib.sha256(b).hexdigest()


def jcs(obj):
    """RFC 8785 for the value types verdict preimages hold (strings, null, booleans, safe integers, lists, objects); anything else fails."""
    def ok(x):
        if x is None or isinstance(x, (str, bool)): return True
        if isinstance(x, int): return abs(x) <= 2 ** 53
        if isinstance(x, list): return all(ok(i) for i in x)
        if isinstance(x, dict): return all(isinstance(k, str) and ok(v) for k, v in x.items())
        return False
    if not ok(obj): raise ValueError("value outside the JCS subset this checker implements")
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


RECORD, REPLAY = {}, None   # 12-06 (TSUNAGI corpus): --record saves every RPC answer read; --replay answers from that file, no network


def _key(method, params): return method + " " + json.dumps(params, separators=(",", ":"))


def rpc(url, method, params):
    if REPLAY is not None:
        if _key(method, params) not in REPLAY: raise RuntimeError(f"{method}: not in the replay file")
        return REPLAY[_key(method, params)]
    q = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    r = json.loads(urllib.request.urlopen(urllib.request.Request(url, data=q, headers=UA), timeout=30).read())
    if r.get("result") is None: raise RuntimeError(f"{method}: {r.get('error') or 'null result'}")
    RECORD[_key(method, params)] = r["result"]
    return r["result"]


def addr(word): return "0x" + word[-40:].lower()


def settlement(url, tx):
    """-> (settlement dict, None) or (None, why). Exactly one AuthorizationUsed and exactly one Transfer from its payer on that token:
    with more than one of either, which pair is "the payment" would depend on log order, so the tx is refused (12-06, raised by T. Oga)."""
    rc = rpc(url, "eth_getTransactionReceipt", [tx])
    if rc["status"] != "0x1": return None, "the transaction failed"
    au = [l for l in rc["logs"] if l["topics"] and l["topics"][0] == T_AUTH_USED and len(l["topics"]) >= 3]
    if len(au) != 1: return None, f"{len(au)} AuthorizationUsed logs (exactly one required)"
    a = au[0]; token = a["address"].lower(); payer = addr(a["topics"][1]); nonce = a["topics"][2].lower()
    tr = [l for l in rc["logs"] if l["topics"] and l["topics"][0] == T_TRANSFER and l["address"].lower() == token and addr(l["topics"][1]) == payer]
    if len(tr) != 1: return None, f"{len(tr)} Transfer logs from the payer on that token (exactly one required)"
    blk = rpc(url, "eth_getBlockByNumber", [rc["blockNumber"], False])
    return {"token": token, "payer": payer, "payee": addr(tr[0]["topics"][2]), "amount": int(tr[0]["data"], 16), "nonce": nonce,
            "block": int(rc["blockNumber"], 16), "block_time": int(blk["timestamp"], 16), "chain_id": int(rpc(url, "eth_chainId", []), 16)}, None


def review(s, verdict_ev, args, trusted):
    """-> (outcome, detail lines). verdict_ev: a Nostr event dict or None."""
    if verdict_ev is None:
        return "NOT REVIEWED", ["no signed verdict carries this payment's nonce: nothing shows the payment was checked before it was made",
                                "settled is not reviewed. One call adds the review: POST https://api.babyblueviper.com/review with sign=true "
                                "over the exact payment, then sign the EIP-3009 authorization with nonce = the verdict's decision_ref"]
    out = []
    ev = verdict_ev
    eid = hashlib.sha256(json.dumps([0, ev["pubkey"], ev["created_at"], ev["kind"], ev["tags"], ev["content"]], separators=(",", ":"),
                                    ensure_ascii=False).encode()).hexdigest()
    if eid != ev.get("id"): return "INVALID", ["verdict event id is not the NIP-01 hash of the event"]
    try: sig_ok = bip340.verify(bytes.fromhex(ev["pubkey"]), bytes.fromhex(eid), bytes.fromhex(ev["sig"]))
    except ValueError: sig_ok = False
    if not sig_ok: return "INVALID", ["verdict BIP-340 signature does not verify"]
    c = json.loads(ev["content"])
    pre = {f: c.get(f) for f in c.get("decision_ref_preimage_fields") or []}
    if not pre or c.get("decision_ref") != sha(jcs(pre)): return "INVALID", ["decision_ref does not recompute from its signed preimage"]
    if c["decision_ref"].split(":", 1)[1] != s["nonce"].removeprefix("0x"): return "INVALID", ["verdict decision_ref != the payment's on-chain nonce"]
    if c.get("verdict") == "reject": return "INVALID", ["the verdict for this payment was REJECT, and it was paid anyway"]
    if s["block_time"] < int(ev["created_at"]): return "INVALID", ["settlement block is earlier than the verdict"]
    out.append(f"verdict {c.get('verdict')} (event {eid[:16]}...), {s['block_time'] - int(ev['created_at'])} s before settlement; "
               f"nonce = decision_ref, so the authorization was signed after the verdict existed")
    if args is not None:
        if c.get("action_binding_args_hash") != sha(jcs(args)): return "INVALID", ["--args does not hash to the verdict's signed action_binding_args_hash"]
        got = (args.get("from", "").lower(), args.get("to", "").lower(), str(args.get("amount_atomic")))
        want = (s["payer"], s["payee"], str(s["amount"]))
        if got != want: return "INVALID", [f"bound args {got} != chain {want}"]
        if args.get("token") and args["token"].lower() != s["token"]: return "INVALID", ["bound token != the token that moved"]
        if args.get("chain") and args["chain"].split(":")[-1] != str(s["chain_id"]): return "INVALID", ["bound chain != this chain"]
        if args.get("valid_after") is not None or args.get("valid_before") is not None:   # EIP-3009: validAfter < block.timestamp < validBefore
            va, vb = int(args.get("valid_after") or 0), int(args.get("valid_before") or 2 ** 256)
            if not va < s["block_time"] < vb:
                return "INVALID", [f"settlement block time {s['block_time']} is outside the bound validity window ({va}, {vb})"]
            window = " / validity window"
        else:
            window = ""; out.append("validity window not bound in --args (valid_after / valid_before absent): not checked")
        out.append(f"bound payer / payee / amount{window} (and token / chain where bound) match the chain and the signed args hash")
    who = ("the published invinoveritas verdict key" if ev["pubkey"] == PUBLISHED_KEY else
           "a key you passed with --trusted-key" if ev["pubkey"] in trusted else None)
    if who is None: return "INVALID", out + [f"signed by {ev['pubkey'][:16]}..., which is not a trusted checker key (self-signed verdicts are not accepted)"]
    out.append(f"signer: {who} ({ev['pubkey'][:16]}...)")
    if args is None:
        return "UNSCOPED", out + ["ordered but unscoped: the verdict existed before the authorization, but nothing here shows it was for this "
                                  "payment's payer / payee / amount (it commits only to their hash). Pass --args with the bound args to scope it"]
    return "VERIFIED", out


def main(argv=None):
    global REPLAY
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0]); ap.add_argument("--tx", required=True); ap.add_argument("--rpc", default="")
    ap.add_argument("--record", help="save every RPC answer read to this JSON file"); ap.add_argument("--replay", help="answer RPC reads from this JSON file (no network)")
    ap.add_argument("--verdict"); ap.add_argument("--args"); ap.add_argument("--trusted-key", action="append", default=[]); ap.add_argument("--offline", action="store_true")
    a = ap.parse_args(argv)
    if a.replay: REPLAY = json.load(open(a.replay))
    elif not a.rpc: ap.error("--rpc or --replay is required")
    try:
        s, why = settlement(a.rpc, a.tx)
        if a.record: json.dump(RECORD, open(a.record, "w"), indent=1, sort_keys=True)
    except Exception as e:  # noqa: BLE001
        print(f"SETTLED      UNVERIFIABLE  (chain read failed: {e})"); return 1
    if not s:
        print(f"SETTLED      INVALID  ({why})"); return 1
    print(f"SETTLED      VERIFIED  {s['amount']} atomic of {s['token']} from {s['payer']} to {s['payee']}, block {s['block']} (chain {s['chain_id']}), nonce {s['nonce']}")
    ev = None
    if a.verdict:
        d = json.load(open(a.verdict)); ev = d.get("proof_event") or d.get("event") or d
    elif not a.offline:
        try:
            d = json.loads(urllib.request.urlopen(urllib.request.Request(LOOKUP + s["nonce"].removeprefix("0x"), headers=UA), timeout=30).read())
            ev = (d.get("verdicts") or [{}])[0].get("event")
        except urllib.error.HTTPError as e:
            if e.code != 404: print(f"REVIEWED     UNVERIFIABLE  (verdict lookup failed: HTTP {e.code})"); return 1
        except Exception as e:  # noqa: BLE001
            print(f"REVIEWED     UNVERIFIABLE  (verdict lookup failed: {e}; pass --verdict to check offline)"); return 1
    args = json.load(open(a.args)) if a.args else None
    outcome, lines = review(s, ev, args, set(a.trusted_key))
    print(f"REVIEWED     {outcome}")
    for ln in lines: print("             " + ln)
    return {"VERIFIED": 0, "UNSCOPED": 3, "NOT REVIEWED": 2}.get(outcome, 1)


if __name__ == "__main__":
    sys.exit(main())
