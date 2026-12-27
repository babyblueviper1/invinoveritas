#!/usr/bin/env python3
"""settled_runs.py -- the settled purchases in ../seller-runs, measured against the Mode 1 text in x402 issue 4932. Standard library only.

  python3 settled_runs.py                                          # offline: settlement time = the buyer's own clock
  python3 settled_runs.py --rpc https://base-rpc.publicnode.com    # settlement time = the block's timestamp

These runs were made before the text existed and use an older layout. "own rule" rows show what the old layout does prove.
Run ../seller-runs/check_run.py for their signatures and settlement logs.
"""
import json, sys, urllib.request
from pathlib import Path
from check import REQUIRED, digest

RUNS = Path(__file__).resolve().parent.parent / "seller-runs" / "runs"
RPC = sys.argv[sys.argv.index("--rpc") + 1] if "--rpc" in sys.argv else None
hexof = lambda s: str(s).lower().removeprefix("sha256:").removeprefix("0x")


def rpc(m, p):
    q = json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode()
    return json.loads(urllib.request.urlopen(urllib.request.Request(RPC, q, {"Content-Type": "application/json", "User-Agent": "receipt-check/1"}), timeout=30).read())["result"]


rows, n, missing, verdicts, uncovered = {}, 0, {}, {}, set()
for d in sorted(p for p in RUNS.iterdir() if p.is_dir()):
    j = lambda f: json.loads((d / f).read_text())
    step = {x["step"]: x for x in j("trace.json")}
    if "authorization_signed" not in step: continue      # refused, nothing was signed or settled
    n += 1
    acc, args, au = j("terms.json")["accepted"], step["proposal"]["action"]["args"], step["authorization_signed"]["authorization"]
    vc = json.loads(j("verdict.json")["proof"]["event"]["content"]); url = j("response.json")["request"]["url"]
    f = vc["decision_ref_preimage_fields"]; own = digest({k: vc.get(k) for k in f}); uncovered |= set(vc) - set(f)
    at = step["delivered"]["ts"]
    if RPC: at = int(rpc("eth_getBlockByNumber", [rpc("eth_getTransactionReceipt", [step["delivered"]["settlement"]["transaction"]])["blockNumber"], False])["timestamp"], 16)
    for k in REQUIRED: missing[k] = missing.get(k, 0) + (vc.get(k) in (None, ""))
    verdicts[vc["verdict"]] = verdicts.get(vc["verdict"], 0) + 1
    r = {"text: every required field at the top level": not any(vc.get(k) in (None, "") for k in REQUIRED),
         "text: nonce = sha256(JCS(every field except signature))": hexof(au["nonce"]) == hexof(digest(vc)),
         "own rule: nonce = digest of the listed fields, rebuilt": hexof(au["nonce"]) == hexof(own),
         "own rule: that digest covers the hash of terms, payer, payee, amount, URL and expiry": "action_binding_args_hash" in f and hexof(vc["action_binding_args_hash"]) == hexof(digest(args)),
         "text: terms hash recomputes": hexof(args["terms_hash"]) == hexof(digest(acc)),
         "text: payer = authorization.from": args["from"].lower() == au["from"].lower(),
         "text: no nonce or authorizationHash field": not {"nonce", "authorizationHash"} & set(vc),
         "text: verdict is exactly approve": vc["verdict"] == "approve",
         "text: checkedAt <= settledAt <= expiry": int(vc["verified_at"]) <= at <= int(args["valid_before"]),
         "text: validBefore <= expiry": int(au["validBefore"]) <= int(args["valid_before"]),
         "text: resource = requested URL, exactly": args["resource_url"] == url}
    for k, v in r.items(): rows.setdefault(k, []).append((v, d.name))
print(n, "settled purchases;", "settlement time from the chain" if RPC else "settlement time from the buyer's clock")
for k, v in rows.items():
    bad = [x for ok, x in v if not ok]; print(f"{n - len(bad):>3}/{n}  {k}" + (f"   not: {', '.join(bad)}" if 0 < len(bad) < n else ""))
print("verdicts:", verdicts); print("required fields absent at the top level:", {k: v for k, v in missing.items() if v})
print("signed fields the digest does not cover:", sorted(uncovered))
