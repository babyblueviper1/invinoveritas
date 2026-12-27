"""Independent check of ThoughtProof's ERC-8183 backup evaluator timing vectors (TP8183-B01T v0.2).

Written from the rules in the post, not from their code: https://ethereum-magicians.org/t/27902/517
Python 3.8+, standard library only. Run: python3 -I check.py
"""
WAIT = 5            # ticks between the first backup verdict and the first tick at which settlement is possible
ACTIVE_FROM = 79    # a verified primary conflict activates the backup
DUE = 90            # the first backup verdict is due by this tick, inclusive
SETTLE_BY = 100     # settleBy = expiredAt; completion and rejection need a tick strictly before it
CLAIM = 101         # an open job is refunded here

# id | events | immediate | cutoff | until settlement      (Y, N: backup verdicts, S: settlement attempt)
PUBLISHED = """
A1 | Y90 S97 | C90 | C97 | C97
B1 | Y90 N94 S97 | C90 | F101 | F101
B2 | N90 Y94 S97 | R90 | F101 | F101
C1 | S97 | F101 | F101 | F101
D1 | Y90 N95 S97 | C90 | C97 | F101
D2 | Y90 N96 S97 | C90 | C97 | F101
D3 | Y90 N97 S97 | C90 | C97 | F101
D4 | Y90 S97 N97 | C90 | C97 | C97
E1 | Y90 Y94 S95 | C90 | C95 | C95
E2 | N90 S97 | R90 | R97 | R97
E3 | Y90 S94 S95 | C90 | C95 | C95
E4 | Y90 S100 | C90 | F101 | F101
E5 | N90 N94 S95 | R90 | R95 | R95
F1 | Y90 N95 S95 | C90 | C95 | F101
F2 | Y90 S95 N95 | C90 | C95 | C95
"""
# G1 and G2 are ours: each covers a rule in their README that none of the 15 traces exercises. G3 is ThoughtProof's (post 519):
# it catches a third verdict that restarts the wait, which G1 and G2 let through when only the final outcome is compared.
# G4 is ours: E4 is the only trace that settles at the deadline, and its verdict is Yes. G4 is the same with No.
ADDED = """
G1 | Y91 S97 | F101 | F101 | F101
G2 | Y90 N94 Y95 S97 | C90 | F101 | F101
G3 | Y85 N89 Y90 S97 | C85 | F101 | F101
G4 | N90 S100 | R90 | F101 | F101
"""


def outcome(events, policy, due=DUE, void_is_final=True, restart=False, late_reject=False):
    """due, void_is_final, restart and late_reject exist only so that main() can break one rule at a time."""
    first = None
    void = False
    for kind, t in events:
        if kind in "YN":
            if first is None:
                if ACTIVE_FROM <= t <= due:
                    first = (kind, t)
                    if policy == "immediate" and t < SETTLE_BY:
                        return ("C" if kind == "Y" else "R") + str(t)
            elif kind != first[0]:
                if policy == "until" or (policy == "cutoff" and t < first[1] + WAIT):
                    void = True
            elif void and restart:
                first, void = (kind, t), False
            elif void and not void_is_final:
                void = False
        elif first and not void and first[1] + WAIT <= t and (t < SETTLE_BY or late_reject and first[0] == "N"):
            return ("C" if first[0] == "Y" else "R") + str(t)
    return "F" + str(CLAIM)


def rows(table):
    for line in table.strip().splitlines():
        name, events, *want = [x.strip() for x in line.split("|")]
        yield name, [(e[0], int(e[1:])) for e in events.split()], want


def wrong(table, **broken):
    """The (row, policy) pairs whose computed outcome differs from the table."""
    return [name + "/" + p for name, ev, want in rows(table)
            for p, w in zip(("immediate", "cutoff", "until"), want) if outcome(ev, p, **broken) != w]


def main():
    bad = wrong(PUBLISHED) + wrong(ADDED)
    print("published: %d of 45 outcomes match" % (45 - len(wrong(PUBLISHED))))
    print("added:     %d of 12 outcomes as expected" % (12 - len(wrong(ADDED))))
    for label, broken in (("late first verdict accepted", {"due": 10**9}), ("third verdict undoes a conflict", {"void_is_final": False}), ("third verdict restarts the wait", {"restart": True}), ("deadline checked only for Yes", {"late_reject": True})):
        a, b = wrong(PUBLISHED, **broken), wrong(ADDED, **broken)
        print("%-33s published rows that notice: %s | added rows that notice: %s" % (label, ", ".join(a) or "none", ", ".join(b) or "none"))
        if a or not b:
            bad.append(label)
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
