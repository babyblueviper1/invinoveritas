"""check_capsule.py -- offline check of a signed invinoveritas verdict used as an Evidence Capsule for an ERC-8183 job.
Standard library + bip340.py. No network, no call to invinoveritas.  usage: python3 check_capsule.py [vectors.json]

Every case gets ONE outcome per layer, and the layers stay separate (they fail for different reasons):
  1. proof      -- the verdict event id is the NIP-01 hash, its BIP-340 signature verifies, and the key is the published verdict key.
  2. recompute  -- artifact_hash == sha256(deliverable bytes); decision_ref == sha256(JCS(signed preimage)); the action_binding args
                   hash == sha256(JCS(chain id, contract, jobId, description hash, deliverable)) taken from the chain observation.
  3. settlement -- the terminal event's reason == decision_ref, and it matches the verdict (approve <-> JobCompleted,
                   reject <-> JobRejected), and the evaluator it names == the verdict's agent_id.
Outcomes: VERIFIED; INVALID (the bytes presented do not verify -- evidence against these bytes, not proof the claim is false);
UNVERIFIABLE (the check was attempted and could not be completed: an input it needs is missing). A layer is only run when the
layers before it are VERIFIED. Not checkable here, by design: whether the verdict was RIGHT (a judgment, not a recomputation).
The chain observation is recorded in the file; check.py in ../erc8183-evaluator-demo reads the same fields from a live RPC."""
import hashlib, json, os, sys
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
    return "VERIFIED", ""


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
    vec = json.load(open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "vectors.json")))
    bad = 0
    for case in vec["cases"]:
        got = run_case(case)
        flat = {k: v[0] for k, v in got.items()}
        ok = flat == case["expect"]; bad += not ok
        why = "; ".join(f"{k}: {v[1]}" for k, v in got.items() if v[1])
        print(f"{'PASS' if ok else 'FAIL'} {case['name']:<28} " + " ".join(f"{k}={v}" for k, v in flat.items()) + (f"   ({why})" if why else ""))
    print(f"{len(vec['cases']) - bad}/{len(vec['cases'])} cases match their expected outcome"); sys.exit(1 if bad else 0)
