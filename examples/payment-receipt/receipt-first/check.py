#!/usr/bin/env python3
"""check.py -- does an EIP-3009 payment commit to a check that was signed before it? Standard library only.

  python3 check.py                 # runs every case in vectors.json
  python3 check.py my_case.json    # one case: {"receipt", "accepted", "authorization", "settledAt"}

Receipt-first: the verifier signs the receipt, and the payer uses the receipt's digest as the authorization nonce.
  receiptDigest = sha256(JCS(receipt without "signature")), as 0x-prefixed bytes32
The digest is always rebuilt from the receipt's own fields. A digest the receipt states about itself is never used.
This checks the binding only. Verify the receipt's signature against a key you trust separately.
JCS here covers strings, integers, booleans, null, arrays and objects with ASCII keys; floats are refused.
"""
import hashlib, json, sys
from pathlib import Path

REQUIRED = ("termsHash", "verdict", "payer", "checkedAt", "expiry")


def jcs(o):
    def walk(x):
        if isinstance(x, float): raise ValueError("float in receipt")
        if isinstance(x, dict):
            for k, v in x.items():
                if not k.isascii(): raise ValueError("non-ASCII key")
                walk(v)
        if isinstance(x, list): [walk(v) for v in x]
    walk(o)
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


digest = lambda o: "0x" + hashlib.sha256(jcs(o)).hexdigest()
low = lambda s: str(s).lower()


def check(c):
    r, acc, au = c["receipt"], c["accepted"], c["authorization"]
    if any(r.get(k) in (None, "") for k in REQUIRED): return "MISSING_FIELD"
    if "nonce" in r or "authorizationHash" in r: return "NONCE_IN_RECEIPT"
    if low(au["nonce"]) != digest({k: v for k, v in r.items() if k != "signature"}): return "NONCE_NOT_RECEIPT_DIGEST"
    if low(r["termsHash"]) != digest(acc): return "TERMS_MISMATCH"
    if low(r["payer"]) != low(au["from"]): return "PAYER_MISMATCH"
    if low(au["to"]) != low(acc["payTo"]) or str(au["value"]) != str(acc["amount"]): return "PAYMENT_NOT_TERMS"
    if r["verdict"] != "approve": return "NOT_APPROVED"
    if not int(r["checkedAt"]) <= int(c["settledAt"]) <= int(r["expiry"]): return "OUTSIDE_RECEIPT_WINDOW"
    return "BOUND"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        out = check(json.loads(Path(sys.argv[1]).read_text())); print(out); sys.exit(out != "BOUND")
    bad = 0
    for c in json.loads((Path(__file__).parent / "vectors.json").read_text())["cases"]:
        got = check(c); bad += got != c["expect"]
        print("PASS" if got == c["expect"] else "FAIL", c["name"], got)
    print("ALL PASS" if not bad else f"{bad} FAILED"); sys.exit(bool(bad))
