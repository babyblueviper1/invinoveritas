# ERC-8183: which evidence answers which question?

A job has ended and the money has moved. An outside reader wants to know:

1. **accepted**: was an authorized vote accepted for the decision that stood at the end?
2. **vote**: was that vote still in force when the job ended, or had a conflict voided it?
3. **ending**: did the core complete, reject or expire the job?

`reader.py` answers from whatever evidence it is given, or says `undetermined`. We ran it on 316 recorded histories with 11 sets of evidence each.

```
python3 reader.py     # cases.json (181 cases) and all recorded histories, standard library only, no network
```

## Result

Histories answered, out of 316. No answer was wrong.

| Evidence | accepted | vote | ending |
|---|---|---|---|
| final balances | 33 | 33 | 33 |
| the core's terminal event | 35 | 35 | 316 |
| evaluator log without `VoteAccepted` | 233 | 233 | 233 |
| that log, balances and terminal event | 268 | 268 | 316 |
| evaluator log with `VoteAccepted` | 316 | 316 | 277 |
| that log and balances | 316 | 316 | 312 |
| **that log and the terminal event** | **316** | **316** | **316** |

- **Two pieces are enough: the evaluator's log with `VoteAccepted`, and the core's terminal event.** Balances add nothing to them.
- **Neither replaces the other.** Without `VoteAccepted`, 48 histories stay open on the first two questions, even with everything else. Without the terminal event, 4 stay open on the third, even with balances: H5 and H14 under both policies.
- An evaluator that does not emit `VoteAccepted` can still be read when the core completed or rejected the job, because the pinned evaluator settles only on a vote in force. The open cases are expired jobs.

`cases.json` records, for an `undetermined` answer, another recorded history that looks the same with that evidence and has a different answer. Some have none in this set (`table.md` counts them). The reader still says `undetermined`, because nothing in the rules would settle it.

The five `contradiction/` cases are histories we altered, for example a completed job whose accepted vote was a No. The expected answer is `inconsistent`.

## Limits

- The rules are those of one evaluator, [Review.sol](https://github.com/pipavlo82/erc8373-independent-review/blob/c3e2f5d3e02b0a02fc4a6817b232e031918293f6/erc8183-vote-accepted-20261227/study/src/Review.sol). The reader assumes that this code runs at the evaluator's address and that the log is complete. It checks neither.
- "Answered" is measured on these histories. Another corpus can contain cases this one lacks.
- It does not say whether anyone tried to vote or settle and failed. The log does not show that.
- We read the records. We did not run the contracts.

## Sources

The histories and the evaluator are Pavlo Tvardovskyi's (CC0): [terminal evidence study](https://github.com/pipavlo82/erc8373-independent-review/tree/12165059139ba3cadcdef008e590b37bc8afbd02/erc8183-terminal-evidence-20261227), copied unchanged to `inputs/` with their published hashes checked on every run. The three questions and the `VoteAccepted` event come from [ThoughtProof and Pavlo's discussion](https://ethereum-magicians.org/t/erc-8183-agentic-commerce/27902/536). H5/H14 as the only pair per policy with the same log and balances and a different ending is Pavlo's result; this reader reaches it by another route.
