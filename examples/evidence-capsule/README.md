# Evidence Capsule vectors: a signed verdict as the evidence behind an ERC-8183 settlement

Two real signed `/review` verdicts that settled ERC-8183 jobs 7 and 8 on Base Sepolia (the run in
[`../erc8183-evaluator-demo`](../erc8183-evaluator-demo)), plus 11 cases that change one thing each. It is meant for testing a
capsule boundary across ERC-8535 (proof outcomes), ERC-8404 (recomputation) and ERC-8183 (settlement).

```
python3 check_capsule.py vectors.json     # standard library + bip340.py, no network
python3 make_vectors.py > vectors.json    # rebuilds the cases from capsule_base.json
```

## The three layers

Each case gets one outcome per layer. A layer runs only when the layers before it are VERIFIED.

| layer | checks | from |
|---|---|---|
| proof | the event id is the NIP-01 hash; the BIP-340 signature verifies; the key is the published verdict key `6786e18a…2fbb7` | the verdict event |
| recompute | `artifact_hash` = sha256(delivered bytes); `decision_ref` = sha256(JCS(signed preimage)); the `action_binding` args hash = sha256(JCS(chain id, contract, jobId, description hash, deliverable)) | the event, the delivered bytes, the job read from the chain |
| settlement | the terminal event's `reason` = `decision_ref`; approve only with `JobCompleted` and reject only with `JobRejected`; the evaluator the event names = the verdict's `agent_id` | the terminal event |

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

## Limits

- **No judgment check.** Whether the verdict was right is a judgment, not a recomputation, and none of these checks shows it. They show that the verdict was given on these bytes, for this job, and that the settlement followed it.
- **Undetermined has no terminal state.** A verdict outside approve/reject (for example "undetermined") comes out UNVERIFIABLE at settlement here, because ERC-8183 has no terminal state for it. It would need a hook that pays out a split fixed in the job terms.
- **Recorded chain fields.** The chain observation is recorded in `capsule_base.json`. `../erc8183-evaluator-demo/check.py` reads the same fields from a public RPC.
- **Separation, not independence.** Client, provider and evaluator are separate accounts, but all three are ours. The token is a test token.
