"""Ledger #265 recompute (2026-11-29): an adapter prints a WRONG result and exits 0. usage: git clone https://github.com/trustless-ai/recompute-kit; cd recompute-kit; git checkout 1a37bca (pre-fix) -> PYTHONPATH=tools python3 ledger_265_r1.py  (expect wrong_result_exit0 ok=True = the false pass); git checkout 3c39239 (fix) -> PYTHONPATH=tools python3 ledger_265_r1.py reporter (expect ok=False)."""
import json, pathlib, shlex, sys, tempfile
import run_conformance as runner
contract = sys.argv[1] if len(sys.argv) > 1 else None
V = [{"name": "a", "expected": 1}, {"name": "b", "expected": {"x": [1, 2]}}]
for label, out in (("positive_control", {"a": 1, "b": {"x": [1, 2]}}), ("wrong_result_exit0", {"a": 2, "b": {"x": [9]}})):
    with tempfile.TemporaryDirectory() as t:
        d = pathlib.Path(t) / label; d.mkdir()
        (d / "adapter.py").write_text(f"import sys\nsys.stdin.read()\nsys.stdout.write({json.dumps(out)!r})\nraise SystemExit(0)\n")
        (d / "vectors.json").write_text(json.dumps({"vectors": V}))
        ad = {"kind": "stdio", "cmd": " ".join(shlex.quote(p) for p in (sys.executable, str(d / "adapter.py")))}
        if contract: ad["contract"] = contract
        (d / "suite.json").write_text(json.dumps({"vectors": {"path": "vectors.json"}, "adapter": ad}))
        rs = runner.run_suite(d)
        print(label, "ok=" + str(all(r.ok for r in rs)), "|", "; ".join(str(getattr(r, "detail", ""))[:100] for r in rs))
