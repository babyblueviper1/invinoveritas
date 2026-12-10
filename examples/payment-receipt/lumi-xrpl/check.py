#!/usr/bin/env python3
"""Check a Lumi Trades counterparty delivery receipt (ars-evidence/0.1, XRPL), standard library only.

Offline:
  1. receipt_hash = sha256 over the receipt without receipt_hash and signer (sorted keys, no whitespace, UTF-8)
  2. signer.message = lumi-receipt:<payment.network>:<payment.tx_hash>:<receipt_hash>
  3. signer.signature is a valid Ed25519 signature over the UTF-8 message under signer.public_key (ripple-keypairs ED key)
With --rpc <XRPL JSON-RPC URL>, reads the payment from the ledger:
  4. validated Payment, tesSUCCESS, at payment.ledger_index
  5. Account = payment.payer, Destination = seller.pay_to, delivered_amount = payment.amount_atomic drops
  6. SigningPubKey = signer.public_key, so the ledger itself shows the receipt key signed the payment
  7. ledger close time, compared with delivery.observed_at (printed, not judged)

usage: python3 check.py [receipt.json] [--rpc https://xrplcluster.com]
"""
import hashlib, json, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path

H = Path(__file__).resolve().parent
sys.path.insert(0, str(H))
import ed25519

args = [a for a in sys.argv[1:]]
rpc = None
if "--rpc" in args:
    i = args.index("--rpc"); rpc = args[i + 1]; del args[i:i + 2]
r = json.loads(Path(args[0] if args else H / "receipt.json").read_text())
ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))


body = {k: v for k, v in r.items() if k not in ("receipt_hash", "signer")}
h = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
check("1 receipt_hash recomputed", h == r["receipt_hash"], h)
s, pay = r["signer"], r["payment"]
msg = f"lumi-receipt:{pay['network']}:{pay['tx_hash']}:{r['receipt_hash']}"
check("2 signed message names this network, tx and receipt_hash", s["message"] == msg)
pk = s["public_key"]
check("3 Ed25519 signature over the message", pk.upper().startswith("ED") and
      ed25519.verify(bytes.fromhex(pk[2:]), msg.encode(), bytes.fromhex(s["signature"])))

if rpc:
    req = urllib.request.Request(rpc, data=json.dumps({"method": "tx", "params": [{"transaction": pay["tx_hash"], "binary": False}]}).encode(),
                                 headers={"Content-Type": "application/json"})
    tx = json.load(urllib.request.urlopen(req, timeout=30))["result"]
    meta = tx.get("meta", {})
    check("4 validated Payment, tesSUCCESS, at the receipt's ledger_index",
          tx.get("validated") is True and tx.get("TransactionType") == "Payment" and meta.get("TransactionResult") == pay["ledger_result"] == "tesSUCCESS"
          and tx.get("ledger_index") == pay["ledger_index"], f"ledger {tx.get('ledger_index')}")
    check("5 payer -> pay_to, delivered amount", tx.get("Account") == pay["payer"] and tx.get("Destination") == r["seller"]["pay_to"]
          and str(meta.get("delivered_amount")) == str(pay["amount_atomic"]), f"{meta.get('delivered_amount')} drops")
    check("6 the ledger shows the receipt key signed the payment", tx.get("SigningPubKey", "").upper() == pk.upper() and s["address"] == pay["payer"])
    close = datetime.fromtimestamp(tx["date"] + 946684800, timezone.utc)
    print(f"INFO 7 ledger close {close.isoformat().replace('+00:00', 'Z')}; delivery.observed_at {r['delivery']['observed_at']}")

print("ALL PASS" if ok else "FAILED")
sys.exit(0 if ok else 1)
