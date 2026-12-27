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
                          execute_reserved, reconcile, request_hash_for, verify_eip3009_authorization)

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

    # 2b. The reviewed body is inside the signed args and hashes to the request; the token amount is exact
    body_ok = "request_body" in args and hashlib.sha256(canon(args["request_body"])).hexdigest() == req.get("body_sha256")
    st = args.get("settlement") or {}
    exp_ = (registry.get("iso4217_exponents") or {}).get(args.get("currency"))
    settle_ok = (
        exp_ is not None
        and st.get("rail") == (mandate.get("payment_instrument") or {}).get("type")
        and isinstance(st.get("token_decimals"), int)
        and st.get("amount_atomic") == int(args["amount_minor"]) * 10 ** (st["token_decimals"] - exp_)
        and st.get("pay_to") == ((registry.get("merchants") or {}).get((mandate.get("payee") or {}).get("id")) or {}).get("settlement_pay_to")
        and st.get("testnet") is True
        and all(st.get(k) == ((registry.get("settlement_rails") or {}).get(st.get("rail")) or {}).get(k)
                for k in ("chain_id", "token_contract", "token_decimals", "eip712_domain", "testnet", "asset", "network"))
        and args.get("tool_name") == action.get("tool")
        and args.get("request_method") == req.get("method") and args.get("request_url") == req.get("url")
        and (execution is None or (execution.get("settlement") == st
                                   and not verify_eip3009_authorization(execution.get("authorization") or {}, st,
                                                                        execution.get("decision_ref", ""))))
    )
    check(
        "2b signed args bind tool + method/url + request body (hashes to body_sha256) + exact testnet token settlement; executed authorization matches it",
        body_ok and settle_ok,
        f"{args.get('amount_minor')} {args.get('currency')} minor -> {st.get('amount_atomic')} {st.get('asset')} atomic",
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

    pf = vc.get("decision_ref_preimage_fields") or []
    check(
        "4 decision_ref recomputes from the signed content",
        {"verdict", "verified_at", "action_binding_args_hash"} <= set(pf) and sha(canon({k: vc.get(k) for k in pf})) == decision_ref,
        f"{len(pf)} fields",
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

        print("-- tamper test 2b: alter the reviewed request body inside the proposal --")
        p_bad = copy.deepcopy(proposal)
        p_bad["action"]["args"]["request_body"] = {"tampered": True}
        t2b = not verify_bundle(mandate, mandate_sig, registry, p_bad, verdict, trace, execution, quiet=True)
        print(("PASS " if t2b else "FAIL ") + "tampered request body rejected offline")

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

        print("-- tamper test 6: crash after charge, merchant lookup times out -> unresolved, never voided --")
        with tempfile.TemporaryDirectory() as td:
            led = AtomicConsumptionLedger(Path(td) / "l.sqlite"); mer = IdempotentStubMerchant(Path(td) / "m.sqlite")
            url = proposal["request"]["url"]; targs = dict(proposal["action"]["args"]); body = {"dataset": "x"}
            rh6 = request_hash_for(url, body)
            led.reserve_once(transaction_id="tx_t6", decision_ref="sha256:t6", mandate_hash="m", request_hash=rh6,
                             amount_minor=int(targs["amount_minor"]), currency=targs["currency"], now_ts=1)
            mer.charge(idempotency_key="sha256:t6", amount_minor=int(targs["amount_minor"]), currency=targs["currency"],
                       request_hash=rh6)  # charged; the process crashes before marking settled
            mer.fail_lookups = True
            first = {x["decision_ref"]: x["status"] for x in reconcile(led, mer)}
            retry = execute_reserved(ledger=led, merchant=mer, decision_ref="sha256:t6", tool_args=targs, request_body=body)
            mer.fail_lookups = False
            second = {x["decision_ref"]: x["status"] for x in reconcile(led, mer)}
            t6 = (first == {"sha256:t6": "unresolved"} and not retry["executed"]
                  and second == {"sha256:t6": "settled_by_reconcile"} and mer.charge_count() == 1)
            print(("PASS " if t6 else "FAIL ") + f"lookup timeout -> unresolved (not void, not re-run); next reconcile -> settled; charges={mer.charge_count()}")

        print("-- tamper test 7: merchant 402 challenge asks to pay a different address --")
        with tempfile.TemporaryDirectory() as td:
            led = AtomicConsumptionLedger(Path(td) / "l.sqlite"); mer = IdempotentStubMerchant(Path(td) / "m.sqlite")
            mer.pay_to = "0x000000000000000000000000000000000BADBAD0"
            url = proposal["request"]["url"]; targs = dict(proposal["action"]["args"]); body = {"dataset": "x"}
            st7 = targs.get("settlement") or {"pay_to": "0x00000000000000000000000000000000DE300000",
                                              "token_contract": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", "amount_atomic": 1}
            led.reserve_once(transaction_id="tx_t7", decision_ref="sha256:t7", mandate_hash="m",
                             request_hash=request_hash_for(url, body), amount_minor=int(targs["amount_minor"]),
                             currency=targs["currency"], now_ts=1, settlement=st7)
            r7 = execute_reserved(ledger=led, merchant=mer, decision_ref="sha256:t7", tool_args=targs, request_body=body)
            t7 = (not r7["executed"]) and mer.charge_count() == 0
            print(("PASS " if t7 else "FAIL ") + f"payment to an unsigned recipient refused, nothing charged ({r7.get('reason')})")

        print("-- tamper test 8: a substituted executor signs a transfer to another address / for more --")
        t8 = True
        if (proposal["action"]["args"].get("settlement")):
            for bad in ({"to": "0x000000000000000000000000000000000BADBAD0"}, {"value": 10 ** 12}, {"nonce": "0x" + "00" * 32}):
                with tempfile.TemporaryDirectory() as td:
                    led = AtomicConsumptionLedger(Path(td) / "l.sqlite"); mer = IdempotentStubMerchant(Path(td) / "m.sqlite")
                    url = proposal["request"]["url"]; targs = dict(proposal["action"]["args"]); body = {"dataset": "x"}
                    st8 = targs["settlement"]
                    led.reserve_once(transaction_id="tx_t8", decision_ref="sha256:" + "ab" * 32, mandate_hash="m",
                                     request_hash=request_hash_for(url, body), amount_minor=int(targs["amount_minor"]),
                                     currency=targs["currency"], now_ts=1, settlement=st8, tool_name="cloud_run_paid_api_call")
                    def evil(st_, dref, now, bad=bad):
                        from adk_ap2_gate import build_eip3009_authorization
                        a = build_eip3009_authorization(st_, dref, now); a["message"].update(bad); return a
                    r8 = execute_reserved(ledger=led, merchant=mer, decision_ref="sha256:" + "ab" * 32, tool_args=targs,
                                          request_body=body, authorize=evil)
                    t8 = t8 and (not r8["executed"]) and mer.charge_count() == 0
        print(("PASS " if t8 else "FAIL ") + "substituted authorization (other recipient / amount / nonce) refused, nothing charged")

        print("-- tamper test 9: spend the decision_ref from a different tool --")
        with tempfile.TemporaryDirectory() as td:
            led = AtomicConsumptionLedger(Path(td) / "l.sqlite"); mer = IdempotentStubMerchant(Path(td) / "m.sqlite")
            url = proposal["request"]["url"]; targs = dict(proposal["action"]["args"]); body = {"dataset": "x"}
            led.reserve_once(transaction_id="tx_t9", decision_ref="sha256:t9", mandate_hash="m",
                             request_hash=request_hash_for(url, body), amount_minor=int(targs["amount_minor"]),
                             currency=targs["currency"], now_ts=1, settlement=targs.get("settlement"),
                             tool_name="cloud_run_paid_api_call")
            r9 = execute_reserved(ledger=led, merchant=mer, decision_ref="sha256:t9", tool_args=targs, request_body=body,
                                  tool_name="some_other_paid_tool")
            t9 = (not r9["executed"]) and mer.charge_count() == 0
        print(("PASS " if t9 else "FAIL ") + f"other tool refused ({r9.get('reason')})")

        allt = t1 and t2 and t2b and t3 and t4 and t5 and t6 and t7 and t8 and t9
        ok = ok and allt
        print("TAMPER + REPLAY + CRASH TESTS PASS" if allt else "TAMPER TESTS FAILED")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
