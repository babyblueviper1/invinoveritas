"""Check the two ERC-8183 jobs in run.json from public data only: a Base Sepolia RPC and the signed verdict events.
Standard library + this folder's bip340.py. No call to invinoveritas.  usage: python3 check.py [--rpc https://sepolia.base.org]

For each job: (1) the evaluator's terminal log (JobCompleted / JobRejected) carries reason == the verdict's decision_ref;
(2) the money followed it (PaymentReleased to the provider / Refunded to the client) in the same transaction; (3) the provider's
JobSubmitted deliverable == sha256(deliverable_text) == the verdict's signed artifact_hash; (4) the verdict event id is the
NIP-01 hash and its BIP-340 signature verifies under the event pubkey (our published verdict key); (5) the evaluator is a
different address from client and provider (separation only: all three accounts are ours, see README).
12-03 (jobs 7+): (6) decision_ref recomputes from the signed preimage (sha256 of the JCS object over decision_ref_preimage_fields);
(7) the verdict's action_binding names this job: tool erc8183.evaluate, agent_id = the evaluator named in the terminal event, and
args {chain_id, contract, job_id, description_sha256, deliverable} each read back from the chain (eth_chainId, the emitting
contract, the jobId topic, sha256 of the description in the createJob calldata, the JobSubmitted deliverable), hashed to the
signed action_binding_args_hash. A run without action_binding (jobs 3-4) reports that instead of passing it.
usage: python3 check.py [run.json] [--rpc URL]  (falls back across public Base Sepolia RPCs)"""
import hashlib, json, os, sys, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bip340

# 12-03: some sepolia.base.org nodes have pruned these blocks (reported by a reader); try public RPCs in order, --rpc goes first.
RPCS = ([sys.argv[sys.argv.index("--rpc") + 1]] if "--rpc" in sys.argv else []) + [
    "https://sepolia.base.org", "https://base-sepolia-rpc.publicnode.com", "https://base-sepolia.gateway.tenderly.co"]
args_ = [a for a in sys.argv[1:] if a.endswith(".json")]
run = json.load(open(args_[0] if args_ else os.path.join(HERE, "run.json")))
def jcs(o):   # RFC 8785 for the value types these preimages hold (strings, integers, null, lists, objects)
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
def calldata_string(inp, word):   # ABI: the dynamic string whose offset is head word `word`
    h = inp[10:]; off = int(h[64 * word:64 * word + 64], 16) * 2; n = int(h[off:off + 64], 16)
    return bytes.fromhex(h[off + 64:off + 64 + 2 * n]).decode()
ok = True
def check(name, cond, detail=""):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else "  " + detail))
def rpc(m, p):
    q = json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(); err = None
    for url in RPCS:   # a missing (pruned) result or an error moves on to the next RPC
        try:
            r = json.loads(urllib.request.urlopen(urllib.request.Request(url, data=q, headers={"Content-Type": "application/json", "User-Agent": "c/1"}), timeout=30).read())
            if r.get("result") is not None:
                return r["result"]
            err = r.get("error") or "null result"
        except Exception as e:  # noqa: BLE001
            err = e
    raise SystemExit(f"no RPC returned {m} {p}: {err}")
# keccak topic hashes of the ERC-8183 events are in topics.json (stdlib has no keccak; recompute with any keccak tool)
TOPICS = {
 "JobSubmitted(uint256,address,bytes32)": None, "JobCompleted(uint256,address,bytes32)": None, "JobRejected(uint256,address,bytes32)": None,
 "PaymentReleased(uint256,address,uint256)": None, "Refunded(uint256,address,uint256)": None}
TOPICS.update(json.load(open(os.path.join(HERE, "topics.json"))))
inv = {v: k for k, v in TOPICS.items()}
acc = run["accounts"]
check("evaluator differs from client and provider (separation, not independence)", len({a.lower() for a in acc.values()}) == 3)
for j in run["jobs"]:
    print(f"== job {j['jobId']} {j['label']}: verdict {j['verdict']} ({j['confidence']})")
    steps = {s["step"]: s for s in j["steps"] if "tx" in s}
    term = steps.get("complete") or steps.get("reject")
    logs = rpc("eth_getTransactionReceipt", [term["tx"]])["logs"]
    by = {inv.get(l["topics"][0]): l for l in logs if l["topics"][0] in inv}
    kind = "JobCompleted(uint256,address,bytes32)" if "complete" in steps else "JobRejected(uint256,address,bytes32)"
    lg = by.get(kind)
    check(f"{kind.split('(')[0]} emitted for job {j['jobId']}", lg is not None and int(lg["topics"][1], 16) == j["jobId"])
    check("reason == the verdict's decision_ref", lg is not None and lg["data"][2:66] == j["decision_ref"].split(":")[1])
    if "complete" in steps:
        pr = by.get("PaymentReleased(uint256,address,uint256)")
        check("PaymentReleased to the provider in the same tx", pr is not None and pr["topics"][2][-40:] == acc["provider"].lower()[2:])
    else:
        rf = by.get("Refunded(uint256,address,uint256)")
        check("Refunded to the client in the same tx", rf is not None and rf["topics"][2][-40:] == acc["client"].lower()[2:])
    dh = hashlib.sha256(j["deliverable_text"].encode()).hexdigest()
    sub = steps.get("submit")
    if sub:
        sl = [l for l in rpc("eth_getTransactionReceipt", [sub["tx"]])["logs"] if inv.get(l["topics"][0]) == "JobSubmitted(uint256,address,bytes32)"]
        check("JobSubmitted deliverable == sha256(deliverable_text)", sl and sl[0]["data"][-64:] == dh)
    else:
        check("JobSubmitted deliverable == sha256(deliverable_text) (submitted before a resume; compare run.json deliverable)", j["deliverable"][2:] == dh)
    ev = j["verdict_event"]; content = json.loads(ev["content"])
    # 12-03 (Zealynx, eth-mag t/30447/31): the verdict field is in the decision_ref preimage, so the signed verdict must match the
    # terminal event the chain actually emitted -- approve only with JobCompleted, reject only with JobRejected -- or a reject verdict
    # sent as the reason of complete() would pass every other check.
    emitted = [k for k in ("JobCompleted(uint256,address,bytes32)", "JobRejected(uint256,address,bytes32)") if k in by]
    want = {"approve": ["JobCompleted(uint256,address,bytes32)"], "reject": ["JobRejected(uint256,address,bytes32)"]}.get(content.get("verdict"))
    check("signed verdict matches the emitted event (approve <-> JobCompleted, reject <-> JobRejected)", want is not None and emitted == want,
          "verdict %s, emitted %s" % (content.get("verdict"), [e.split("(")[0] for e in emitted]))
    check("verdict signs artifact_hash == sha256(deliverable_text)", content.get("artifact_hash") == dh)
    check("verdict decision_ref == run decision_ref", content.get("decision_ref") == j["decision_ref"])
    ser = json.dumps([0, ev["pubkey"], ev["created_at"], ev["kind"], ev["tags"], ev["content"]], separators=(",", ":"), ensure_ascii=False)
    eid = hashlib.sha256(ser.encode()).hexdigest()
    check("verdict event id == NIP-01 hash", eid == ev["id"])
    check("verdict BIP-340 signature verifies", bip340.verify(bytes.fromhex(ev["pubkey"]), bytes.fromhex(eid), bytes.fromhex(ev["sig"])))
    # 12-06: a valid signature says nothing about WHO reviewed -- the signer must be the published checker key, not a self-chosen one
    check("verdict signed by the published checker key (api.babyblueviper.com/.well-known/pq-key-binding.json)",
          ev["pubkey"] == "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7", ev["pubkey"][:16])
    pf = content["decision_ref_preimage_fields"]
    check("decision_ref recomputes from the signed preimage",
          "sha256:" + hashlib.sha256(jcs({k: content.get(k) for k in pf})).hexdigest() == content["decision_ref"])
    if not content.get("action_binding_args_hash"):
        print("NOTE no action_binding: this verdict is bound to the deliverable bytes only, not to a job (jobs 3-4; see README)")
        continue
    tx = rpc("eth_getTransactionByHash", [term["tx"]])
    cj = rpc("eth_getTransactionByHash", [steps["createJob"]["tx"]])
    onchain = {"chain_id": int(rpc("eth_chainId", []), 16), "contract": lg["address"].lower() if lg else None,
               "job_id": int(lg["topics"][1], 16) if lg else None,
               "description_sha256": hashlib.sha256(calldata_string(cj["input"], 3).encode()).hexdigest(),
               "deliverable": "0x" + (sl[0]["data"][-64:] if sub and sl else "")}
    check("createJob went to the same contract", cj["to"].lower() == onchain["contract"])
    check("action_binding tool hash == sha256('erc8183.evaluate')",
          content["action_binding_tool_hash"] == "sha256:" + hashlib.sha256(b"erc8183.evaluate").hexdigest())
    # 12-03 (Zealynx): compare agent_id with the evaluator the terminal event names, not the tx sender, so a contract evaluator
    # (one that checks the verdict itself before calling complete) verifies the same way; tx.from is printed for an EOA evaluator.
    ev_eval = "0x" + lg["topics"][2][-40:] if lg and len(lg["topics"]) > 2 else None
    check("action_binding agent_id == the evaluator named in the terminal event", content["action_binding_agent_id"] == ev_eval,
          "event evaluator %s, tx.from %s" % (ev_eval, tx["from"].lower()))
    check("action_binding args (chain, contract, jobId, description hash, deliverable) read from chain hash to the signed value",
          content["action_binding_args_hash"] == "sha256:" + hashlib.sha256(jcs(onchain)).hexdigest(), json.dumps(onchain))
print("ALL PASS" if ok else "SOME CHECKS FAILED"); sys.exit(0 if ok else 1)
