# A separate review service as the ERC-8183 evaluator (Base Sepolia, 2026-12-02)

Two real jobs on the unmodified ERC-8183 reference contract already used as a test case on the ERC-8505 thread
(`0x0Bea95653d2145b326c5B835F9bF3E5cCB705aD1`, Base Sepolia, paid in its open-mint example token T8183). The evaluator is
an account that acts only on a signed verdict from invinoveritas `/review`; the verdict's `decision_ref` is the 32-byte
`reason` the evaluator passes to `complete` or `reject`.

| job | deliverable | verdict | on chain | file |
|---|---|---|---|---|
| 7 | meets the criteria, with the checker's output lines from a pinned commit | approve 0.99 | `JobCompleted` + `PaymentReleased` to the provider | `run.json` |
| 8 | the same report with a wrong root | reject 0.99 | `JobRejected` + `Refunded` to the client | `run.json` |
| 5 | the 12-02 report: right values, says "all 5 verify" with no output | reject 0.94 | `JobRejected` + `Refunded` | `run-2026-12-03-first.json` |
| 6 | wrong root | reject 0.99 | `JobRejected` + `Refunded` | `run-2026-12-03-first.json` |
| 3, 4 | the first run (12-02): verdict not bound to the job | approve / reject | as above | `run-2026-12-02.json` |

**Jobs 7 and 8 bind the verdict to the job it settles** (Zealynx, ERC-8505 thread #29: the 12-02 `decision_ref` covered the
deliverable bytes and the review policy, nothing from the job, so the same approve would pass on any job with the same
deliverable hash). The verdict's `action_binding` is now tool `erc8183.evaluate`, `agent_id` = the evaluator address, and
args `{chain_id, contract, job_id, description_sha256, deliverable}`; their hashes are in the `decision_ref` preimage. The
checker reads each arg back from the chain and recomputes `decision_ref`. Moving job 7's verdict onto job 8 fails it.

**Job 5 was rejected, and job 3 with the same bytes was approved the day before.** The report claimed every leaf proof
verifies without showing any output, and the criteria say to reject unsupported claims; the 12-03 review applied that, the
12-02 review did not. Same model and policy, different verdicts on the same input: a reader should not treat one verdict on
a borderline deliverable as stable. Job 7's report carries the checker's output lines, and was approved.

The acceptance criteria were fixed in the job's `description` at `createJob`, before delivery: the ERC-8466 test vectors'
sha256, their Merkle root, and that every leaf proof verifies. The deliverable on chain is the sha256 of the delivered
bytes (`run.json` carries the bytes).

## Check it without us

```
python3 check.py [run.json]   # public Base Sepolia RPCs; standard library + bip340.py
python3 check.py --rpc <url>  # put your own RPC first (some sepolia.base.org nodes have pruned these blocks;
                              # the checker falls back to publicnode and tenderly on a missing result)
```

For each job it checks that the evaluator's log carries `reason == decision_ref`, that the money moved the way the verdict
said in the same transaction, that the provider's `JobSubmitted` deliverable equals the sha256 of the delivered bytes and
the hash the verdict signed (`artifact_hash`), and that the verdict event's id and BIP-340 signature verify under our
published verdict key, that `decision_ref` recomputes from its signed preimage, and (jobs 5-8) that the verdict's
`action_binding` args equal the chain id, contract, jobId, description hash and deliverable read from the chain.
Since 2026-12-03 it also checks that the signed verdict matches the event the chain emitted (approve only with `JobCompleted`,
reject only with `JobRejected`), and compares `agent_id` with the evaluator the terminal event names rather than the
transaction sender, so a contract evaluator verifies the same way (both raised by Zealynx on ethereum-magicians, ERC-8505 thread).
Giving job 7's completion job 8's reject verdict fails that check (`verdict reject, emitted ['JobCompleted']`). The exact
case raised, a reject verdict as the reason of `complete()` on its own job, was not reproduced on chain.
Changing one character of a deliverable fails the checker.

## What it does not show

- **Independence.** Client, provider and evaluator are three different accounts, and all three are ours. That is
  cryptographic separation, not independence (ERC-8299 Security Considerations; draft-pinto-cbap-1 section 9.10). The
  point of the demo is the shape: an evaluator whose decision is a signed, separately checkable verdict.
- **That the verdict was right.** The verdict checks the deliverable against the stated criteria; the checker shows it was
  given and followed, not that it is correct.
- **ERC-8505 entries.** No `giveFeedback` record was posted: the provider is not an ERC-8004 agent. The logs here are the
  source a writer would rebuild a record from.
- **What the binding does not show.** It ties the verdict to a job id on one contract and chain and to that job's
  description; it does not show the description was the client's real criteria, or that the evaluator could not act
  without a verdict (the contract does not check one).
- Test network and test token; no real money moved.

Runner: `scripts/erc8183_evaluator_demo.py` (invinoveritas repo). Job 3 was resumed after its `submit` (the first run
stopped at the review call); its earlier transactions are listed in `run-2026-12-02.json`.
