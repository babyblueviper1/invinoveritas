"""make_vectors.py -- builds vectors.json from capsule_base.json (two real signed verdicts that settled ERC-8183 jobs 7 and 8 on
Base Sepolia) by changing one thing per case. Deterministic: the 'other key' is sha256('evidence-capsule test key'), public on purpose.
usage: python3 make_vectors.py > vectors.json"""
import copy, hashlib, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import bip340

base = json.load(open(os.path.join(HERE, "capsule_base.json")))
J7, J8 = base["jobs"]
V = {"proof": "VERIFIED", "recompute": "VERIFIED", "settlement": "VERIFIED"}
cases = []
def add(name, why, case, expect):
    case = copy.deepcopy(case); case.pop("job_id", None); cases.append({"name": name, "why": why, **case, "expect": expect})

add("job7_approve_completed", "approve verdict; the evaluator called complete() with reason = decision_ref; provider paid", J7, V)
add("job8_reject_refunded", "reject verdict; reject() with reason = decision_ref; client refunded", J8, V)
c = copy.deepcopy(J7); t = c["deliverable_text"]; c["deliverable_text"] = t[:-1] + ("x" if t[-1] != "x" else "y")
add("tampered_deliverable", "one byte of the delivered work changed", c, {"proof": "VERIFIED", "recompute": "INVALID"})
c = copy.deepcopy(J7); c["deliverable_text"] = None
add("missing_deliverable", "evidence withheld: the delivered bytes are not presented", c, {"proof": "VERIFIED", "recompute": "UNVERIFIABLE"})
c = copy.deepcopy(J8); ct = json.loads(c["verdict_event"]["content"]); ct["verdict"] = "approve"
c["verdict_event"]["content"] = json.dumps(ct, separators=(",", ":"))
add("verdict_edited_after_signing", "job 8's reject edited to approve, original id and signature kept", c, {"proof": "INVALID"})
c = copy.deepcopy(J8); ev = c["verdict_event"]; ct = json.loads(ev["content"]); ct["verdict"] = "approve"; ev["content"] = json.dumps(ct, separators=(",", ":"))
sk = hashlib.sha256(b"evidence-capsule test key").digest(); ev["pubkey"] = bip340.pubkey(sk).hex()
ev["id"] = hashlib.sha256(json.dumps([0, ev["pubkey"], ev["created_at"], ev["kind"], ev["tags"], ev["content"]], separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
ev["sig"] = bip340.sign(sk, bytes.fromhex(ev["id"])).hex()
add("resigned_by_other_key", "the edited verdict re-signed with a valid key that is not the published verdict key", c, {"proof": "INVALID"})
c = copy.deepcopy(J7); del c["verdict_event"]["sig"]
add("missing_signature", "verdict event presented without its signature", c, {"proof": "UNVERIFIABLE"})
c = copy.deepcopy(J7); c["chain_observation"] = copy.deepcopy(J8["chain_observation"])
add("job7_verdict_on_job8", "a real approve verdict replayed onto a different job", c, {"proof": "VERIFIED", "recompute": "INVALID"})
c = copy.deepcopy(J7); c["chain_observation"] = {k: v for k, v in c["chain_observation"].items() if k != "binding_args"}
add("job_not_observed", "the job's on-chain fields were not read (no RPC), so the binding cannot be checked", c, {"proof": "VERIFIED", "recompute": "UNVERIFIABLE"})
c = copy.deepcopy(J8); c["chain_observation"]["terminal_event"] = "JobCompleted"
add("reject_verdict_settled_as_complete", "the evaluator passed a reject verdict's decision_ref as the reason of complete()", c, {**V, "settlement": "INVALID"})
c = copy.deepcopy(J7); c["chain_observation"]["terminal_reason"] = "0x" + "00" * 32
add("settled_without_this_verdict", "the job settled with a different reason (no reference to this verdict)", c, {**V, "settlement": "INVALID"})
c = copy.deepcopy(J7); c["chain_observation"]["terminal_evaluator"] = "0x" + "11" * 20
add("settled_by_other_evaluator", "the terminal event names an evaluator other than the verdict's agent_id", c, {**V, "settlement": "INVALID"})
c = copy.deepcopy(J7); [c["chain_observation"].pop(k) for k in ("terminal_event", "terminal_reason", "terminal_evaluator", "payment", "terminal_tx")]
add("not_yet_settled", "valid verdict, bound to the job, but no terminal event yet", c, {**V, "settlement": "UNVERIFIABLE"})
# 12-05 (Pavlo Tvardovskyi's protected-relation controls): the money has to follow the verdict, to the right party, for the funded amount.
def pay(case, **kw):
    c = copy.deepcopy(case); p_ = c["chain_observation"]["payment"]
    for k, v in kw.items():
        if k.startswith("t_"): p_["transfer"][k[2:]] = v
        else: p_[k] = v
    return c
PROV, CLI = J7["chain_observation"]["job"]["provider"], J7["chain_observation"]["job"]["client"]
add("approve_paid_to_client", "JobCompleted, but PaymentReleased names the client", pay(J7, to=CLI, t_to=CLI), {**V, "settlement": "INVALID"})
add("reject_refunded_to_provider", "JobRejected, but Refunded names the provider", pay(J8, to=PROV, t_to=PROV), {**V, "settlement": "INVALID"})
add("approve_with_refund_event", "JobCompleted followed by Refunded instead of PaymentReleased", pay(J7, event="Refunded"), {**V, "settlement": "INVALID"})
add("partial_payment", "PaymentReleased for less than the funded amount", pay(J7, amount="1", t_amount="1"), {**V, "settlement": "INVALID"})
add("event_without_transfer", "PaymentReleased logged with no token Transfer to the provider", pay(J7, transfer={}), {**V, "settlement": "INVALID"})
add("transfer_of_other_token", "the Transfer moved a different token", pay(J7, t_token="0x" + "22" * 20), {**V, "settlement": "INVALID"})
c = copy.deepcopy(J7); c["chain_observation"]["payment"] = None
add("no_payment_observed", "terminal event observed, payment not observed", c, {**V, "settlement": "UNVERIFIABLE"})
c = copy.deepcopy(J7); c["chain_observation"]["job"]["evaluator"] = "0x" + "33" * 20
add("job_names_other_evaluator", "the job was created with a different evaluator than the one that settled it", c, {**V, "settlement": "INVALID"})
json.dump({"about": "Evidence Capsule vectors: a signed invinoveritas verdict as the evaluator's evidence for an ERC-8183 job. "
           "Run: python3 check_capsule.py vectors.json", "source": base["source"], "chain": base["chain"], "cases": cases}, sys.stdout, indent=1)
