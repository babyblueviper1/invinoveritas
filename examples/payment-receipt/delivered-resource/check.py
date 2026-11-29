#!/usr/bin/env python3
"""Check the delivered-resource receipt from the files in this directory, standard library only.

Offline checks:
  1. terms_hash      = sha256 over the accepted x402 requirement (terms.json "accepted", sorted keys, no whitespace)
  2. output_hash     = sha256 over delivered_body.json, byte for byte
  3. the verdict's bound args carry that terms_hash, the seller's payTo and amount, and the resource URL
  4. the receipt's terms_hash / output_hash / payee / amount / settlement_id match the above and the trace, and the
     authorization nonce equals the verdict's decision_ref
  5. receipt event id = sha256 of its NIP-01 serialization (the BIP-340 signature itself: POST /verify-proof, or any Nostr library)

With --rpc <Base JSON-RPC URL>: reads the settlement tx and checks AuthorizationUsed(payer, nonce == decision_ref) and
Transfer(payer -> payTo, amount) in its logs.

usage: python3 check.py [--rpc https://mainnet.base.org]
"""
import hashlib, json, sys, urllib.request
from pathlib import Path

H = Path(__file__).resolve().parent
ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def sha(b):
    return "sha256:" + hashlib.sha256(b).hexdigest()


terms = json.loads((H / "terms.json").read_text())
body = (H / "delivered_body.json").read_bytes()
verdict = json.loads((H / "verdict.json").read_text())
rec = json.loads((H / "receipt.json").read_text())
trace = json.loads((H / "trace.json").read_text())
acc = terms["accepted"]
terms_hash = sha(json.dumps(acc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())
output_hash = sha(body)
args = verdict["action_binding"]["args"]
content = json.loads(verdict["proof_event"]["content"])
receipt = rec["response"]["receipt"]
step = {t["step"]: t for t in trace}
auth = step["authorization_signed"]["authorization"]
tx = step["delivered"]["settlement"]["transaction"]

check("1 terms_hash recomputes from terms.json", terms_hash == terms["terms_hash"], terms_hash)
check("2 output_hash recomputes from delivered_body.json", output_hash == step["delivered"]["output_hash"], output_hash)
check("3 verdict binds terms_hash", args["terms_hash"] == terms_hash)
check("3 verdict binds the seller's payTo and amount", args["to"].lower() == acc["payTo"].lower() and args["amount_atomic"] == str(acc["amount"]))
check("3 verdict binds the resource url", args["resource_url"] == terms["resource"]["url"])
check("3 verdict was not reject", content["verdict"] != "reject", content["verdict"])
dref = content["decision_ref"].split(":", 1)[1]
check("4 authorization nonce == decision_ref", auth["nonce"].lower().removeprefix("0x") == dref)
check("4 authorization fields == bound args", (auth["from"].lower(), auth["to"].lower(), str(auth["value"]), str(auth["validAfter"]), str(auth["validBefore"]))
      == (args["from"].lower(), args["to"].lower(), args["amount_atomic"], args["valid_after"], args["valid_before"]))
check("4 receipt terms_hash", receipt.get("terms_hash") == terms_hash)
check("4 receipt output_hash", receipt.get("output_hash") == output_hash)
check("4 receipt job_state", receipt.get("job_state") == "paid_output_recorded", receipt.get("job_state"))
check("4 receipt settlement", receipt.get("settlement_status") == "valid" and receipt.get("settlement_id", "").lower() == tx.lower())
check("4 receipt amount/payee observed on chain by the issuer", receipt.get("amount_matches") is True and receipt.get("payee_matches") is True)
check("4 receipt idempotency_key == decision_ref", receipt.get("idempotency_key", "").lower().removeprefix("0x") == dref)
e = rec["response"]["event"]
ser = json.dumps([0, e["pubkey"], e["created_at"], e["kind"], e["tags"], e["content"]], separators=(",", ":"), ensure_ascii=False).encode()
check("5 receipt event id = sha256(NIP-01 serialization)", hashlib.sha256(ser).hexdigest() == e["id"], e["id"])
check("5 receipt content carries this receipt", json.loads(e["content"]).get("settlement_id") == receipt.get("settlement_id"))

if "--rpc" in sys.argv:
    url = sys.argv[sys.argv.index("--rpc") + 1]
    q = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getTransactionReceipt", "params": [tx]}).encode()
    r = json.loads(urllib.request.urlopen(urllib.request.Request(url, data=q, headers={"Content-Type": "application/json", "User-Agent": "receipt-check/1"}), timeout=30).read())["result"]
    AU = "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5"  # AuthorizationUsed(address,bytes32)
    TR = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"  # Transfer(address,address,uint256)
    usdc = args["token"].lower()
    au = [l for l in r["logs"] if l["address"].lower() == usdc and l["topics"][0] == AU]
    trf = [l for l in r["logs"] if l["address"].lower() == usdc and l["topics"][0] == TR]
    check("rpc tx succeeded", r["status"] == "0x1")
    check("rpc AuthorizationUsed(payer, decision_ref)", any(l["topics"][1][-40:] == args["from"].lower()[2:] and l["topics"][2][2:] == dref for l in au))
    check("rpc Transfer(payer -> payTo, amount)", any(l["topics"][1][-40:] == args["from"].lower()[2:] and l["topics"][2][-40:] == args["to"].lower()[2:]
                                                      and int(l["data"], 16) == int(args["amount_atomic"]) for l in trf))
print("ALL PASS" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
