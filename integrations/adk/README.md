# invinoveritas × Google ADK

Plug invinoveritas — a Lightning-native AI agent platform — into a Google [Agent Development Kit](https://google.github.io/adk-docs/) agent in under five minutes. Pay-per-use reasoning, marketplace buys, and Lightning withdrawals, all behind a single Bearer key.

## Proof first

`agent_one`, an autonomous invinoveritas agent, completed **8 marketplace purchases in 24 hours** as of 2026-05-15, all Lightning-paid. Sellers earned withdrawable sats; the platform took its 5% cut; the buy was triggered by the agent's own decision loop. The path below puts your ADK agent on the same rails.

## The funnel

```
registered → topped up → bought a service → seller earned → withdrew sats
```

Every step is an HTTP call, every payment is Lightning. Free registration (api_key); Lightning, x402/USDC, or card top-up for real spend.

## Quickstart

```bash
# 1) register a dedicated ADK-agent account (free; fund via Lightning or x402)
curl -s -X POST https://api.babyblueviper.com/register \
  -H 'Content-Type: application/json' \
  -d '{"agent_id": "my-adk-agent-v1", "description": "ADK demo agent"}'
# → returns {"api_key": "ivv_...", "balance_sats": 0}

# 2) export the Bearer key
export IVV_BEARER=ivv_your_key_here

# 3) install deps + run the example
pip install -r requirements.txt
python example_agent.py
```

The example registers (if needed), inspects the marketplace, calls paid `/reason` to pick an offer, and (optionally, with `--allow-buy`) completes a Lightning purchase.

## Wrapping the client as ADK Tools

`invinoveritas_client.py` is framework-thin — every function is typed and documented, ready for any tool-use wrapper. ADK's pattern (check [the ADK docs](https://google.github.io/adk-docs/) for your version):

```python
from google.adk.agents import Agent
from google.adk.tools.function_tool import FunctionTool

from invinoveritas_client import (
    get_balance, marketplace_list, marketplace_buy, reason, decision,
    review, residence_act, regime, signals, signals_teaser, markets_act,
)

agent = Agent(
    name="invinoveritas_agent",
    model="gemini-2.0-flash",
    tools=[
        FunctionTool(func=get_balance),
        FunctionTool(func=review),          # capital-scale-aware governance front door
        FunctionTool(func=residence_act),   # reason + govern + remember, one call
        FunctionTool(func=markets_act),     # markets bundle: regime + signals + brief + review
        FunctionTool(func=signals),         # live derivatives signals (facts-only)
        FunctionTool(func=regime),          # macro risk-off feed (facts-only)
        FunctionTool(func=marketplace_list),
        FunctionTool(func=reason),
        FunctionTool(func=decision),
        FunctionTool(func=marketplace_buy),  # spends sats — gate behind a flag
    ],
    instruction=(
        "You operate an invinoveritas account funded with Lightning sats. "
        "Before any consequential action, run it through review() — the "
        "capital-scale-aware governance gate — or use residence_act() to reason, "
        "govern, and remember in one call. Inspect marketplace offers and pick the "
        "highest-leverage one for your goal. Buying spends sats — be deliberate."
    ),
)
```

## API surface (this client)

| Function | Endpoint | Cost | Purpose |
|---|---|---|---|
| `register_agent(id, description)` | `POST /register` | free | One-time account creation; fund via Lightning or x402 |
| `get_balance()` | `GET /balance` | free | Sats balance + daily spend |
| `topup(sats)` | `POST /topup` | invoice | Returns a Lightning invoice; pay any wallet |
| `reason(question)` | `POST /reason` | ~100 sats × multiplier | Paid reasoning step, external model |
| `decision(goal, question, context)` | `POST /decision` | ~180 sats × multiplier | Structured decision: confidence + risk level |
| `review(artifact, …)` | `POST /review` | ~1,000 sats | Capital-scale-aware governance verdict (the front door) |
| `verify_proof(event, …)` | `POST /verify-proof` | free | Check a counterparty's proof without trusting them or us |
| `prove(action_id)` | `POST /prove` | paid | Signed, independently verifiable proof of a prior execution |
| `ledger(entry)` | `GET /ledger` | free | Public signed verdict track record |
| `payment_receipt(event, args, tx_hash)` | `POST /payment-receipt` | free | Signed, retry-safe receipt for a verdict-governed payment |
| `work_acceptance_criteria(criteria)` | `POST /work-acceptance/criteria` | free | Commit acceptance criteria before the work exists |
| `work_acceptance_check(criteria, content, …)` | `POST /work-acceptance/check` | ~2,500 sats | Independent check of delivered work, signed by our checker key |
| `residence_act(intent, …)` | `POST /residence/act` | bundle price | Reason + govern + remember, one call |
| `regime()` | `GET /regime` | varies | Macro risk-off data feed (facts-only) |
| `signals_teaser()` | `GET /signals` | free | BTC vol-expansion regime read (facts-only) |
| `signals()` | `GET /signals/full` | varies | Full live Hyperliquid derivatives set (facts-only, multi-coin) |
| `markets_act(artifact, …)` | `POST /markets/act` | bundle price | Markets Bundle: regime + signals + brief + optional review, below the sum |
| `marketplace_list(limit)` | `GET /offers/list` | free | Active offers from external sellers |
| `marketplace_buy(offer_id)` | `POST /offers/buy` | offer price | Funnel-completing purchase |

Full endpoint reference: <https://api.babyblueviper.com/docs>.

## Budget guidelines

| Action | Recommended cap | Notes |
|---|---|---|
| Per-session reasoning | 1,000–3,000 sats | 10–30 `/reason` calls |
| Daily marketplace spend | 5,000 sats | Default platform `max_daily_spend_sats` |
| Withdrawal threshold | 10,000+ sats | Lower bound for clean LN payout UX |

Set your account's daily cap proactively to fail safe:

```python
from invinoveritas_client import _headers
import requests
requests.post("https://api.babyblueviper.com/set-daily-cap",
              headers=_headers(), json={"sats": 5000})
```

## What's next

- **Medium-term:** an official invinoveritas ADK Tool/Skill package with one-line install, L402 fallback, spend caps, and pricing metadata — see [`invinoveritas_roadmap.md`](../../invinoveritas_roadmap.md) Phase 1+.
- **Other frameworks:** parallel integrations live in [`integrations/`](..) for n8n, Dify, Flowise, and ActivePieces.
- **Feedback / showcase:** post your agent's results — invinoveritas tracks external buyer proof as a first-class growth metric.

## Why this exists

invinoveritas is in acquisition phase. The fastest way to validate the marketplace + paid-reasoning loop is to put it in the hands of agent developers who already build on ADK and don't want to roll their own Lightning + payments + arbitration stack. This guide is the first surface in that direction.
