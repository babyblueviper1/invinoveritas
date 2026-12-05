# Evidence Capsule vectors: a signed verdict as the evidence behind an ERC-8183 settlement

Two real signed `/review` verdicts that settled ERC-8183 jobs 7 and 8 on Base Sepolia (the run in
[`../erc8183-evaluator-demo`](../erc8183-evaluator-demo)), plus 19 cases that change one thing each. It is meant for testing a
capsule boundary across ERC-8535 (proof outcomes), ERC-8404 (recomputation) and ERC-8183 (settlement).

```
python3 check_capsule.py vectors.json     # standard library + bip340.py, no network
python3 check_capsule.py --rpc [URL]      # also re-reads every recorded chain field of jobs 7 and 8 and compares
python3 build_base.py [URL]               # re-records capsule_base.json from the chain (same observe() as --rpc)
python3 make_vectors.py > vectors.json    # rebuilds the cases from capsule_base.json
```

## The three layers

Each case gets one outcome per layer. A layer runs only when the layers before it are VERIFIED.

| layer | checks | from |
|---|---|---|
| proof | the event id is the NIP-01 hash; the BIP-340 signature verifies; the key is the published verdict key `6786e18a…2fbb7` | the verdict event |
| recompute | `artifact_hash` = sha256(delivered bytes); `decision_ref` = sha256(JCS(signed preimage)); the `action_binding` args hash = sha256(JCS(chain id, contract, jobId, description hash, deliverable)) | the event, the delivered bytes, the job read from the chain |
| settlement | the terminal event's `reason` = `decision_ref`; approve only with `JobCompleted` and reject only with `JobRejected`; the evaluator the event names = the job's evaluator = the verdict's `agent_id`; approve pays `PaymentReleased` to the job's provider, reject `Refunded` to the job's client, for the funded amount, with a token `Transfer` from the jobs contract to that party in the same transaction | the terminal transaction, the job's creation and funding |
| observation (`--rpc`) | every recorded chain field (parties, funding, terminal event, payment, binding args) equals what the chain returns | an RPC |

The outcomes are:
- **VERIFIED**
- **INVALID**: the bytes presented do not verify. That is evidence against these bytes, not proof that the claim is false.
- **UNVERIFIABLE**: the check was attempted and could not be completed, because something it needs is missing (the delivered bytes, the signature, the job's on-chain fields, a terminal event).

## Cases

| case | what changed | expected |
|---|---|---|
| job7_approve_completed | nothing (approve, provider paid) | all VERIFIED |
| job8_reject_refunded | nothing (reject, client refunded) | all VERIFIED |
| tampered_deliverable | one byte of the work | recompute INVALID |
| missing_deliverable | the work withheld | recompute UNVERIFIABLE |
| verdict_edited_after_signing | reject → approve, same signature | proof INVALID |
| resigned_by_other_key | the edit re-signed with a valid, unpublished key | proof INVALID |
| missing_signature | sig removed | proof UNVERIFIABLE |
| job7_verdict_on_job8 | a real approve replayed onto another job | recompute INVALID |
| job_not_observed | the job's chain fields not read | recompute UNVERIFIABLE |
| reject_verdict_settled_as_complete | a reject's `decision_ref` passed to `complete()` | settlement INVALID |
| settled_without_this_verdict | the job settled with a different reason | settlement INVALID |
| settled_by_other_evaluator | another evaluator named in the terminal event | settlement INVALID |
| not_yet_settled | no terminal event yet | settlement UNVERIFIABLE |
| approve_paid_to_client | `PaymentReleased` names the client | settlement INVALID |
| reject_refunded_to_provider | `Refunded` names the provider | settlement INVALID |
| approve_with_refund_event | `JobCompleted` followed by `Refunded` | settlement INVALID |
| partial_payment | less than the funded amount | settlement INVALID |
| event_without_transfer | payment event, no token `Transfer` | settlement INVALID |
| transfer_of_other_token | a different token moved | settlement INVALID |
| no_payment_observed | payment not read | settlement UNVERIFIABLE |
| job_names_other_evaluator | the job was created with another evaluator | settlement INVALID |

The eight payment cases follow Pavlo Tvardovskyi's independent review of the first version (2026-12-05). He showed that changing or
removing the recorded payment left settlement VERIFIED.

## Limits

- **No judgment check.** Whether the verdict was right is a judgment, not a recomputation, and none of these checks shows it. They show that the verdict was given on these bytes, for this job, and that the settlement followed it.
- **Undetermined has no terminal state.** A verdict outside approve/reject (for example "undetermined") comes out UNVERIFIABLE at settlement here, because ERC-8183 has no terminal state for it. It would need a hook that pays out a split fixed in the job terms.
- **Recorded chain fields.** Offline, the chain observation is RECORDED, not authenticated. A case is only as true as `capsule_base.json`. `--rpc` re-reads every field and reports `observation=VERIFIED/INVALID/UNVERIFIABLE`, trusting the RPC.
- **Authorization is the evaluator's, not the contract's.** The reference ERC-8183 contract accepts any `reason` from the evaluator. Pavlo's read-only `eth_call` controls show that `complete()` succeeds with a reject verdict's `decision_ref`, or with an unrelated reason. These checks catch that afterwards (settlement INVALID), but nothing on chain prevents it. That needs an evaluator contract that checks the verdict before it calls `complete()`/`reject()`.
- **Separation, not independence.** Client, provider and evaluator are separate accounts, but all three are ours. The token is a test token.
