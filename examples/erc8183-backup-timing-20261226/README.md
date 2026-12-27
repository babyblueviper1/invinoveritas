# ERC-8183 backup evaluator timing: independent check of 15 traces

ThoughtProof published 15 timing traces for a backup evaluator under three settlement policies ([post](https://ethereum-magicians.org/t/27902/517), [package TP8183-B01T v0.2](https://github.com/ThoughtProof/erc8183-reference/tree/cbb7f5e49bc70cbdf6e8a57a187c333aed07846c/TP8183-B01T-v0.2), ZIP SHA-256 `1659c3695ecf6e64a4925965154ddcb923ff7291246b4abf6e35aab27f674291`).

`check.py` works out the outcomes from the rules in the post. Their code was read afterwards and not run.

```
python3 -I check.py
```

- All 45 outcomes match the published table.
- Two rules in their README are not exercised by any trace. An implementation that accepts the first backup verdict after its deadline, or lets a third verdict undo a conflict, still gets all 45 right.
- G1 and G2 cover them. G3 is ThoughtProof's ([post 519](https://ethereum-magicians.org/t/27902/519)): it catches a third verdict that restarts the five-tick wait, which G1 and G2 miss when only the final outcome is compared. Letters as in the post:

| ID | Events | Immediate | Cutoff | Until settlement |
|---|---|---|---|---|
| G1 | Y91 → S97 | F101 | F101 | F101 |
| G2 | Y90 → N94 → Y95 → S97 | C90 | F101 | F101 |
| G3 | Y85 → N89 → Y90 → S97 | C85 | F101 | F101 |
| G4 | N90 → S100 | R90 | F101 | F101 |

- G4 (added 2026-12-27): E4 is the only published trace that settles at the deadline, and its verdict is Yes. An implementation that checks the deadline only before `complete()` and not before `reject()` passes the 15 traces and G1 to G3. The client gets the units back either way; the job ends Rejected instead of Expired.

## Foundry run, 2026-12-27

ThoughtProof ran the 15 traces and G1 to G3 through contracts ([post 524](https://ethereum-magicians.org/t/27902/524)). `compare_foundry.py` reads each outcome from the raw step records of their review ZIP (SHA-256 `95f42bc2ad8a6316a0ecd5af61477b6eccb45f7249c2ccac114c24d66b233f3d`) and compares it with `check.py`:

```
python3 -I compare_foundry.py <unpacked review-v2 folder>
```

- 54 of 54 operations and ticks match, in both recorded runs. In all 111 jobs the 100 test units end with the party the job status names.
- With the deadline check removed, only E4 under the two waiting policies changes: C100 instead of F101.
- The full archive's `ACPCore.sol` is byte-identical to commit `cfd801d93d3f83d197ad4e8105709dcf03d92fb4` of their repository.

Not evaluated: the 12 admission checks, the step history in `results.json`, and signatures. Their contracts were read, not compiled or run: the comparison relies on the records they published.

## Conflict finality (G5, G6), 2026-12-27

ThoughtProof added four traces in which one backup evaluator contradicts itself and then repeats the second verdict ([post 528](https://ethereum-magicians.org/t/27902/528)): G5 `Y85 N89 N90 S97`, G6 `N85 Y89 Y90 S97`, and the longer K4 and K5. `compare_conflict_finality.py` reads each outcome from the raw step records of their ZIP (SHA-256 `e9d144f30c7faa01753043cccef6d12326ef7fff932f92f3f93c76471a921f13`):

```
python3 -I compare_conflict_finality.py <unpacked TP8183-B01T-Foundry-03-G5-G6-Review folder>
```

- All 72 baseline jobs match `check.py` in both recorded runs, and the 432 outcomes are the same in both runs.
- Five altered evaluators: G5 and G6 together notice all five. G5 alone misses the one that restores only a Yes, G6 alone the one that restores only a No.
- "Latest verdict wins" and "most messages win" give the same outcome on G2, G5 and G6. Only K4 and K5 tell them apart.

Same limits as above: records read, contracts not compiled or run.
