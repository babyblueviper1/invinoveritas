"""Run the D3 candidate cases against an ERC-8373 cutoff_enforce.py: python3 run.py <path to assets/erc-8373>. Prints what the
current rule gives under v1 and v2 and whether it matches the recorded 'current_rule_gives' (candidates are NOT frozen expectations)."""
import json, os, sys
sys.path.insert(0, sys.argv[1]); import cutoff_enforce as ce
d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "genesis-after-cutoff.candidates.json"))); bad = 0
for c in d["cases"]:
    for prof in d["profiles_checked"]:
        r = ce.decide(c["bindings"], c["consumer_cutoff"], c["artifact"], prof)
        ok = r["decision"] == c["current_rule_gives"]["decision"] and r["rule"] == c["current_rule_gives"]["rule"]; bad += not ok
        print(f"{'OK ' if ok else 'DIFF'} {prof:18s} t={c['artifact']['anchor_time']} {r['decision']:6s} {r['rule']:32s} {c['name']}")
print(f"{len(d['cases']) * len(d['profiles_checked']) - bad}/{len(d['cases']) * len(d['profiles_checked'])} match the current rule"); sys.exit(1 if bad else 0)
