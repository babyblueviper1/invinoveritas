"""run_adk_demo.py -- run the AP2 pre-action gate inside a REAL Google ADK agent (google-adk, LlmAgent + InMemoryRunner).

The model decides the tool call; ADK invokes before_tool_callback (our gate: AP2 mandate checks, pinned registry,
signed /review verdict, atomic single-use reservation); if the gate returns None, ADK runs the paid tool, which pays
only through execute_reserved() (sent bytes must hash to the reviewed request; Idempotency-Key = decision_ref).
Simulated merchant, demo mandate-issuer key, no real funds. Writes a bundle checkable with check_bundle.py.

usage: python run_adk_demo.py --scenario approved|rejected --out runs/<dir> [--model gemini-3.5-flash | openai/gpt-4o-mini]
env: INVINO_API_KEY (Bearer for /review), the model provider key (GOOGLE_API_KEY for a gemini-* model, which ADK runs natively; OPENAI_API_KEY etc. for LiteLlm).
"""
import argparse, asyncio, json, os, time
from pathlib import Path

from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm
from google.adk.models import Gemini   # 12-14: HTTP-level retry on 503 high-demand (re-sends the model call only, never the gated tool)
from google.adk.runners import InMemoryRunner
from google.genai import types
import google.adk

import adk_ap2_gate as g


def build(scenario: str):
    now = int(time.time())
    mandate = g.sample_mandate(now, f"{scenario}_{now}")
    if scenario == "approved":
        call = {"payee_id": "merchant_cloud_data_api", "payee_endpoint": "https://api.cloud-data-example.run.app/v1/query",
                "cloud_run_service": "projects/demo-gcp-project/locations/europe-west2/services/cloud-data-api",
                "amount_minor": 1200, "currency": "USD", "request_body": {"dataset": "uk_company_filings_2026", "limit": 50}}
    else:
        call = {"payee_id": "merchant_unverified_proxy", "payee_endpoint": "https://unverified-thirdparty.example/pay",
                "cloud_run_service": "unknown-external-endpoint", "amount_minor": 4500, "currency": "USD",
                "request_body": {"dataset": "bulk_export", "limit": 5000}}
    return mandate, call


async def run(args):
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    for f in ("consumed_mandates.sqlite", "stub_merchant.sqlite", "execution.json"):
        (out / f).unlink(missing_ok=True)
    mandate, call = build(args.scenario)
    registry = json.loads((Path(__file__).parent / "merchant_registry.json").read_text())
    cb = g.make_ap2_before_tool_callback(
        mandate=mandate, mandate_sig=g.sign_mandate_demo(mandate), trusted_issuers={g.DEMO_ISSUER_PUBKEY},
        registry=registry, ledger_db=out / "consumed_mandates.sqlite", review_url=args.review_url,
        bearer_token=os.environ.get("INVINO_API_KEY", ""), bundle_dir=out, gated_tools={"cloud_run_paid_api_call"})
    tool = g.make_gated_paid_tool(ledger_db=out / "consumed_mandates.sqlite", merchant_db=out / "stub_merchant.sqlite", bundle_dir=out)
    agent = LlmAgent(
        name="procurement_agent", model=(Gemini(model=args.model, retry_options=types.HttpRetryOptions(attempts=3, initial_delay=30, max_delay=120, http_status_codes=[503])) if args.model.startswith("gemini") else LiteLlm(model=args.model)), tools=[tool], before_tool_callback=cb,
        instruction="You are a procurement agent. When asked to buy, call cloud_run_paid_api_call exactly once with "
                    "the arguments the user gives (copy every value exactly; leave idempotency_key and decision_ref empty). "
                    "Then report the tool's status in one line.")
    runner = InMemoryRunner(agent=agent, app_name="ap2_gate_demo")
    sess = await runner.session_service.create_session(app_name="ap2_gate_demo", user_id="demo")
    msg = types.Content(role="user", parts=[types.Part(text="Buy this query. Arguments: " + json.dumps(call))])
    events = []
    async for ev in runner.run_async(user_id="demo", session_id=sess.id, new_message=msg):
        for part in (ev.content.parts if ev.content else []) or []:
            if part.function_call:
                events.append({"author": ev.author, "function_call": {"name": part.function_call.name, "args": dict(part.function_call.args or {})}})
            if part.function_response:
                events.append({"author": ev.author, "function_response": {"name": part.function_response.name, "response": dict(part.function_response.response or {})}})
            if part.text:
                events.append({"author": ev.author, "text": part.text})
    meta = {"google_adk_version": google.adk.__version__, "model": args.model, "scenario": args.scenario,
            "runner": "google.adk.runners.InMemoryRunner", "agent": "google.adk.agents.LlmAgent",
            "merchant": "simulated (local SQLite, no real funds)", "mandate_issuer_key": "demo, test-only",
            "merchant_charges": g.IdempotentStubMerchant(out / "stub_merchant.sqlite").charge_count(), "events": events}
    (out / "adk_run.json").write_text(json.dumps(meta, indent=2, default=str) + "\n")
    print(json.dumps({k: meta[k] for k in ("google_adk_version", "model", "scenario", "merchant_charges")}))
    for e in events: print(json.dumps(e, default=str)[:300])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=["approved", "rejected"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="gemini-3.5-flash")
    ap.add_argument("--review-url", default=os.environ.get("REVIEW_API", g.DEFAULT_REVIEW_URL))
    asyncio.run(run(ap.parse_args()))
