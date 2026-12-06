"""test_check_payment.py -- offline tests for check_payment.review() on the real delivered-resource payment (OneSource, Base tx 0x5962...f022).
The settlement fields below are what check_payment.settlement() reads from that tx; no network. python3 test_check_payment.py"""
import copy, hashlib, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bip340, check_payment as cp

V = json.load(open(os.path.join(HERE, "delivered-resource", "verdict.json")))
EV, ARGS = V["proof_event"], V["action_binding"]["args"]
S = {"token": "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913", "payer": "0x161dbdd73d025e9aedd4918a67c28e5bf9a87fb9",
     "payee": "0x52e29e0d2aa49bfbfc548c0a9f2196f4aa51f3ea", "amount": 1000, "chain_id": 8453, "block": 63628318,
     "nonce": "0x" + json.loads(EV["content"])["decision_ref"].split(":", 1)[1], "block_time": EV["created_at"] + 1}
bad = 0
def t(name, got, want):
    global bad; ok = got == want; bad += not ok; print(("PASS " if ok else "FAIL ") + f"{name}: {got}")

def resign(ev, content, key=b"test-checker-key-not-ours"):
    sk = hashlib.sha256(key).digest(); ev = dict(ev, content=json.dumps(content, separators=(",", ":")), pubkey=bip340.pubkey(sk).hex())
    ev["id"] = hashlib.sha256(json.dumps([0, ev["pubkey"], ev["created_at"], ev["kind"], ev["tags"], ev["content"]], separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    ev["sig"] = bip340.sign(sk, bytes.fromhex(ev["id"])).hex(); return ev

t("real payment, verdict, no args -> ordered but unscoped", cp.review(S, EV, None, set())[0], "UNSCOPED")
t("real payment, verdict + bound args", cp.review(S, EV, ARGS, set())[0], "VERIFIED")
t("no verdict", cp.review(S, None, None, set())[0], "NOT REVIEWED")
c = json.loads(EV["content"]); ev = dict(EV, content=json.dumps(dict(c, verdict="approve"), separators=(",", ":")))
t("verdict edited after signing", cp.review(S, ev, None, set())[0], "INVALID")
ev = resign(EV, c)
t("same verdict re-signed by an untrusted key (self-signed)", cp.review(S, ev, None, set())[0], "INVALID")
t("...accepted only when that key is passed as trusted", cp.review(S, ev, None, {ev["pubkey"]})[0], "UNSCOPED")
t("a different payment's nonce", cp.review(dict(S, nonce="0x" + "11" * 32), EV, None, set())[0], "INVALID")
t("settled before the verdict", cp.review(dict(S, block_time=EV["created_at"] - 5), EV, None, set())[0], "INVALID")
t("bound args vs a different payee on chain", cp.review(dict(S, payee="0x" + "22" * 20), EV, ARGS, set())[0], "INVALID")
t("bound args edited (amount)", cp.review(S, EV, dict(ARGS, amount_atomic="999"), set())[0], "INVALID")
c2 = dict(c, verdict="reject"); pre = {f: c2.get(f) for f in c2["decision_ref_preimage_fields"]}; c2["decision_ref"] = cp.sha(cp.jcs(pre))
ev = resign(EV, c2); S2 = dict(S, nonce="0x" + c2["decision_ref"].split(":", 1)[1])
t("a REJECT verdict that was paid anyway (trusted key)", cp.review(S2, ev, None, {ev["pubkey"]})[0], "INVALID")
# 12-06 (T. Oga, TSUNAGI review): the validity window and exactly-one-log rules
a3 = dict(ARGS, valid_before=str(S["block_time"])); c3 = dict(c, action_binding_args_hash=cp.sha(cp.jcs(a3)))
c3["decision_ref"] = cp.sha(cp.jcs({f: c3.get(f) for f in c3["decision_ref_preimage_fields"]})); ev3 = resign(EV, c3)
S3 = dict(S, nonce="0x" + c3["decision_ref"].split(":", 1)[1])
t("bound args signed, but settled at/after valid_before (trusted key)", cp.review(S3, ev3, a3, {ev3["pubkey"]})[0], "INVALID")
t("...the same args inside the window verify", cp.review(dict(S3, block_time=S["block_time"] - 1), ev3, a3, {ev3["pubkey"]})[0], "VERIFIED")
def receipt(n_au, n_tr):
    w = lambda a: "0x" + "00" * 12 + a[2:]
    au = {"address": S["token"], "topics": [cp.T_AUTH_USED, w(S["payer"]), S["nonce"]], "data": "0x"}
    tr = {"address": S["token"], "topics": [cp.T_TRANSFER, w(S["payer"]), w(S["payee"])], "data": hex(1000)}
    return {"status": "0x1", "blockNumber": hex(S["block"]), "logs": [au] * n_au + [tr] * n_tr}
for n_au, n_tr, want in ((1, 1, True), (2, 1, False), (1, 2, False)):
    cp.REPLAY = {cp._key("eth_getTransactionReceipt", ["0xtx"]): receipt(n_au, n_tr), cp._key("eth_getBlockByNumber", [hex(S["block"]), False]): {"timestamp": hex(S["block_time"])},
                 cp._key("eth_chainId", []): hex(8453)}
    t(f"receipt with {n_au} AuthorizationUsed + {n_tr} Transfer -> settled", cp.settlement("", "0xtx")[0] is not None, want)
cp.REPLAY = None
print(f"{16 - bad}/16 pass"); sys.exit(1 if bad else 0)
