# invinoveritas × Hermes Agent

invinoveritas is a verification layer for autonomous agents. Before an irreversible action it gives a neutral,
signed second opinion; after a decision it gives a signed record anyone can check. Every verdict also goes to a
public ledger before its outcome is known. Hermes can use it two ways.

## 1. Receipts for Hermes approval verdicts (plugin)

With `approvals.mode: smart`, Hermes's Guardian LLM approves or denies dangerous commands by itself, including in
cron, webhook and other unattended sessions, and nothing outside the machine records what it decided.

[**hermes-invinoveritas**](https://github.com/babyblueviper1/hermes-invinoveritas) is an observe-only plugin on
Hermes's documented `post_approval_response` hook. It gives each Guardian verdict a signed decision receipt:
- **Commitments, not plaintext:** the receipt holds salted commitments to the decision. The command never leaves
  your machine.
- **Free to check:** anyone can verify the signature at `/verify-proof`, with no account.
- **Yours to open:** you keep the salt and can open the receipt later.
- **Observe-only:** it never approves, denies or delays anything.

```bash
hermes plugins install babyblueviper1/hermes-invinoveritas
# prompted for INVINOVERITAS_API_KEY (free: POST https://api.babyblueviper.com/register)
```

Receipts cost 100 sats each, from your invinoveritas balance. Full disclosure (what is sent and what is stored)
is in the plugin's README.

## 2. A second opinion and proofs from inside the agent (MCP)

Hermes speaks MCP natively. Add the endpoint under `mcp_servers` in your Hermes config:

```yaml
mcp_servers:
  invinoveritas:
    url: "https://api.babyblueviper.com/mcp"     # Streamable HTTP MCP
    headers:
      Authorization: "Bearer ivv_your_key_here"
    enabled: true
    timeout: 120
    connect_timeout: 60
    tools:
      include: ["review", "verify_proof", "payment_receipt", "decision_receipt", "witness", "ledger"]
```

| Tool | What it does | Price |
|---|---|---|
| `review` | Independent verdict on a proposed action before it runs (approve / approve with concerns / revise / reject), signed when asked so the next party can check it | 1,000 sats (free try-it calls) |
| `verify_proof` | Check any invinoveritas proof (signature, issuer, artifact) without trusting the presenter or us | free |
| `payment_receipt` | Signed receipt for one verdict-governed payment. retry_state is read on chain, so the same nonce cannot double-pay; optional output hash and verified wallet approval show whether a settled job delivered | free |
| `decision_receipt` | Signed, salted commitment to a bounded-choice decision (the plugin above uses this) | 100 sats |
| `witness` | Timestamp and sign a third party's exact claim bytes, unjudged | 100 sats |
| `ledger` | Read the public verdict ledger | free |

Live tool list and prices: `tools/list` against the endpoint, or
`https://api.babyblueviper.com/.well-known/mcp/server-card.json`.

## Funding

Registration is free and carries no starter balance. Fund a key with Lightning (`POST /topup`), USDC via x402, or
card (`POST /billing/topup`). With no key, a paid call returns `402` with a Lightning invoice (L402); pay it and
retry.
