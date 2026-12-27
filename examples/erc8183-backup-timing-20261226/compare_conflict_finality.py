"""Conflict finality (G5, G6, K4, K5): outcomes read from ThoughtProof's raw step records (TP8183-B01T-Foundry-03) against check.py.

Nothing of theirs is executed. Uses the same reader as compare_foundry.py.
Run: python3 -I compare_conflict_finality.py <unpacked TP8183-B01T-Foundry-03-G5-G6-Review folder>
"""
import os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "compare_foundry.py")).read().split("\nbad = 0\n")[0]
m = types.ModuleType("cf"); m.__file__ = os.path.join(HERE, "compare_foundry.py"); exec(compile(src, m.__file__, "exec"), m.__dict__)
ARMS = ("baseline", "M1", "M2", "M3", "M4", "M5"); CASES = ("G2", "G5", "G6", "K4", "K5"); bad = 0; seen = []
for run in ("run-1", "run-2"):
    out = {}
    for arm in ARMS:
        raw = os.path.join(sys.argv[1], run, arm, "raw")
        for f in sorted(os.listdir(raw)):
            if f.startswith("job_"):
                i, ev, end = m.read(os.path.join(raw, f)); _, case, pol = i.split("/"); out[arm, case, m.POLICY[pol]] = (ev, end)
    base = {k: v for k, v in out.items() if k[0] == "baseline"}
    diff = [(k, v[1], m.check.outcome(v[0], k[2])) for k, v in base.items() if v[1] != m.check.outcome(v[0], k[2])]
    print("%s: %d jobs; baseline %d, differing from check.py: %s" % (run, len(out), len(base), diff or "none"))
    for arm in ARMS:
        for p in ("cutoff", "until"): print("  %-8s %-6s %s" % (arm, p, " ".join("%s %s" % (c, out[arm, c, p][1]) for c in CASES)))
    bad += len(diff); seen.append({k: v[1] for k, v in out.items()})
print("both runs equal:", seen[0] == seen[1]); raise SystemExit(1 if bad or seen[0] != seen[1] else 0)
