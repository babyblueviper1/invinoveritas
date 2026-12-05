"""build_base.py -- records capsule_base.json from ../erc8183-evaluator-demo/run.json (jobs 7 and 8) and a Base Sepolia RPC, through the
same observe() that check_capsule.py --rpc uses to re-check it.  usage: python3 build_base.py [rpc_url]"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import check_capsule as cc
run = json.load(open(os.path.join(HERE, "..", "erc8183-evaluator-demo", "run.json")))
rpc = cc.rpc_fn(sys.argv[1:] + ["https://sepolia.base.org", "https://base-sepolia-rpc.publicnode.com", "https://base-sepolia.gateway.tenderly.co"])
jobs = []
for j in run["jobs"]:
    if j["jobId"] not in (7, 8): continue
    st = {s["step"]: s["tx"] for s in j["steps"] if "tx" in s}
    txs = {"createJob_tx": st["createJob"], "fund_tx": st["fund"], "submit_tx": st["submit"], "terminal_tx": st.get("complete") or st["reject"]}
    jobs.append({"job_id": j["jobId"], "deliverable_text": j["deliverable_text"], "verdict_event": j["verdict_event"], "chain_observation": cc.observe(rpc, txs)})
json.dump({"chain": "Base Sepolia (84532)", "source": "examples/erc8183-evaluator-demo/run.json jobs 7 and 8; chain fields read by observe() 2026-12-05",
           "jobs": jobs}, open(os.path.join(HERE, "capsule_base.json"), "w"), indent=1)
for j in jobs: o = j["chain_observation"]; print(j["job_id"], o["terminal_event"], o["payment"]["event"], o["payment"]["to"], o["payment"]["amount"], o["job"])
