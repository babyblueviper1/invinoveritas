#!/usr/bin/env python3
"""Does the amount a receipt states match the payment it cites? Standard library only.

  python3 check_vectors.py                                  offline, on the Transfer logs stored in vectors.json
  python3 check_vectors.py --rpc https://mainnet.base.org   re-reads the same transaction from the chain first

receipt_vs_mandate compares the two documents. receipt_vs_settlement compares the receipt with the cited transaction."""
import json, os, sys, urllib.request
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
addr = lambda topic: "0x" + topic[-40:].lower()


def observed(logs, asset, payer, payee):
    """Sum of the asset's Transfer logs from payer to payee, or None if there is no such transfer."""
    a = [int(l["data"], 16) for l in logs if l["address"].lower() == asset.lower() and l["topics"][0] == TRANSFER and addr(l["topics"][1]) == payer.lower() and addr(l["topics"][2]) == payee.lower()]
    return sum(a) if a else None


def grade(case, seen):
    m, r = case["mandate_amount"], case["receipt_amount"]
    cmp_ = lambda a, b: "not_established" if a is None or b is None else "match" if int(a) == int(b) else "mismatch"
    return {"receipt_vs_mandate": cmp_(r, m), "receipt_vs_settlement": cmp_(r, seen)}


def main():
    v = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "vectors.json"))); s = v["settlement"]; logs = s["logs"]
    if "--rpc" in sys.argv:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getTransactionReceipt", "params": [s["tx_hash"]]}).encode()
        live = json.load(urllib.request.urlopen(urllib.request.Request(sys.argv[sys.argv.index("--rpc") + 1], body, {"Content-Type": "application/json", "User-Agent": "settlement-amount-vectors"}), timeout=20))["result"]
        if live["status"] != "0x1": print("FAIL the transaction did not succeed"); return 1
        logs = live["logs"]; print("logs read from the chain, block", int(live["blockNumber"], 16))
    seen = observed(logs, s["asset"], s["payer"], s["payee"]); bad = 0
    print("observed amount:", seen)
    for c in v["cases"]:
        got = grade(c, None if c.get("settlement_available") is False else seen); ok = got == c["expected"]; bad += not ok; print("ok  " if ok else "FAIL", c["id"], got)
    return 1 if bad else 0


if __name__ == "__main__": sys.exit(main())
