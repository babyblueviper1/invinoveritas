#!/usr/bin/env python3
"""reader.py -- what can an outside reader say about an ERC-8183 job from the evidence at hand? Standard library only.

  python3 reader.py              # runs cases.json, then every recorded history (316) with every set of evidence
  python3 reader.py --write      # rebuilds cases.json and table.md

read(evidence) answers three questions, or says "undetermined":
  accepted   was an authorized vote accepted for the decision that stood at the end?     yes / no
  vote       what was the state of that vote when the job ended?                          in_force / conflicted / none
  ending     which terminal transition did the core make?                                completed / rejected / expired
"inconsistent" means the parts contradict each other under those rules: something in the evidence, or the evaluator, is not what it claims to be.
Evidence, each part optional (None = not available, which is not the same as empty):
  logs       the evaluator's complete, ordered event log
  votes      True if that evaluator emits VoteAccepted (without it, a missing acceptance shows nothing)
  balances   [client, provider, escrow] after the job ended
  terminal   the core's terminal event for this job: completed / rejected / expired
The rules assume the pinned evaluator (Review.sol, see README) is what runs at the address and that the log is complete.
"""
import gzip, hashlib, itertools, json, sys
from pathlib import Path

HERE = Path(__file__).parent
Q = ("accepted", "vote", "ending"); U = "undetermined"
OPENED, APPOINTED, CONFLICT, ACCEPTED = "VersionOpened", "ActorAppointed", "Conflict", "VoteAccepted"


def read(e):
    logs, end, bal = e.get("logs"), e.get("terminal"), e.get("balances")
    acc = ans = conflicted = None                              # None = not known
    if logs is not None:
        scope = next((x["child"] for x in reversed(logs) if x["event"] == OPENED), None)
        mine = [x for x in logs if x["event"] in (CONFLICT, ACCEPTED) and (scope is None or x["scope"] == scope)]
        conflicted = any(x["event"] == CONFLICT for x in mine)
        votes = [x for x in mine if x["event"] == ACCEPTED]
        if votes: acc, ans = True, votes[0]["answer"]
        elif conflicted: acc = True                            # a conflict needs an accepted vote before it
        elif e.get("votes"): acc = False
        elif scope and not any(x["event"] == APPOINTED and x["scope"] == scope for x in logs): acc = False      # nobody could vote
    # the core completes or rejects only when the evaluator settles, and that needs a vote in force
    could = {"expired"} | ({"completed"} if acc is not False and not conflicted and ans is not False else set()) \
                        | ({"rejected"} if acc is not False and not conflicted and ans is not True else set())
    if end is not None: could &= {end}
    if bal is not None: could &= {"completed"} if bal[1] else {"rejected", "expired"} if bal[0] else set()
    if not could: return dict.fromkeys(Q, "inconsistent")
    if could <= {"completed", "rejected"}: acc, conflicted = True, False
    return {"accepted": U if acc is None else "yes" if acc else "no",
            "vote": "none" if acc is False else "conflicted" if conflicted else "in_force" if acc and conflicted is False else U,
            "ending": could.pop() if len(could) == 1 else U}


# ---- the recorded histories (Pavlo Tvardovskyi's frozen files, inputs/)
PINS = {"evm.json": "b7f340febad9aea9a39cd46c989d90984b754c31953db11037f3ba218cc8b17a", "orders.json": "6e872d43261a3b66f0c2903c215756be68e7cec4f1a9bafb8e606efa0f3258fb",
        "logs.json.gz": "86b7bb296d0ee0f71ab5026718b6a191ff6995f9049a73a40a59cadd11c10de0"}
TOPIC = {"0x3ac6bbab9dcbf72fe9811542635d49a34d7f8e76c9e1c12f0680494513f02c13": ACCEPTED, "0x3d87c4187abacaed9dc096cf6b8c4e130a46e375f7ee3951fa10231166617f42": CONFLICT,      # keccak256 of the event signatures in Review.sol
         "0xb21b5c0fc6a831f102cc51c4d488fac0175fb12934ede11bb40537eac4449406": APPOINTED, "0xfe67f63b3263b72354306b261a95283ca12758892dd0727e292205e2f52c39aa": OPENED,
         "0xa9af5f6fea9d4637f344169a753bc3658ff62ad1b1ed8d721ad2a9565a7a581d": "Consent"}
ENDING = {"C": "completed", "R": "rejected", "F": "expired"}


def event(x):
    t = x["topics"]; n = TOPIC[t[0]]; o = {"event": n, "at": [int(x[k], 16) for k in ("blockNumber", "transactionIndex", "logIndex")]}
    if n == OPENED: o.update(parent=t[1], child=t[2])
    elif n == "Consent": o.update(subject=t[1], principal=t[2], participants=int(x["data"], 16))
    else: o.update(scope=t[1], reviewer=t[2])
    if n == ACCEPTED: o["answer"] = bool(int(x["data"], 16))
    return o


def histories():
    for f, h in PINS.items(): assert hashlib.sha256((HERE / "inputs" / f).read_bytes()).hexdigest() == h, f
    calls = {**json.loads((HERE / "inputs/evm.json").read_text()), **json.loads((HERE / "inputs/orders.json").read_text())}
    sets = json.loads(gzip.decompress((HERE / "inputs/logs.json.gz").read_bytes())); H = {}
    for policy, group in itertools.product(("window", "untilSettlement"), ("allow", "replace")):      # may the first evaluator be appointed again?
        s = sets[f"instrumented/{policy}/{group}"]
        for n, r in s["records"].items():
            if f"{n}/{policy}" not in calls: continue       # X1-X3 have logs and no call record
            last = calls[f"{n}/{policy}"][-1]                  # [tick, call, result, actor, acceptedAt, oldConflict, revisedConflict, status, client, provider, escrow]
            revised = any(c[2] == "ADMIT" for c in calls[f"{n}/{policy}"])
            acc, conf = last[4] > 0, last[6 if revised else 5] > 0
            truth = {"accepted": "yes" if acc else "no", "vote": "none" if not acc else "conflicted" if conf else "in_force", "ending": ENDING[r["outcome"][0]]}
            assert last[8:] == r["balances"]
            H[policy, n] = ({"logs": [event(x) for x in r["logs"]], "balances": r["balances"], "terminal": truth["ending"], "rule": group}, truth)
    return H


def view(full, keep):
    """The same history with only some of the evidence. Without VoteAccepted the later log positions move up, as if it was never emitted."""
    v = {"logs": None, "votes": False, "balances": full["balances"] if "balances" in keep else None, "terminal": full["terminal"] if "terminal" in keep else None}
    if "log" in keep or "log+votes" in keep:
        v["votes"] = "log+votes" in keep; out, gone = [], {}
        for x in full["logs"]:
            b = x["at"][0]
            if x["event"] == ACCEPTED and not v["votes"]: gone[b] = gone.get(b, 0) + 1; continue
            out.append({**x, "at": [b, x["at"][1], x["at"][2] - gone.get(b, 0)]})
        v["logs"] = out
    return v


VIEWS = [k for l in ((), ("log",), ("log+votes",)) for k in (l, l + ("balances",), l + ("terminal",), l + ("balances", "terminal")) if k]


def study(H):
    """For every set of evidence: is the reader ever wrong, and does each "undetermined" have a twin that looks the same and has another answer?"""
    rows, twins = [], {}
    for keep in VIEWS:
        groups = {}
        for (p, n), (full, truth) in H.items(): groups.setdefault((p, full["rule"], json.dumps(view(full, keep), sort_keys=True)), []).append((n, truth))
        got = {}
        for (p, _, _), g in groups.items():
            a = read(view(H[p, g[0][0]][0], keep))
            for q in Q:
                c = got.setdefault((p, q), {"answered": 0, "wrong": 0, "undetermined": 0, "without_twin": 0})
                for n, t in g:
                    if a[q] == U:
                        c["undetermined"] += 1; other = next((m for m, u in g if u[q] != t[q]), None)
                        if other: twins[p, n, keep, q] = other
                        else: c["without_twin"] += 1
                    else: c["answered"] += 1; c["wrong"] += a[q] != t[q]
        rows.append((keep, got))
    return rows, twins


CONTROLS = ("H17", "H18", "H32", "H33", "H5", "H14", "H4", "H13")


def build(H, twins):
    out = []
    for p in ("untilSettlement", "window"):
        for n in CONTROLS:
            for keep in VIEWS:
                a = read(view(H[p, n][0], keep))
                out.append({"name": f"{n}/{p}/{'+'.join(keep)}", "evidence": view(H[p, n][0], keep), "expect": a, "same_evidence_other_answer": {q: twins[p, n, keep, q] for q in Q if (p, n, keep, q) in twins}})
    X = lambda name, why, base, **f: out.append({"name": "contradiction/" + name, "why": why, "evidence": {**view(H[base][0], VIEWS[-1]), **f}, "expect": dict.fromkeys(Q, "inconsistent")})
    u = "untilSettlement"
    X("paid_without_a_vote", "H18: no vote was accepted for the revision, and the core says completed", (u, "H18"), terminal="completed", balances=[0, 100, 0])
    X("paid_after_a_conflict", "H33: the vote was voided by a conflict before settlement, and the core says completed", (u, "H33"), terminal="completed", balances=[0, 100, 0])
    X("paid_on_a_no", "H5: the accepted vote was a No, and the core says completed", (u, "H5"), terminal="completed", balances=[0, 100, 0])
    X("rejected_on_a_yes", "H4: the accepted vote was a Yes, and the core says rejected", (u, "H4"), terminal="rejected", balances=[100, 0, 0])
    X("balances_disagree", "H4: the core says completed, and the client holds the money", (u, "H4"), balances=[100, 0, 0])
    return out


if __name__ == "__main__":
    H = histories(); rows, twins = study(H); bad = 0
    lines = ["| Evidence | accepted | vote | ending |", "|---|---|---|---|"]
    for keep, got in rows:
        cell = []
        for q in Q:
            t = {k: sum(got[p, q][k] for p in ("window", "untilSettlement")) for k in ("answered", "wrong", "undetermined", "without_twin")}; bad += t["wrong"]
            cell.append(f"{t['answered']}" + (f" (WRONG {t['wrong']})" if t["wrong"] else "") + (f", {t['without_twin']} without a twin" if t["without_twin"] else ""))
        lines.append("| " + " + ".join(keep) + " | " + " | ".join(cell) + " |")
    if "--write" in sys.argv:
        (HERE / "cases.json").write_text(json.dumps({"about": "Reader cases for ERC-8183 jobs: the same history with more or less evidence. Histories by Pavlo Tvardovskyi (CC0), see README. The contradiction/ cases are recorded histories with one or two parts altered by us.", "cases": build(H, twins)}, indent=1) + "\n"); (HERE / "table.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if (HERE / "cases.json").exists():
        C = json.loads((HERE / "cases.json").read_text())["cases"]; f = [c["name"] for c in C if read(c["evidence"]) != c["expect"]]; bad += len(f); print(len(C), "cases,", len(f), "failed", f[:5])
    print(len(H), "histories x", len(VIEWS), "sets of evidence,", "no wrong answer" if not bad else f"{bad} WRONG"); sys.exit(bool(bad))
