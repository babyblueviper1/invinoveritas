#!/usr/bin/env python3
"""Tests for check.py, standard library only: the checker must PASS the recorded files and FAIL each tampered copy.

Each negative control changes one thing in a scratch copy of this directory and names the check that must catch it.
A checker that says yes to everything fails here. Offline only (no --rpc).

usage: python3 test_check.py
"""
import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ["check.py", "bip340.py", "terms.json", "delivered_body.json", "verdict.json", "receipt.json", "trace.json"]


def run_in(d):
    r = subprocess.run([sys.executable, "-I", str(d / "check.py")], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


class CheckPy(unittest.TestCase):
    def scratch(self):
        d = Path(tempfile.mkdtemp(prefix="receipt-check-"))
        self.addCleanup(shutil.rmtree, d, True)
        for f in FILES:
            shutil.copy(HERE / f, d / f)
        return d

    def edit_json(self, d, name, fn):
        p = d / name
        obj = json.loads(p.read_text())
        fn(obj)
        p.write_text(json.dumps(obj))

    def assert_fails(self, d, check_name):
        rc, out = run_in(d)
        self.assertEqual(rc, 1, out)
        self.assertIn("FAIL " + check_name, out)
        self.assertIn("SOME CHECKS FAILED", out)

    def test_recorded_files_pass(self):
        rc, out = run_in(self.scratch())
        self.assertEqual(rc, 0, out)
        self.assertIn("ALL PASS", out)
        self.assertNotIn("FAIL ", out)

    def test_one_byte_of_the_delivered_body(self):
        d = self.scratch()
        b = bytearray((d / "delivered_body.json").read_bytes())
        b[-2] = ord("0") if b[-2] != ord("0") else ord("1")
        (d / "delivered_body.json").write_bytes(bytes(b))
        self.assert_fails(d, "2 output_hash recomputes from delivered_body.json")

    def test_terms_amount_changed(self):
        d = self.scratch()
        self.edit_json(d, "terms.json", lambda t: t["accepted"].__setitem__("amount", str(int(t["accepted"]["amount"]) + 1)))
        self.assert_fails(d, "1 terms_hash recomputes from terms.json")

    def test_authorization_nonce_not_the_decision_ref(self):
        d = self.scratch()

        def f(tr):
            for s in tr:
                if s["step"] == "authorization_signed":
                    n = s["authorization"]["nonce"]
                    s["authorization"]["nonce"] = n[:-1] + ("0" if n[-1] != "0" else "1")
        self.edit_json(d, "trace.json", f)
        self.assert_fails(d, "4 authorization nonce == decision_ref")

    def test_receipt_output_hash_swapped(self):
        d = self.scratch()
        self.edit_json(d, "receipt.json", lambda r: r["response"]["receipt"].__setitem__("output_hash", "sha256:" + "0" * 64))
        # the receipt fields are read from the SIGNED content since 12-04, so an edit to the unsigned copy is caught here
        self.assert_fails(d, "4 unsigned response.receipt equals the signed content, key for key")

    def test_verdict_bound_to_another_resource(self):
        d = self.scratch()
        self.edit_json(d, "verdict.json", lambda v: v["action_binding"]["args"].__setitem__("resource_url", "https://example.com/other"))
        self.assert_fails(d, "3 verdict binds the resource url")

    def test_receipt_event_content_edited(self):
        d = self.scratch()

        def f(r):
            e = r["response"]["event"]
            c = json.loads(e["content"]); c["note"] = "edited"; e["content"] = json.dumps(c)
        self.edit_json(d, "receipt.json", f)
        self.assert_fails(d, "5 receipt event id = sha256(NIP-01 serialization)")

    # 2026-12-04, after the outside read in babyblueviper1/invinoveritas#10: the checks that read signed bytes
    def test_verdict_event_content_edited(self):
        d = self.scratch()

        def f(v):
            c = json.loads(v["proof_event"]["content"]); c["summary_hash"] = "sha256:" + "0" * 64; v["proof_event"]["content"] = json.dumps(c)
        self.edit_json(d, "verdict.json", f)
        self.assert_fails(d, "3 verdict event id = sha256(NIP-01 serialization)")

    def test_verdict_signature_flipped(self):
        d = self.scratch()

        def f(v):
            s_ = v["proof_event"]["sig"]; v["proof_event"]["sig"] = s_[:-1] + ("0" if s_[-1] != "0" else "1")
        self.edit_json(d, "verdict.json", f)
        self.assert_fails(d, "3 verdict event BIP-340 signature")

    def test_bound_args_not_the_signed_ones(self):
        d = self.scratch()
        self.edit_json(d, "verdict.json", lambda v: v["action_binding"]["args"].__setitem__("nonce_rule", "any nonce"))
        self.assert_fails(d, "3 signed action_binding_args_hash = sha256(JCS(args))")

    def test_unsigned_receipt_differs_from_signed(self):
        d = self.scratch()
        self.edit_json(d, "receipt.json", lambda r: r["response"]["receipt"].__setitem__("job_state", "paid_no_output"))
        self.assert_fails(d, "4 unsigned response.receipt equals the signed content, key for key")


if __name__ == "__main__":
    unittest.main(verbosity=2)
