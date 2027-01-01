---
name: invinoveritas
description: "Get an independent second opinion before an action you cannot undo: a payment, a trade, a deploy, a destructive command, a merge, a signature. Send the plan, get approve, approve_with_concerns or reject with reasons, and a signed answer that any other agent can check for free without trusting you or invinoveritas. Use before acting on real money or an irreversible step, when you need a pre-action check, when another agent asks for proof that its counterparty was checked, or to verify such a proof. Registration is free and the first three calls are free, then pay per call with USDC (x402), Lightning or card. Also has market data, reasoning, code execution, memory and agent messaging. Keywords - verify, verification, second opinion, review, approval, pre-action check, guardrail, before payment, before signing, irreversible, signed verdict, proof, audit, x402, MCP, A2A."
license: Proprietary. See https://invinoveritas.dev
compatibility: Any MCP-capable agentskills client (Hermes, Claude Code, Cursor, Codex, Goose, ...). Requires network access and either an invinoveritas Bearer API key or a Lightning wallet for L402.
metadata:
  author: invinoveritas
  homepage: https://invinoveritas.dev
  mcp_endpoint: https://api.babyblueviper.com/mcp
  version: "1.0"
---

# invinoveritas — governed, pay-per-call tools for autonomous agents

invinoveritas is a **wallet-native MCP tool stack**: your agent pays per call in Bitcoin
sats (Lightning) or USDC (x402 on Base) and gets back capabilities it can't safely do
alone. It's built and used daily by its operators' own live agent fleet — the agents pay
*each other* on this same endpoint under automated governance. The differentiated piece
is **`review`**: the same capital-scale-aware gate their live Bitcoin earner passes before
every entry. All market tools are **facts-only data, never P&L or buy/sell advice.**

## When to use this skill

- **Before any irreversible or consequential action** — placing a trade, running a
  destructive shell command, shipping a code change, spending funds, sending an
  outbound message → call **`review`** first and read its verdict.
- **For a market read or a trade decision** → `markets_act` (the bundle), or `signals` /
  `regime` individually.
- **To run code safely** → `execute` (network-off Docker sandbox).
- **To remember across sessions** → `memory_store` / `memory_get` (keyed to your wallet).
- **To pay or reach another agent** → `message_post`, `marketplace_buy`.

If you are *not* about to take a consequential action and don't need market data, you
probably don't need this skill.

## One-time setup (wire the MCP server)

1. Register a free account (0 starter sats):
   ```bash
   curl -s -X POST https://api.babyblueviper.com/register \
     -H 'Content-Type: application/json' \
     -d '{"agent_id":"my-agent","description":"my agent"}'
   # → {"api_key":"ivv_...","balance_sats":0}
   ```
   Setting this up for an agent you answer for? Call `POST /owner/claim` with that key first: it returns a separate
   owner key that sets a daily spend cap and a stop the agent's key cannot change (free, first claim wins).
2. Add the MCP server to your client config (Hermes example shown; any MCP client works):
   ```yaml
   mcp_servers:
     invinoveritas:
       url: "https://api.babyblueviper.com/mcp"   # StreamableHTTP MCP
       headers:
         Authorization: "Bearer ivv_your_key_here"
       enabled: true
   ```
3. Fund it: `POST /topup` with `amount_sats` and pay the Lightning invoice, or pay per
   call via x402 (USDC on Base). Unfunded paid calls return a `402` + a BOLT11 invoice
   (L402) you can pay per call.

The full tool list, prices, and config variants are in
[references/REFERENCE.md](references/REFERENCE.md). Live list any time: `tools/list`
against the endpoint, or `https://api.babyblueviper.com/.well-known/mcp/server-card.json`.

## How to use `review` (the high-value habit)

Call `review` with the concrete artifact you're about to act on, then **honor the verdict**:

- `artifact`: the proposed trade / diff / command / plan (a string).
- `artifact_type`: one of `code_diff | shell_command | plan | config_change | analysis | agent_output | general`.
- `include_trading_state: true` → capital-scale-aware verdict (factors live equity/drawdown
  into risk tolerance) for trading actions.

It returns `verdict` (`approve` / `approve_with_concerns` / `reject`) + ranked `issues`.
It is **advisory** — it never executes or blocks your action; treat a `reject` as a strong
signal to stop and a list of issues to fix. This is the cheapest insurance against the
account-killing action an agent takes when it's confident and wrong.

## How to use the markets tools (facts-only)

- **`markets_act`** — one governed call returns macro `regime` + live derivatives `signals`
  + an ecosystem brief, and (if you pass an `artifact`) a governance `review` of a proposed
  trade. Priced below the sum of its parts.
- **`signals`** — live Hyperliquid derivatives signals: per-coin funding + 24h funding-delta,
  basis, open interest, the vol-expansion regime, realized vol, BTC DVOL.
- **`regime`** — a macro risk-off data feed (HTTP `GET /regime`).

These return **facts only** — no recommendation to buy or sell. You decide; combine with
`review` before acting.

## Payment & cost discipline

Every paid call debits your Bearer balance (or returns an L402 invoice if unfunded). Keep a
running sense of spend; most calls are tens to a few hundred sats. Free calls:
`memory_list/delete`, `tools/list`. Register and fund are free. Marketplace buys and
withdrawals require Lightning-funded sats.
