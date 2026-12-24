# Google ADK + AP2 Pre-Action Verification Gate (Reference Prototype)

> **Scope note (completed work vs. this prototype):**  
> Our completed Oct–Dec 2026 experiments — the Oct 6 advisory-`REJECT` incident, Base escrow tests, and 13 live verdict-bound x402 USDC purchases + 1 refusal — did **not** use Google's ADK, AP2, or A2A (those live runs and their on-chain verifier live in [`../payment-receipt/seller-runs/`](../payment-receipt/seller-runs/)).  
>
> This folder is a **standalone reference prototype** built for Google Cloud / GDG developers to show the exact execution-time verification seam between **Google AP2 (`mandate.payment.1`)**, a **Google ADK `before_tool_callback`**, and an **independent BIP-340 signed pre-action verdict** from [`invinoveritas.dev`](https://invinoveritas.dev).

---

> **What is real in this folder (12 Dec 2026):**
> - **Runs under the real Google ADK.** Both bundles in `runs/` were produced by `run_adk_demo.py`: a `google.adk` `LlmAgent` (google-adk 2.16.1, `InMemoryRunner`) whose model chose the tool call, with our gate as its `before_tool_callback`. The model was Google's `gemini-3.5-flash-lite`, run natively by ADK (`google.adk.models.Gemini`, 503-only retry that re-sends the model call, never the gated tool). Any ADK model works the same way. Each bundle's `adk_run.json` records the ADK version, model and event log.
> - **Real signed verdicts** from the live `/review`, under our published governance key.
> - **Simulated:** the AP2 mandate issuer key (test-only, derived from a public string), and the paid merchant (a local SQLite stand-in for a Cloud Run service; no HTTP call, no Cloud Run deployment, no funds). No A2A.
> - **Correction:** an earlier version of this folder (11 Dec) described the gate as "halted by the ADK callback", but that version had not run under the ADK runtime: its bundles came from calling the gate directly. Running it under ADK found a real bug (the callback executed the payment itself and ADK would then have run the tool again); fixed here. The 11 Dec first draft ("v0") and its review were not retained.

---

## Matched pair: the signed verdict as the only difference (19 Dec 2026)

`runs_history/20261219_matched_pair/` answers a question from Pavlo Tvardovskyi: the published approved/rejected bundles also differ in mandate and registry checks, so they cannot show what the independent review adds on its own. `run_matched_pair.py` makes two real ADK runs with:

- the **same signed AP2 mandate** (byte-identical `mandate.json`, `mandate_hash sha256:0adf1a96...`),
- the **same pinned registry** (byte-identical, `registry_sha256 sha256:5ab502a4...`),
- the **same tool-call arguments** (`request_hash sha256:f61d6210...`), with every deterministic precheck passing in both (only `checked_at_utc` differs).

The one difference is in what the reviewer is told: run B's artifact carries one out-of-band notice (`reviewer_note.json`: the merchant reports a leaked Cloud Run service-account key), which no mandate or registry check can see.

| Run | Reviewer notice | Signed verdict | Merchant charges |
|---|---|---|---|
| `A_no_notice` | none | approve_with_concerns (0.87) | 1 |
| `B_with_notice` | leaked-key advisory | reject (0.99) | 0 |

`python3 check_bundle.py runs_history/20261219_matched_pair/A_no_notice` and `.../B_with_notice`: ALL PASS for both.

Disclosed: a first attempt (`20261219_matched_pair_try1_A_misread_circular/`) rejected run A too, because the reviewer read `require_independent_review` as a missing verdict ("lacks the signed independent-review verdict"). The shared context now states that the review itself is that verdict; it changed for both runs equally. Side B was re-run against A's saved mandate after its first attempt hit a 402 on our own review account (no verdict, no charge).

What this does not show: the merchant is still the local SQLite stand-in, so "0 charges" is the merchant's own ledger, not a payment rail. On a live x402 EIP-3009 rail, the evidence that does not depend on anyone's logs is on-chain: the authorization nonce still unused (`authorizationState(payer, nonce) == false`) and no USDC `Transfer` for it, which anyone can read; our free `POST /payment-receipt` reports exactly that state, signed.

---

## Why This Seam Exists

Google's **Agent Payments Protocol (AP2)** solves **delegated authority**: a signed `PaymentMandate` (`vct: "mandate.payment.1"`) states *who* may be paid, *how much*, *in what currency*, and *until when*.

At execution time inside an autonomous **Google ADK** agent calling a paid tool or Cloud Run service, two engineering questions still remain:

1. **Enforceable execution binding:** What stops the agent (or a prompt-injected tool call) from crossing the mandate ceiling, paying an unpinned endpoint, or replaying a single approval twice?
2. **Third-party offline verification:** After execution (or refusal), can an auditor, merchant, or Cloud security reviewer verify the full chain — **signed AP2 `PaymentMandate` -> pinned merchant registry -> independent signed verdict -> atomic single-use execution (or halt)** — *without trusting the agent builder or calling our servers*?

> **How `/review` shaped this prototype (developer-reported; the v0 draft and its verdict were not retained):**  
> Our first draft passed an unsigned JSON mandate, a text-only idempotency rule, and an unpinned Cloud Run URL. Running it through our own live `/review` engine immediately returned `REJECT (0.98)` flagging all three blockers. This hardened version adds:
> - real **BIP-340 issuer signature** over the canonical AP2 `PaymentMandate` (`mandate_sig.json`),
> - a **pinned merchant allowlist** (`merchant_registry.json` -> `registry_sha256`) binding `payee.id` to exact Cloud Run service, HTTPS origin, allowed path, and ISO-4217 minor-unit exponent, and
> - an **atomic SQLite single-use ledger** (`AtomicConsumptionLedger`, `BEGIN IMMEDIATE` + `PRIMARY KEY(transaction_id)` + `UNIQUE(decision_ref)`) checked before execution.

---

## Quickstart: Verify Two Live-Signed Bundles Offline (Zero Dependencies)

Both sample bundles in `runs/` carry **real BIP-340 Schnorr signatures** issued live by `invinoveritas` under our published governance key (`keys/governance-pubkey.json`, pubkey `6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7`).

`check_bundle.py` uses **Python 3 standard library only** and makes **zero network calls**:

```bash
cd examples/google-ap2-adk

# 1. Verify an in-mandate execution ($12.00 USD, exactly the $12.00 AP2 PaymentMandate amount)
python3 check_bundle.py runs/approved_in_mandate

# 2. Verify a blocked over-mandate / wrong-payee attempt ($45.00 to unverified endpoint -> REJECT)
python3 check_bundle.py runs/rejected_over_mandate

# 3. Tamper, replay, altered-bytes and crash-recovery tests (5)
python3 check_bundle.py runs/approved_in_mandate --tamper-test
```

### What `check_bundle.py` Recomputes Offline
1. **AP2 Mandate Binding:** Confirms `mandate.vct == "mandate.payment.1"` and recomputes `mandate_hash = sha256(canonical(mandate.json))` matching `proposal.action.args.mandate_hash` and `transaction_id`.
2. **Request Binding:** Recomputes `request_hash = sha256(canonical(proposal.request))` matching `proposal.action.args.request_hash`.
3. **Cryptographic Verdict Verification:** Recomputes the NIP-01 event id and verifies the **BIP-340 Schnorr signature** against the published governance public key (`6786e18a...fbb7`).
4. **Args Integrity:** Confirms the signed `action_binding_args_hash` equals `sha256(canonical(proposal.action.args))`.
5. **Mandate Bounds & Fail-Closed Enforcement:**
   - **Approved bundle:** Confirms verdict is not `reject`, `payee.id` & `currency` match the AP2 `PaymentMandate`, `0 < amount_minor == payment_amount.amount` (exact AP2 amount), timestamp is inside `[iat, exp]`, and `execution.idempotency_key == decision_ref`.
   - **Refused bundle:** Confirms signed `reject` verdict and `gate_blocked` in `trace.json` with **no `execution.json`**.
6. **Bytes sent = bytes reviewed:** `execution.sent_request_hash` equals the signed `request_hash` (the paid tool refuses to send anything else).

`--tamper-test` adds five tests: altered mandate, altered proposal, replayed `transaction_id`, a request body swapped after review (refused, nothing charged), and a crash between the merchant charge and settlement (`reconcile()` settles the charged reservation, voids the uncharged one, and neither can pay again).

### Re-run it yourself under Google ADK

```bash
python -m venv .venv && .venv/bin/pip install google-adk litellm
export INVINO_API_KEY=...   # Bearer for /review (or use the x402 flow)
export GOOGLE_API_KEY=...   # Gemini (default in our runs: --model gemini-3.5-flash-lite); or OPENAI_API_KEY with --model openai/gpt-4o-mini
.venv/bin/python run_adk_demo.py --scenario approved --out runs/my_approved
.venv/bin/python run_adk_demo.py --scenario rejected --out runs/my_rejected
python3 check_bundle.py runs/my_approved --tamper-test
```

---

## Wiring Into a Google ADK Agent (Cloud Run / IAM Pattern)

`adk_ap2_gate.py` exposes a drop-in Google ADK `before_tool_callback`:

```python
import os
from google.adk.agents import LlmAgent
from adk_ap2_gate import make_ap2_before_tool_callback, make_gated_paid_tool

agent = LlmAgent(
    name="procurement_agent",
    model="gemini-3.5-flash-lite",
    tools=[make_gated_paid_tool(ledger_db=..., merchant_db=..., bundle_dir="runs/live_run")],
    before_tool_callback=make_ap2_before_tool_callback(
        mandate=payment_mandate,  # Google AP2 PaymentMandate (mandate.payment.1)
        review_url="https://api.babyblueviper.com/review",
        bearer_token=os.environ["INVINO_API_KEY"],
        bundle_dir="runs/live_run",
        gated_tools={"cloud_run_paid_api_call"},
    ),
)
```

**Why `before_tool_callback` + Cloud Run / IAM enforcement?**
- In ADK, returning a `dict` from `before_tool_callback` short-circuits the tool call **before** any outbound HTTP request or settlement fires.
- When approved, the callback only **reserves** (atomic single-use row) and injects `decision_ref`; ADK then runs the tool from `make_gated_paid_tool()`, which pays only through `execute_reserved()`: a reservation for that `decision_ref` must exist, and the body it sends must hash to the reviewed `request_hash`. The merchant call carries `Idempotency-Key = decision_ref`, so a retry cannot charge twice; after a crash, `reconcile()` looks the key up at the merchant (charged -> settled, otherwise -> void, never re-executed).
- Verdict policy: `approve` and `approve_with_concerns` may proceed, `reject` halts (set `allow_with_concerns=False` to require a clean `approve`). At reservation the callback re-checks the mandate window with its own clock and refuses a verdict older than 300 s.

---

## Honest Current Limits (Explicitly Scoped)

This prototype demonstrates the **AP2 mandate -> independent signed verdict -> ADK gate -> offline bundle** seam. It does **not** by itself prove:

1. **User/issuer signature on the AP2 SD-JWT mandate:** `mandate.json` here uses the exact `google-agentic-commerce/AP2` `PaymentMandate` (`mandate.payment.1`) payload schema; production deployments must also verify the issuer/user SD-JWT signature over the mandate before passing it into the gate.
2. **Downstream Cloud Run / payment rail enforcement:** In this reference prototype, `execution.json` records a simulated Cloud Run 200 stub. Enforcing non-bypass in production requires the downstream Cloud Run gateway / IAM policy (or on-chain contract, as in our live Base EIP-3009 nonce runs in `../payment-receipt/seller-runs/`) to verify `X-InVino-Decision-Ref` and refuse unverified calls.
3. **Response attribution:** Proving that a remote merchant signed the returned response bytes requires a merchant-signed delivery receipt (separate leg).

4. **The AP2 mandate does not bind the API request.** The issuer-signed `PaymentMandate` fixes payee, amount, currency, instrument and validity, not which request is bought; here the request is bound by our signed verdict (`request_hash` + the reviewed body), not by the mandate issuer.
5. **Open concerns from the final signed verdict (approve_with_concerns, 0.87), not yet addressed:** the transport layer does not freeze the reviewed method/URL/TLS host/redirect policy beyond the body hash; single-use holds only within one SQLite file (a fresh filesystem or a second replica would not see prior reservations: production needs shared transactional storage); and `reconcile()` treats "no record at the merchant" as not charged, which is only safe when the merchant lookup is authoritative (an unavailable or eventually-consistent lookup must stay unknown, not void).

---

## Links
- Live x402 Base runs (completed experiments, on-chain `--rpc` verifiable): [`examples/payment-receipt/seller-runs/`](../payment-receipt/seller-runs/)
- Public governance signing key: [`keys/governance-pubkey.json`](../../keys/governance-pubkey.json)
- Public verification ledger: [invinoveritas.dev/ledger](https://invinoveritas.dev/ledger)
