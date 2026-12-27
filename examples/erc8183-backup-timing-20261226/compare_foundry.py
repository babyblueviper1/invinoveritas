"""Outcomes of ThoughtProof's Foundry run (TP8183-B01T-Foundry-01) read from its raw step records and compared with check.py.

Nothing of theirs is executed; their outcome table and comparison files are not used. An outcome here is the step at which the
job's on-chain status leaves Submitted, plus who holds the 100 test units at the end.
Run: python3 -I compare_foundry.py <unpacked review-v2 folder>
"""
import importlib.util, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("check", os.path.join(HERE, "check.py")); check = importlib.util.module_from_spec(spec); spec.loader.exec_module(check)
POLICY = {"immediate": "immediate", "window": "cutoff", "untilSettlement": "until"}
ENDS = {3: ("C", [0, 100, 0]), 4: ("R", [100, 0, 0]), 5: ("F", [100, 0, 0])}      # status -> letter, balances of client, provider, escrow
TABLE = {name: (ev, dict(zip(("immediate", "cutoff", "until"), want))) for t in (check.PUBLISHED, check.ADDED) for name, ev, want in check.rows(t)}


def read(path):
    lines = [json.loads(x) for x in open(path)]
    steps = [x for x in lines if x["record"] == "step"]
    end, status, events = "OPEN", 2, []
    for s in steps:
        assert s["timestamp"] == lines[0]["t0"] + s["tick"], "tick and block time disagree"
        if s["event"] in ("YES", "NO", "SETTLE"):
            events.append((s["event"][0], s["tick"]))
        if s.get("afterStatus") is not None:
            assert s["beforeStatus"] == status, "status changed between steps"
            if s["afterStatus"] != status:
                assert end == "OPEN", "two endings"
                letter, money = ENDS[s["afterStatus"]]
                assert s["afterBalances"] == money, "units not where the status says"
                end, status = letter + str(s["tick"]), s["afterStatus"]
    if end == "OPEN":
        assert steps[-1]["afterBalances"] == [0, 0, 100], "open job without its escrow"
    return lines[0]["id"], events, end


bad = 0
for run in ("run-1", "run-2"):
    raw = os.path.join(sys.argv[1], run, "raw")
    jobs = {i: (e, o) for i, e, o in (read(os.path.join(raw, f)) for f in sorted(os.listdir(raw)) if f.startswith("job_"))}
    base = {i: v for i, v in jobs.items() if i.startswith("baseline/")}
    ok = 0
    for i, (events, end) in base.items():
        _, case, pol = i.split("/")
        want = TABLE[case][1][POLICY[pol]]
        ok += events == TABLE[case][0] and end == want == check.outcome(events, POLICY[pol])
    changed = ["%s %s, baseline %s" % (i, o, base["baseline/" + i.split("/", 1)[1]][1]) for i, (_, o) in jobs.items() if i.startswith("no_guard/") and o != base["baseline/" + i.split("/", 1)[1]][1]]
    print("%s: %d jobs, baseline %d of %d as expected; changed without the deadline check: %s" % (run, len(jobs), ok, len(base), "; ".join(changed)))
    bad += ok != 54 or len(base) != 54
raise SystemExit(1 if bad else 0)
