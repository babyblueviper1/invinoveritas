"""check_capsule.py -- offline check of a signed invinoveritas verdict used as an Evidence Capsule for an ERC-8183 job.
Standard library + bip340.py. No network, no call to invinoveritas.  usage: python3 check_capsule.py [vectors.json]

Every case gets ONE outcome per layer, and the layers stay separate (they fail for different reasons):
  1. proof      -- the verdict event id is the NIP-01 hash, its BIP-340 signature verifies, and the key is the published verdict key.
  2. recompute  -- artifact_hash == sha256(deliverable bytes); decision_ref == sha256(JCS(signed preimage)); the action_binding args
                   hash == sha256(JCS(chain id, contract, jobId, description hash, deliverable)) taken from the chain observation.
  3. settlement -- the terminal event's reason == decision_ref, and it matches the verdict (approve <-> JobCompleted,
                   reject <-> JobRejected); the evaluator it names == the job's evaluator == the verdict's agent_id; and the money
                   followed it: approve -> PaymentReleased to the job's provider, reject -> Refunded to the job's client, for the
                   funded amount, with a token Transfer from the jobs contract to that party for that amount in the same transaction
                   (12-05, Pavlo Tvardovskyi: money_event was recorded but not checked).
  observation (--rpc only) -- every recorded chain field is read again from an RPC and compared. Without --rpc the chain
                   observation is RECORDED, not authenticated: a case can only be as true as its capsule_base.json.
Outcomes: VERIFIED; INVALID (the bytes presented do not verify -- evidence against these bytes, not proof the claim is false);
UNVERIFIABLE (the check was attempted and could not be completed: an input it needs is missing). A layer is only run when the
layers before it are VERIFIED. Not checkable here, by design: whether the verdict was RIGHT (a judgment, not a recomputation).
Not shown by any layer: that the jobs contract made complete()/reject() depend on the verdict. The reference ERC-8183 contract accepts
any reason from the evaluator (Pavlo's eth_call controls: complete() with a reject decision_ref succeeds), so authorization rests on
the evaluator account acting only on a verdict; a contract evaluator that checks the verdict closes it.
usage: python3 check_capsule.py [vectors.json]          offline, recorded observation
       python3 check_capsule.py --rpc [URL] [vectors]   also re-reads every recorded field for the two real jobs"""
import hashlib, json, os, sys, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bip340

PUBLISHED_KEY = "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7"   # published: https://api.babyblueviper.com/.well-known/pq-key-binding.json


def jcs(o):   # RFC 8785 for the value types these preimages hold
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def proof(ev):
    if not ev or not all(k in ev for k in ("id", "pubkey", "created_at", "kind", "tags", "content", "sig")):
        return "UNVERIFIABLE", "verdict event missing or incomplete"
    ser = json.dumps([0, ev["pubkey"], ev["created_at"], ev["kind"], ev["tags"], ev["content"]], separators=(",", ":"), ensure_ascii=False)
    eid = hashlib.sha256(ser.encode()).hexdigest()
    if eid != ev["id"]: return "INVALID", "event id is not the NIP-01 hash of the event"
    try:
        sig_ok = bip340.verify(bytes.fromhex(ev["pubkey"]), bytes.fromhex(eid), bytes.fromhex(ev["sig"]))
    except ValueError:
        sig_ok = False
    if not sig_ok: return "INVALID", "BIP-340 signature does not verify"
    if ev["pubkey"] != PUBLISHED_KEY: return "INVALID", "signed by a key that is not the published verdict key"
    return "VERIFIED", ""


def recompute(c, text, obs):
    if text is None: return "UNVERIFIABLE", "deliverable bytes not provided"
    if c.get("artifact_hash") != hashlib.sha256(text.encode()).hexdigest(): return "INVALID", "artifact_hash != sha256(deliverable)"
    pf = c.get("decision_ref_preimage_fields") or []
    if "sha256:" + hashlib.sha256(jcs({k: c.get(k) for k in pf})).hexdigest() != c.get("decision_ref"):
        return "INVALID", "decision_ref does not recompute from the signed preimage"
    args = (obs or {}).get("binding_args")
    if not args: return "UNVERIFIABLE", "chain observation of the job (binding args) not provided"
    if c.get("action_binding_tool_hash") != "sha256:" + hashlib.sha256(b"erc8183.evaluate").hexdigest():
        return "INVALID", "verdict is not bound to erc8183.evaluate"
    if c.get("action_binding_args_hash") != "sha256:" + hashlib.sha256(jcs(args)).hexdigest():
        return "INVALID", "verdict is bound to a different job (args hash mismatch)"
    return "VERIFIED", ""


def settlement(c, obs):
    if not obs or not obs.get("terminal_event"): return "UNVERIFIABLE", "no terminal event observed (job not settled, or not read)"
    if obs.get("terminal_reason", "").lower() != "0x" + c["decision_ref"].split(":")[1]: return "INVALID", "terminal reason != decision_ref"
    want = {"approve": "JobCompleted", "reject": "JobRejected"}.get(c.get("verdict"))
    if want is None: return "UNVERIFIABLE", f"verdict '{c.get('verdict')}' has no ERC-8183 terminal state"
    if obs["terminal_event"] != want: return "INVALID", f"verdict {c.get('verdict')} settled as {obs['terminal_event']}"
    if (obs.get("terminal_evaluator") or "").lower() != (c.get("action_binding_agent_id") or "").lower():
        return "INVALID", "evaluator in the terminal event != the verdict's agent_id"
    job, pay = obs.get("job") or {}, obs.get("payment") or {}
    if not job or not pay: return "UNVERIFIABLE", "job parties or payment not observed"
    if job.get("evaluator", "").lower() != obs["terminal_evaluator"].lower(): return "INVALID", "terminal evaluator != the job's evaluator"
    want_ev, want_to = {"JobCompleted": ("PaymentReleased", job.get("provider")), "JobRejected": ("Refunded", job.get("client"))}[want]
    if pay.get("event") != want_ev: return "INVALID", f"{want} settled with {pay.get('event')}, expected {want_ev}"
    if (pay.get("to") or "").lower() != (want_to or "").lower(): return "INVALID", f"{want_ev} paid {pay.get('to')}, not the job's {'provider' if want_ev == 'PaymentReleased' else 'client'}"
    if pay.get("amount") != job.get("funded_amount"): return "INVALID", "amount paid != amount funded"
    tr = pay.get("transfer") or {}
    if not (tr.get("token", "").lower() == job.get("token", "").lower() and tr.get("from", "").lower() == job.get("contract", "").lower()
            and tr.get("to", "").lower() == (want_to or "").lower() and tr.get("amount") == pay["amount"]):
        return "INVALID", "no matching token Transfer from the jobs contract to that party in the terminal transaction"
    return "VERIFIED", ""


# ---- chain observation: the same function builds capsule_base.json and re-checks it under --rpc ----
T_COMPLETED = "0x0fd54bd364fa9e67f17b091aefe930932c09fe7651cf5ad02c71a418f3341444"
T_REJECTED = "0xae7362b1af91f4492868987b9c73990d780060811551b58728fbe96fd1bab275"
T_PAID = "0x21d71db5be59bb9fa133895586b7404307dd33fb93b16db09dc6f1d9d7d231b0"
T_REFUND = "0x7ca5472b7ea78c2c0141c5a12ee6d170cf4ce8ed06be3d22c8252ddfc7a6a2c4"
T_SUBMIT = "0x80c17db79857f338a6a6df68a6883ecc0ce78e2202fe61ed979733573f40538e"
T_TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"   # ERC-20 Transfer(address,address,uint256)


def rpc_fn(urls):
    def call(m, p):
        q = json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(); err = None
        for u in urls:
            try:
                r = json.loads(urllib.request.urlopen(urllib.request.Request(u, data=q, headers={"Content-Type": "application/json", "User-Agent": "c/1"}), timeout=30).read())
                if r.get("result") is not None: return r["result"]
                err = r.get("error") or "null result"
            except Exception as e:  # noqa: BLE001
                err = e
        raise RuntimeError(f"no RPC returned {m}: {err}")
    return call


def _addr(word): return "0x" + word[-40:].lower()


def _one(logs, what):
    """Exactly one matching log, else refuse: with several, which one is "the" event would depend on log order (12-06, T. Oga)."""
    if len(logs) != 1: raise ValueError(f"{len(logs)} {what} logs (exactly one required)")
    return logs[0]


def observe(rpc, txs):
    """txs = {createJob_tx, fund_tx, submit_tx, terminal_tx}. Reads parties from the jobs contract's creation log (topics jobId, client,
    provider; data word 0 = evaluator), the funded amount and token from the fund tx's Transfer into the jobs contract, the terminal
    event, the payment event and its token Transfer, and the binding args."""
    cj = rpc("eth_getTransactionReceipt", [txs["createJob_tx"]]); term = rpc("eth_getTransactionReceipt", [txs["terminal_tx"]])
    tl = _one([l for l in term["logs"] if l["topics"] and l["topics"][0] in (T_COMPLETED, T_REJECTED)], "terminal JobCompleted/JobRejected"); contract = tl["address"].lower(); job_id = int(tl["topics"][1], 16)
    cl = _one([l for l in cj["logs"] if l["address"].lower() == contract and len(l["topics"]) >= 4 and int(l["topics"][1], 16) == job_id], "job creation")
    fund = rpc("eth_getTransactionReceipt", [txs["fund_tx"]])
    ft = _one([l for l in fund["logs"] if l["topics"] and l["topics"][0] == T_TRANSFER and len(l["topics"]) >= 3 and _addr(l["topics"][2]) == contract], "funding Transfer into the jobs contract")
    pl = [l for l in term["logs"] if l["topics"][0] in (T_PAID, T_REFUND)]
    pay = None
    if len(pl) > 1: raise ValueError(f"{len(pl)} PaymentReleased/Refunded logs (at most one)")
    if pl:
        to = _addr(pl[0]["topics"][2]); amt = str(int(pl[0]["data"][2:66], 16))
        trs = [l for l in term["logs"] if l["topics"][0] == T_TRANSFER and _addr(l["topics"][1]) == contract and _addr(l["topics"][2]) == to]
        if len(trs) > 1: raise ValueError(f"{len(trs)} payout Transfer logs (at most one)")
        tr = {"token": trs[0]["address"].lower(), "from": contract, "to": to, "amount": str(int(trs[0]["data"][2:66], 16))} if trs else {}
        pay = {"event": "PaymentReleased" if pl[0]["topics"][0] == T_PAID else "Refunded", "to": to, "amount": amt, "transfer": tr}
    sub = rpc("eth_getTransactionReceipt", [txs["submit_tx"]]); sl = _one([l for l in sub["logs"] if l["topics"] and l["topics"][0] == T_SUBMIT], "submit")
    cjt = rpc("eth_getTransactionByHash", [txs["createJob_tx"]]); h = cjt["input"][10:]
    off = int(h[64 * 3:64 * 3 + 64], 16) * 2; n = int(h[off:off + 64], 16); desc = bytes.fromhex(h[off + 64:off + 64 + 2 * n]).decode()
    return {"binding_args": {"chain_id": int(rpc("eth_chainId", []), 16), "contract": contract, "job_id": job_id,
                             "description_sha256": hashlib.sha256(desc.encode()).hexdigest(), "deliverable": "0x" + sl["data"][-64:]},
            "job": {"contract": contract, "client": _addr(cl["topics"][2]), "provider": _addr(cl["topics"][3]), "evaluator": _addr(cl["data"][2:66]),
                    "token": ft["address"].lower(), "funded_amount": str(int(ft["data"][2:66], 16))},
            "terminal_event": "JobCompleted" if tl["topics"][0] == T_COMPLETED else "JobRejected", "terminal_reason": "0x" + tl["data"][2:66],
            "terminal_evaluator": _addr(tl["topics"][2]), "payment": pay, **txs}


def rpc_recheck(urls, base_path):
    """observation layer: re-read every recorded field of the two real jobs and compare with capsule_base.json."""
    base = json.load(open(base_path)); rpc = rpc_fn(urls); bad = 0
    for j in base["jobs"]:
        rec = j["chain_observation"]; txs = {k: rec[k] for k in ("createJob_tx", "fund_tx", "submit_tx", "terminal_tx")}
        try:
            live = observe(rpc, txs)
        except Exception as e:  # noqa: BLE001
            print(f"job {j['job_id']}: observation=UNVERIFIABLE ({e})"); bad += 1; continue
        diff = [k for k in live if live[k] != rec.get(k)]
        print(f"job {j['job_id']}: observation={'VERIFIED' if not diff else 'INVALID'}" + (f" (differs: {diff})" if diff else " (every recorded field matches the chain)"))
        bad += bool(diff)
    return bad


def run_case(case):
    ev = case.get("verdict_event"); out = {}
    out["proof"] = proof(ev)
    if out["proof"][0] != "VERIFIED": return out
    c = json.loads(ev["content"]); obs = case.get("chain_observation")
    out["recompute"] = recompute(c, case.get("deliverable_text"), obs)
    if out["recompute"][0] != "VERIFIED": return out
    out["settlement"] = settlement(c, obs)
    return out


if __name__ == "__main__":
    argv = sys.argv[1:]; rpc_bad = 0
    if "--rpc" in argv:
        i = argv.index("--rpc"); argv.pop(i)
        urls = ([argv.pop(i)] if i < len(argv) and argv[i].startswith("http") else []) + [
            "https://sepolia.base.org", "https://base-sepolia-rpc.publicnode.com", "https://base-sepolia.gateway.tenderly.co"]
        rpc_bad = rpc_recheck(urls, os.path.join(HERE, "capsule_base.json"))
    vec = json.load(open(argv[0] if argv else os.path.join(HERE, "vectors.json")))
    bad = 0
    for case in vec["cases"]:
        got = run_case(case)
        flat = {k: v[0] for k, v in got.items()}
        ok = flat == case["expect"]; bad += not ok
        why = "; ".join(f"{k}: {v[1]}" for k, v in got.items() if v[1])
        print(f"{'PASS' if ok else 'FAIL'} {case['name']:<28} " + " ".join(f"{k}={v}" for k, v in flat.items()) + (f"   ({why})" if why else ""))
    print(f"{len(vec['cases']) - bad}/{len(vec['cases'])} cases match their expected outcome"); sys.exit(1 if bad or rpc_bad else 0)
