#!/usr/bin/env python3
"""check_run.py -- re-check one verdict-bound x402 purchase from its published files. Standard library only; makes no call to us.

  python3 check_run.py runs/<seller>                      # offline
  python3 check_run.py runs/<seller> --rpc https://base-rpc.publicnode.com   # also reads the settlement on Base

Offline:
  1 terms_hash = sha256(canonical JSON of the seller's accepted 402 requirement), and the verdict bound it
  2 request_hash = sha256(canonical {method, url, body_sha256}); body_sha256 recomputes from request.bin when present
  3 output_hash = sha256(canonical {status, content_type, content_encoding, body_sha256}); body_sha256 recomputes from delivered.bin
  4 the verdict binds the seller's payTo, amount and resource url; it is not a reject
  5 verdict event: NIP-01 id, BIP-340 signature under our published key, signed args hash = sha256(canonical args), and
    decision_ref = sha256(canonical {every field the signed content lists as its preimage}), so it is a digest and not a chosen value
  6 the EIP-3009 authorization equals the signed args, its nonce is the decision_ref, and its signature recovers the bound payer
  7 receipt event: NIP-01 id, BIP-340 signature under our published key; its request names this tx, terms_hash and output_hash
With --rpc: the tx succeeded, Transfer(payer -> payTo, amount) and AuthorizationUsed(payer, decision_ref) are in its logs.
Canonical JSON = sorted keys, no whitespace, UTF-8.
"""
import gzip, hashlib, json, sys, urllib.request, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bip340, eip3009  # noqa: E402

PUBLISHED_KEY = "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7"   # keys/governance-pubkey.json
AU = "0x98de503528ee59b575ef0c0a2576a82497bfc029a5685b209e9ec333479b10a5"  # AuthorizationUsed(address,bytes32)
TR = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"  # Transfer(address,address,uint256)
canon = lambda o: json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
sha = lambda b: "sha256:" + hashlib.sha256(b).hexdigest()
ok = True


def check(name, cond, detail=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))


def nip01(e):
    return hashlib.sha256(json.dumps([0, e["pubkey"], e["created_at"], e["kind"], e["tags"], e["content"]],
                                     separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def sig_ok(e):
    return e["pubkey"] == PUBLISHED_KEY and nip01(e) == e["id"] and bip340.verify(bytes.fromhex(e["pubkey"]), bytes.fromhex(e["id"]), bytes.fromhex(e["sig"]))


MUST_COVER = {"verdict", "artifact_hash", "policy_version", "verified_at", "action_binding_args_hash"}


def ref_ok(vc):
    """decision_ref rebuilt from the signed content: absent fields count as null, and the fields that matter must be covered."""
    f = vc["decision_ref_preimage_fields"]
    return MUST_COVER <= set(f) and sha(canon({k: vc.get(k) for k in f})) == vc["decision_ref"]


d = Path(sys.argv[1]).resolve()
j = lambda f: json.loads((d / f).read_text())
step = {x["step"]: x for x in j("trace.json")}
terms, review = j("terms.json"), j("verdict.json")
args = step["proposal"]["action"]["args"]
acc = terms["accepted"]
if "authorization_signed" not in step:
    # A refused purchase (e.g. runs/synap402-rejected): the verdict must be a valid signed reject bound to these terms, and the
    # trace must show the gate stopped before any payment authorization was signed.
    print(f"== {d.name}: refused purchase of {args['resource_url']}")
    ve = review["proof"]["event"]; vc = json.loads(ve["content"])
    check("1 terms_hash recomputes and the verdict bound it", sha(canon(acc)) == terms["terms_hash"] == args["terms_hash"])
    check("5 verdict event: NIP-01 id + BIP-340 signature under the published key", sig_ok(ve), ve["pubkey"][:16] + "..")
    check("5 signed action_binding_args_hash = sha256(canonical args)", vc["action_binding_args_hash"] == sha(canon(args)))
    check("5 decision_ref recomputes from the signed content", ref_ok(vc), vc["decision_ref"])
    check("4 verdict is reject", review["verdict"] == "reject", review["verdict"])
    check("6 gate stopped: no authorization was signed, nothing delivered", "gate_blocked" in step and not ({"authorization_signed", "delivered"} & set(step)))
    print("ALL PASS" if ok else "SOME CHECKS FAILED"); sys.exit(0 if ok else 1)
resp, rec = j("response.json"), j("receipt.json")
print(f"== {d.name}: {resp['request']['method']} {resp['request']['url']}")

th = sha(canon(acc))
check("1 terms_hash recomputes and the verdict bound it", th == terms["terms_hash"] == args["terms_hash"], th)
rq = resp["request"]
if (d / "request.bin").exists():
    check("2 request body sha256 recomputes from request.bin", hashlib.sha256((d / "request.bin").read_bytes()).hexdigest() == rq["body_sha256"])
rh = sha(canon({"method": rq["method"], "url": rq["url"], "body_sha256": rq["body_sha256"]}))
check("2 request_hash recomputes and the verdict bound it", rh == args["request_hash"], rh)
body = (d / "delivered.bin").read_bytes()
check("3 delivered.bin sha256 == response body_sha256 (after Content-Encoding)", hashlib.sha256(body).hexdigest() == resp["body_sha256"])
oh = sha(canon({k: resp[k] for k in ("status", "content_type", "content_encoding", "body_sha256")}))
check("3 output_hash recomputes", oh == step["delivered"]["output_hash"], oh)
check("4 verdict binds payTo, amount, resource url", args["to"].lower() == acc["payTo"].lower() and args["amount_atomic"] == str(acc["amount"])
      and args["resource_url"] in (rq["url"], rq["url"].split("?")[0]))
check("4 verdict is not reject", review["verdict"] != "reject", review["verdict"])

ve = review["proof"]["event"]; vc = json.loads(ve["content"])
dref = vc["decision_ref"].split(":", 1)[1]
check("5 verdict event: NIP-01 id + BIP-340 signature under the published key", sig_ok(ve), ve["pubkey"][:16] + "..")
check("5 signed action_binding_args_hash = sha256(canonical args)", vc["action_binding_args_hash"] == sha(canon(args)))
check("5 decision_ref recomputes from the signed content", ref_ok(vc), vc["decision_ref"])
check("5 every key the signed content names is the published key", all(k in (None, PUBLISHED_KEY) for k in (vc.get("key_id"), vc.get("verifier_pubkey"))))

au = step["authorization_signed"]["authorization"]
check("6 authorization fields == signed args", (au["from"].lower(), au["to"].lower(), str(au["value"]), str(au["validAfter"]), str(au["validBefore"]))
      == (args["from"].lower(), args["to"].lower(), args["amount_atomic"], args["valid_after"], args["valid_before"]))
check("6 authorization nonce == decision_ref", au["nonce"].lower().removeprefix("0x") == dref)
try:
    signer = eip3009.ecrecover(eip3009.transfer_with_authorization_digest(au, int(args["chain"].split(":")[1]), args["token"]),
                               bytes.fromhex(step["authorization_signed"]["signature"].lower().removeprefix("0x")))
except (ValueError, KeyError) as err:
    signer = f"unrecoverable: {err}"
check("6 EIP-3009 signature recovers the bound payer", signer == args["from"].lower(), signer)

re_ = rec["response"]["event"]; rc = json.loads(re_["content"])
tx = step["delivered"]["settlement"]["transaction"]
check("7 receipt event: NIP-01 id + BIP-340 signature under the published key", sig_ok(re_))
check("7 receipt names this tx, terms_hash and output_hash", rec["request"]["tx_hash"].lower() == tx.lower()
      and rec["request"]["terms_hash"] == th and rec["request"]["output_hash"] == oh, tx)
check("7 signed receipt: settlement valid, amount and payee match", rc.get("settlement_status") == "valid" and rc.get("amount_matches") is True
      and rc.get("payee_matches") is True)

if "--rpc" in sys.argv:
    url = sys.argv[sys.argv.index("--rpc") + 1]
    q = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getTransactionReceipt", "params": [tx]}).encode()
    r = json.loads(urllib.request.urlopen(urllib.request.Request(url, q, {"Content-Type": "application/json", "User-Agent": "receipt-check/1"}), timeout=30).read())["result"]
    usdc = args["token"].lower(); frm = args["from"].lower()[2:]; to = args["to"].lower()[2:]
    check("rpc tx succeeded", r and r["status"] == "0x1")
    check("rpc Transfer(payer -> payTo, amount)", any(l["address"].lower() == usdc and l["topics"][0] == TR and l["topics"][1][-40:] == frm
          and l["topics"][2][-40:] == to and int(l["data"], 16) == int(args["amount_atomic"]) for l in r["logs"]))
    check("rpc AuthorizationUsed(payer, decision_ref)", any(l["address"].lower() == usdc and l["topics"][0] == AU and l["topics"][1][-40:] == frm
          and l["topics"][2][2:] == dref for l in r["logs"]))
print("ALL PASS" if ok else "SOME CHECKS FAILED")
sys.exit(0 if ok else 1)
