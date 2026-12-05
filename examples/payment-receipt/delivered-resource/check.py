#!/usr/bin/env python3
"""Check the delivered-resource receipt from the files in this directory, standard library only.

Offline checks (1-5; the verdict-event, signed-hash, decision_ref and signed-receipt checks added 2026-12-04 after an outside read,
babyblueviper1/invinoveritas#10):
  1. terms_hash      = sha256 over the accepted x402 requirement (terms.json "accepted", sorted keys, no whitespace)
  2. output_hash     = sha256 over delivered_body.json, byte for byte
  3. the verdict's bound args carry that terms_hash, the seller's payTo and amount, and the resource URL
  4. the receipt's terms_hash / output_hash / payee / amount / settlement_id match the above and the trace, and the
     authorization nonce equals the verdict's decision_ref
  5. receipt event id = sha256 of its NIP-01 serialization (the BIP-340 signature itself: POST /verify-proof, or any Nostr library)
  6. both events are signed under OUR published key, and every key their signed content names is that key (2026-12-05)
  7. the EIP-3009 signature in trace.json recovers the payer the verdict bound (EIP-712 digest under USDC's domain, 2026-12-05)

With --rpc <Base JSON-RPC URL>: reads the settlement tx and checks AuthorizationUsed(payer, nonce == decision_ref) and
Transfer(payer -> payTo, amount) in its logs.

usage: python3 check.py [--rpc https://mainnet.base.org]
"""
import hashlib, json, sys, urllib.request
from pathlib import Path

H = Path(__file__).resolve().parent
sys.path.insert(0, str(H))
import bip340  # standard library only, copied from examples/decision-receipt
ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def sha(b):
    return "sha256:" + hashlib.sha256(b).hexdigest()


def jcs(obj):
    """RFC 8785 for the values these files hold (strings, null, safe integers, lists, objects): there JCS equals sorted keys,
    no whitespace, UTF-8. Anything outside that subset fails loudly instead of being hashed under the wrong rule."""
    def ok(x):
        if x is None or isinstance(x, str) or isinstance(x, bool): return True
        if isinstance(x, int): return abs(x) <= 2**53
        if isinstance(x, list): return all(ok(i) for i in x)
        if isinstance(x, dict): return all(isinstance(k, str) and ok(v) for k, v in x.items())
        return False
    if not ok(obj):
        raise ValueError("value outside the JCS subset this checker implements")
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def nip01(e):
    return hashlib.sha256(json.dumps([0, e["pubkey"], e["created_at"], e["kind"], e["tags"], e["content"]], separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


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
# 2026-12-04 (outside read by Toshikatsu Oga, babyblueviper1/invinoveritas#10): the verdict event itself, the signed args/tool/agent
# hashes, decision_ref recomputed, and the receipt read from its SIGNED content, not the unsigned copy beside it.
ve = verdict["proof_event"]
check("3 verdict event id = sha256(NIP-01 serialization)", nip01(ve) == ve["id"], ve["id"])
check("3 verdict event BIP-340 signature", bip340.verify(bytes.fromhex(ve["pubkey"]), bytes.fromhex(ve["id"]), bytes.fromhex(ve["sig"])))
check("3 signed action_binding_args_hash = sha256(JCS(args))", content["action_binding_args_hash"] == sha(jcs(args)))
check("3 signed action_binding_tool_hash = sha256(tool)", content["action_binding_tool_hash"] == sha(verdict["action_binding"]["tool"].encode()))
check("3 signed action_binding_agent_id = agent_id", content["action_binding_agent_id"] == verdict["action_binding"]["agent_id"])
pre = {f: content.get(f) for f in content["decision_ref_preimage_fields"]}
check("3 decision_ref recomputes from its preimage fields (absent = null)", content["decision_ref"] == sha(jcs(pre)), content["decision_ref"])
check("3 offer network/asset = bound chain/token", acc["network"] == args["chain"] and acc["asset"].lower() == args["token"].lower())
e = rec["response"]["event"]
check("5 receipt event BIP-340 signature", bip340.verify(bytes.fromhex(e["pubkey"]), bytes.fromhex(e["id"]), bytes.fromhex(e["sig"])))
signed = json.loads(e["content"])
check("4 unsigned response.receipt equals the signed content, key for key", all(signed.get(k) == v for k, v in receipt.items()) and set(receipt) <= set(signed))
receipt = signed     # every receipt check below reads the SIGNED content
check("4 receipt carries no denial code", signed.get("denial_code") is None and signed.get("denial_codes") == [] and signed.get("denial_reason") is None)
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
# 2026-12-05 (two further cases from the same outside reader, TSUNAGI x402-delivered-resource, babyblueviper1/invinoveritas#11):
# (6) both events re-signed under ANOTHER key that the content also names pass every check above, because each event was verified under
# the key it carries. Pin our published key (keys/governance-pubkey.json; copied here because a sparse checkout of this directory has
# no keys/ folder) and require every key the signed content names to be that key. (7) the EIP-3009 signature in trace.json was not read
# offline: recover its signer under USDC's EIP-712 domain for the bound chain and token, and require the bound payer.
PUBLISHED_KEY = "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7"   # keys/governance-pubkey.json, active since 2026-05-20
kf = H.parents[2] / "keys" / "governance-pubkey.json" if len(H.parents) > 2 else None   # a copy of this directory may sit anywhere
if kf is not None and kf.exists():
    check("6 pinned key = keys/governance-pubkey.json (full checkout)", json.loads(kf.read_text())["verifier_pubkey"] == PUBLISHED_KEY)
check("6 verdict and receipt events are signed under the published key", ve["pubkey"] == PUBLISHED_KEY and e["pubkey"] == PUBLISHED_KEY,
      f"verdict {ve['pubkey'][:16]}.., receipt {e['pubkey'][:16]}..")
named = [content.get("key_id"), content.get("verifier_pubkey"), signed.get("key_id"), signed.get("verifier_pubkey"),
         (signed.get("issuer_key_id") or "").removeprefix("bip340:")]
check("6 every key the signed content names is the published key", all(k == PUBLISHED_KEY for k in named))
import eip3009  # standard library only: Keccak-256 + secp256k1 recovery on bip340.py's curve arithmetic
try:
    signer = eip3009.ecrecover(eip3009.transfer_with_authorization_digest(auth, int(args["chain"].split(":")[1]), args["token"]),
                               bytes.fromhex(step["authorization_signed"]["signature"].lower().removeprefix("0x")))
except (ValueError, KeyError) as err:
    signer = f"unrecoverable: {err}"
check("7 EIP-3009 signature in trace.json recovers the bound payer (USDC EIP-712 domain, bound chain + token)",
      signer == args["from"].lower(), signer)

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
    call = lambda m, prm: json.loads(urllib.request.urlopen(urllib.request.Request(url, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": prm}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "receipt-check/1"}), timeout=30).read())["result"]
    check("rpc chain id is Base (8453) as bound", int(call("eth_chainId", []), 16) == int(args["chain"].split(":")[1]))
    t_ = call("eth_getTransactionByHash", [tx])
    check("rpc tx was sent to the bound token contract", t_["to"].lower() == usdc)
    inp = t_["input"]
    words = [inp[10 + 64 * i: 10 + 64 * (i + 1)] for i in range(6)]
    check("rpc tx is transferWithAuthorization with the signed authorization's six arguments",
          inp[:10] == "0xe3ee160e" and words[0][-40:] == auth["from"].lower()[2:] and words[1][-40:] == auth["to"].lower()[2:]
          and int(words[2], 16) == int(auth["value"]) and int(words[3], 16) == int(auth["validAfter"]) and int(words[4], 16) == int(auth["validBefore"])
          and words[5] == auth["nonce"].lower().removeprefix("0x"))
    blk = call("eth_getBlockByNumber", [r["blockNumber"], False])
    check("rpc block is 63,628,318 (as the README states) and after the verdict's created_at",
          int(r["blockNumber"], 16) == 63628318 and int(blk["timestamp"], 16) >= ve["created_at"], f"block time {int(blk['timestamp'], 16)} vs verdict {ve['created_at']}")
    check("rpc AuthorizationUsed(payer, decision_ref)", any(l["topics"][1][-40:] == args["from"].lower()[2:] and l["topics"][2][2:] == dref for l in au))
    check("rpc Transfer(payer -> payTo, amount)", any(l["topics"][1][-40:] == args["from"].lower()[2:] and l["topics"][2][-40:] == args["to"].lower()[2:]
                                                      and int(l["data"], 16) == int(args["amount_atomic"]) for l in trf))
print("ALL PASS" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
