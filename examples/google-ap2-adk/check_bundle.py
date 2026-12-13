#!/usr/bin/env python3
"""check_bundle.py -- Offline zero-trust verifier for a Google ADK + AP2 + invinoveritas bundle.

Standard library only; makes ZERO network calls to invinoveritas or any external server.

Usage:
  python3 check_bundle.py runs/approved_in_mandate
  python3 check_bundle.py runs/rejected_over_mandate
  python3 check_bundle.py runs/approved_in_mandate --tamper-test
"""
from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bip340  # noqa: E402
from adk_ap2_gate import (AtomicConsumptionLedger, DEMO_ISSUER_PUBKEY, IdempotentStubMerchant,  # noqa: E402
                          execute_reserved, reconcile, request_hash_for)

# Published invinoveritas governance signing key (keys/governance-pubkey.json)
PUBLISHED_KEY = "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7"


def canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def nip01_id(event: dict[str, Any]) -> str:
    raw = json.dumps(
        [0, event["pubkey"], event["created_at"], event["kind"], event["tags"], event["content"]],
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def verify_bundle(
    mandate: dict[str, Any],
    mandate_sig: dict[str, Any],
    registry: dict[str, Any],
    proposal: dict[str, Any],
    verdict: dict[str, Any],
    trace: list[dict[str, Any]],
    execution: dict[str, Any] | None,
    *,
    quiet: bool = False,
) -> bool:
    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        ok &= bool(cond)
        if not quiet:
            print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail else ""))

    steps = {row["step"]: row for row in trace}
    action = proposal["action"]
    args = action["args"]
    req = proposal["request"]

    # 1. AP2 PaymentMandate issuer BIP-340 signature & canonical hash binding
    m_digest = hashlib.sha256(canon(mandate)).digest()
    mh = "sha256:" + m_digest.hex()
    m_sig_ok = (
        mandate_sig.get("issuer_pubkey") == DEMO_ISSUER_PUBKEY
        and mandate_sig.get("mandate_sha256") == mh
        and bip340.verify(
            bytes.fromhex(mandate_sig["issuer_pubkey"]),
            m_digest,
            bytes.fromhex(mandate_sig["sig_hex"]),
        )
    )
    check(
        "1 AP2 PaymentMandate BIP-340 issuer signature + mandate_hash bound in proposal",
        mandate.get("vct") == "mandate.payment.1"
        and m_sig_ok
        and mh == proposal.get("mandate_hash") == args.get("mandate_hash")
        and mandate.get("transaction_id") == args.get("transaction_id"),
        mh[:24] + "..",
    )

    # 2. Request hash & pinned merchant registry hash binding
    rh = sha(canon(req))
    reg_h = sha(canon(registry))
    check(
        "2 request_hash and pinned merchant registry_sha256 bound in proposal",
        rh == proposal.get("request_hash") == args.get("request_hash")
        and reg_h == proposal.get("registry_sha256") == args.get("registry_sha256"),
        f"req={rh[:18]}.. reg={reg_h[:18]}..",
    )

    # 3. Independent verdict NIP-01 id + BIP-340 signature under published invinoveritas key
    ve = (verdict.get("proof") or {}).get("event") or {}
    sig_valid = (
        ve.get("pubkey") == PUBLISHED_KEY
        and nip01_id(ve) == ve.get("id")
        and bip340.verify(bytes.fromhex(ve["pubkey"]), bytes.fromhex(ve["id"]), bytes.fromhex(ve["sig"]))
    )
    check(
        "3 verdict event: NIP-01 id + BIP-340 signature under published key",
        sig_valid,
        f"pubkey={str(ve.get('pubkey', ''))[:16]}..",
    )

    # 4. Signed action_binding_args_hash == sha256(canonical proposal.action.args)
    vc = json.loads(ve["content"])
    ah = sha(canon(args))
    decision_ref = vc.get("decision_ref", "")
    check(
        "4 signed action_binding_args_hash matches canonical proposal args",
        vc.get("action_binding_args_hash") == ah and bool(decision_ref),
        f"decision_ref={decision_ref[:24]}..",
    )

    v_str = str(verdict.get("verdict", "")).lower()
    if execution is None:
        check("5 verdict is reject", v_str == "reject", f"verdict={v_str}")
        check(
            "6 ADK gate halted before execution (gate_blocked present, no execution record)",
            "gate_blocked" in steps and "executed" not in steps,
            steps.get("gate_blocked", {}).get("rule", "")[:100],
        )
    else:
        payee = mandate["payee"]
        amt = mandate["payment_amount"]
        exec_ts = int(execution["executed_at"])
        pinned = (registry.get("merchants") or {}).get(payee["id"]) or {}
        parsed = urllib.parse.urlsplit(args["payee_endpoint"])
        origin = f"{parsed.scheme}://{parsed.netloc}"
        within_bounds = (
            args["payee_id"] == payee["id"] == execution["payee_id"]
            and args["currency"] == amt["currency"] == execution["currency"]
            and 0 < int(args["amount_minor"]) == int(execution["amount_minor"]) == int(amt["amount"])
            and int(mandate["iat"]) - 30 <= exec_ts <= int(mandate["exp"]) + 30
            and parsed.scheme == "https"
            and origin == pinned.get("allowed_origin")
            and parsed.path in (pinned.get("allowed_paths") or [])
            and args["cloud_run_service"] == pinned.get("cloud_run_service")
        )
        check(
            "5 verdict approved + execution stays inside AP2 PaymentMandate & pinned Cloud Run registry",
            v_str in ("approve", "approve_with_concerns") and within_bounds,
            f"verdict={v_str}, {execution['amount_minor']}/{amt['amount']} {amt['currency']}",
        )
        check(
            "6 single-use execution binding: idempotency_key == decision_ref + hashes match",
            execution.get("idempotency_key") == decision_ref == execution.get("decision_ref")
            and execution.get("transaction_id") == mandate["transaction_id"]
            and execution.get("mandate_hash") == mh
            and execution.get("request_hash") == rh
            and execution.get("registry_sha256") == reg_h
            and "executed" in steps
            and "gate_blocked" not in steps,
            f"idempotency_key={str(execution.get('idempotency_key', ''))[:24]}..",
        )
        check(
            "7 bytes sent == bytes reviewed: execution.sent_request_hash == signed request_hash",
            execution.get("sent_request_hash") is not None and execution.get("sent_request_hash") == rh,
            f"sent={str(execution.get('sent_request_hash'))[:24]}..",
        )

    return ok


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python3 check_bundle.py <bundle_dir> [--tamper-test]", file=sys.stderr)
        return 2
    d = Path(sys.argv[1]).resolve()
    tamper = "--tamper-test" in sys.argv[2:]

    mandate = json.loads((d / "mandate.json").read_text())
    mandate_sig = json.loads((d / "mandate_sig.json").read_text())
    registry = json.loads((d / "registry.json").read_text())
    proposal = json.loads((d / "proposal.json").read_text())
    verdict = json.loads((d / "verdict.json").read_text())
    trace = json.loads((d / "trace.json").read_text())
    exec_path = d / "execution.json"
    execution = json.loads(exec_path.read_text()) if exec_path.exists() else None

    print(f"== {d.name} ({'executed' if execution else 'refused'}) ==")
    ok = verify_bundle(mandate, mandate_sig, registry, proposal, verdict, trace, execution)
    print("ALL PASS" if ok else "SOME CHECKS FAILED")

    if tamper:
        print("\n-- tamper test 1: alter AP2 PaymentMandate amount by +1 minor unit --")
        m_bad = copy.deepcopy(mandate)
        m_bad["payment_amount"]["amount"] = int(m_bad["payment_amount"]["amount"]) + 1
        t1 = not verify_bundle(m_bad, mandate_sig, registry, proposal, verdict, trace, execution, quiet=True)
        print(("PASS " if t1 else "FAIL ") + "tampered mandate rejected offline")

        print("-- tamper test 2: alter proposed tool amount by +1 minor unit --")
        p_bad = copy.deepcopy(proposal)
        p_bad["action"]["args"]["amount_minor"] = int(p_bad["action"]["args"]["amount_minor"]) + 1
        t2 = not verify_bundle(mandate, mandate_sig, registry, p_bad, verdict, trace, execution, quiet=True)
        print(("PASS " if t2 else "FAIL ") + "tampered proposal rejected offline")

        print("-- tamper test 3: replay same transaction_id against AtomicConsumptionLedger --")
        with tempfile.TemporaryDirectory() as td:
            led = AtomicConsumptionLedger(Path(td) / "replay.sqlite")
            r1, _ = led.reserve_once(
                transaction_id=mandate["transaction_id"],
                decision_ref="sha256:test_replay_1",
                mandate_hash=proposal["mandate_hash"],
                request_hash=proposal["request_hash"],
                amount_minor=int(proposal["action"]["args"]["amount_minor"]),
                currency=proposal["action"]["args"]["currency"],
                now_ts=1797018500,
            )
            r2, msg2 = led.reserve_once(
                transaction_id=mandate["transaction_id"],
                decision_ref="sha256:test_replay_2",
                mandate_hash=proposal["mandate_hash"],
                request_hash=proposal["request_hash"],
                amount_minor=int(proposal["action"]["args"]["amount_minor"]),
                currency=proposal["action"]["args"]["currency"],
                now_ts=1797018501,
            )
            t3 = r1 and (not r2) and "replay_blocked" in msg2
            print(("PASS " if t3 else "FAIL ") + f"atomic replay rejected ({msg2})")

        print("-- tamper test 4: send different bytes than the reviewed request --")
        with tempfile.TemporaryDirectory() as td:
            led = AtomicConsumptionLedger(Path(td) / "l.sqlite"); mer = IdempotentStubMerchant(Path(td) / "m.sqlite")
            url = proposal["request"]["url"]; targs = dict(proposal["action"]["args"])
            led.reserve_once(transaction_id="tx_t4", decision_ref="sha256:t4", mandate_hash="m",
                             request_hash=request_hash_for(url, {"dataset": "reviewed"}),
                             amount_minor=int(targs["amount_minor"]), currency=targs["currency"], now_ts=1)
            r = execute_reserved(ledger=led, merchant=mer, decision_ref="sha256:t4", tool_args=targs,
                                 request_body={"dataset": "swapped_after_review"})
            t4 = (not r["executed"]) and mer.charge_count() == 0
            print(("PASS " if t4 else "FAIL ") + f"altered request bytes refused, nothing charged ({r.get('reason')})")

        print("-- tamper test 5: crash after the merchant charged, before settle -> reconcile, retry --")
        with tempfile.TemporaryDirectory() as td:
            led = AtomicConsumptionLedger(Path(td) / "l.sqlite"); mer = IdempotentStubMerchant(Path(td) / "m.sqlite")
            url = proposal["request"]["url"]; targs = dict(proposal["action"]["args"]); body = {"dataset": "x"}
            rh5 = request_hash_for(url, body)
            led.reserve_once(transaction_id="tx_t5a", decision_ref="sha256:t5a", mandate_hash="m", request_hash=rh5,
                             amount_minor=int(targs["amount_minor"]), currency=targs["currency"], now_ts=1)
            mer.charge(idempotency_key="sha256:t5a", amount_minor=int(targs["amount_minor"]), currency=targs["currency"],
                       request_hash=rh5)  # charged, then the process "crashes" before marking settled
            led.reserve_once(transaction_id="tx_t5b", decision_ref="sha256:t5b", mandate_hash="m", request_hash=rh5,
                             amount_minor=int(targs["amount_minor"]), currency=targs["currency"], now_ts=1)
            # second reservation crashes BEFORE any charge
            rec = {x["decision_ref"]: x["status"] for x in reconcile(led, mer)}
            retry_a = execute_reserved(ledger=led, merchant=mer, decision_ref="sha256:t5a", tool_args=targs, request_body=body)
            retry_b = execute_reserved(ledger=led, merchant=mer, decision_ref="sha256:t5b", tool_args=targs, request_body=body)
            t5 = (rec == {"sha256:t5a": "settled_by_reconcile", "sha256:t5b": "void_unexecuted"}
                  and not retry_a["executed"] and not retry_b["executed"] and mer.charge_count() == 1)
            print(("PASS " if t5 else "FAIL ") + f"reconcile: charged->settled, uncharged->void; retries refused; charges={mer.charge_count()}")

        ok = ok and t1 and t2 and t3 and t4 and t5
        print("TAMPER + REPLAY + CRASH TESTS PASS" if (t1 and t2 and t3 and t4 and t5) else "TAMPER TESTS FAILED")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
