"""run_cases.py -- runs check_payment.py on every case in this folder with NO network: --replay <case>/rpc.json answers every RPC read and
--offline turns off the verdict lookup. Each case: tx.txt, rpc.json (recorded answers), verdict.json / args.json when the case has them,
expected.json {settled, reviewed}. Prints one line per case and the count; exit 0 only when every case matches.
usage: python3 run_cases.py [path/to/check_payment.py]"""
import json, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "check_payment.py")
bad = 0; cases = json.load(open(os.path.join(HERE, "cases.json")))["cases"]
for name in cases:
    d = os.path.join(HERE, name); exp = json.load(open(os.path.join(d, "expected.json")))
    cmd = [sys.executable, "-I", CHECK, "--tx", open(os.path.join(d, "tx.txt")).read().strip(), "--replay", os.path.join(d, "rpc.json"), "--offline"]
    for f, flag in (("verdict.json", "--verdict"), ("args.json", "--args")):
        if os.path.exists(os.path.join(d, f)): cmd += [flag, os.path.join(d, f)]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    got = {k: (re.search(rf"^{k.upper()}\s+(NOT REVIEWED|VERIFIED|UNSCOPED|INVALID|UNVERIFIABLE)", out, re.M) or [None, None])[1] for k in ("settled", "reviewed")}
    ok = got["settled"] == exp["settled"] and got["reviewed"] == exp["reviewed"]; bad += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name:<40} settled {got['settled']}  reviewed {got['reviewed']}" + ("" if ok else f"   (expected {exp['settled']} / {exp['reviewed']})"))
print(f"{len(cases) - bad}/{len(cases)} cases as expected"); sys.exit(1 if bad else 0)
