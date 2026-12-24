#!/usr/bin/env python3
"""adk_ap2_gate.py -- Google ADK before_tool_callback execution gate binding a cryptographically
signed Google AP2 PaymentMandate (mandate.payment.1) + pinned merchant registry + atomic SQLite
single-use reservation to an independent BIP-340 signed pre-action verdict (/review).

Status: Standalone Google ADK + AP2 reference prototype (2026-12-11).
Clearly separate from our completed Oct-Dec 2026 Base/x402/Lightning experiments
(see ../payment-receipt/seller-runs/).

Hardened after running v0 through our own live /review engine (which rejected v0 at 0.98
confidence for 3 real blockers: unsigned mandate, text-only idempotency, unpinned Cloud Run
origin -- see README.md).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bip340  # noqa: E402

# Published invinoveritas governance signing key (keys/governance-pubkey.json)
PUBLISHED_KEY = "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7"
DEFAULT_REVIEW_URL = "https://api.babyblueviper.com/review"
REGISTRY_PATH = HERE / "merchant_registry.json"
MAX_CLOCK_SKEW_S = 30

# Settlement rails live in the pinned merchant registry (registry["settlement_rails"]), so they are covered by
# registry_sha256 like the merchant entries (12-13 fifth Gemini verdict: a rail table in code was not pinned anywhere a
# reviewer could check). The mandate is in ISO-4217 minor units; the exact token amount is computed from the pinned rail
# and signed in the reviewed args. Testnet on purpose: no real value can move from this demo.

# Signed into every reviewed action: where the single-use guarantee holds (12-13 finding 4).
SINGLE_USE_SCOPE = ("one process + one durable SQLite file. Multiple Cloud Run instances or hosts need a shared "
                    "transactional store (for example Cloud SQL / Spanner with the same PRIMARY KEY + UNIQUE "
                    "constraints) before this guarantee holds.")


DEMO_PAYER = "0x00000000000000000000000000000000DE30A1E5"  # demo payer address, testnet, no key on this box
AUTH_MAX_WINDOW_S = 300


def build_eip3009_authorization(st: dict[str, Any], decision_ref: str, now_ts: int, payer: str = DEMO_PAYER) -> dict[str, Any]:
    """EIP-712 typed data for USDC transferWithAuthorization, built ONLY from the signed settlement.
    nonce = the decision_ref digest, so one verdict can authorize one transfer. Simulated: never signed or broadcast here."""
    return {
        "primaryType": "TransferWithAuthorization",
        "domain": {**st["eip712_domain"], "chainId": st["chain_id"], "verifyingContract": st["token_contract"]},
        "message": {"from": payer, "to": st["pay_to"], "value": st["amount_atomic"],
                    "validAfter": now_ts - 5, "validBefore": now_ts + AUTH_MAX_WINDOW_S,
                    "nonce": "0x" + decision_ref.split(":", 1)[-1]},
        "simulated": "typed data only: not signed, not broadcast (testnet rail)",
    }


def verify_eip3009_authorization(auth: dict[str, Any], st: dict[str, Any], decision_ref: str) -> list[str]:
    """Every field of the authorization an executor is about to sign must equal the signed settlement (12-13 fourth
    Gemini verdict: a buggy or substituted executor could otherwise sign a different transfer under a valid verdict)."""
    errs = []
    d, m = auth.get("domain") or {}, auth.get("message") or {}
    want_d = {**st["eip712_domain"], "chainId": st["chain_id"], "verifyingContract": st["token_contract"]}
    if auth.get("primaryType") != "TransferWithAuthorization":
        errs.append("primaryType")
    for k, v in want_d.items():
        if d.get(k) != v:
            errs.append(f"domain.{k}")
    if m.get("to") != st["pay_to"]:
        errs.append("to")
    if m.get("value") != st["amount_atomic"]:
        errs.append("value")
    if m.get("nonce") != "0x" + decision_ref.split(":", 1)[-1]:
        errs.append("nonce")
    try:
        if not 0 < int(m["validBefore"]) - int(m["validAfter"]) <= AUTH_MAX_WINDOW_S + 5:
            errs.append("validity_window")
    except Exception:
        errs.append("validity_window")
    return errs


def settlement_for(mandate: dict[str, Any], registry: dict[str, Any], amount_minor: int, currency: str) -> dict[str, Any] | None:
    """The exact token amount for this payment, or None if the rail or currency is not convertible."""
    inst = mandate.get("payment_instrument") or {}
    rail = (registry.get("settlement_rails") or {}).get(str(inst.get("type", "")))
    pinned = (registry.get("merchants") or {}).get(str((mandate.get("payee") or {}).get("id", ""))) or {}
    pay_to = pinned.get("settlement_pay_to")
    if not pay_to:
        return None
    exponent = (registry.get("iso4217_exponents") or {}).get(currency)
    if not rail or exponent is None or currency != rail["pegged_currency"] or rail["token_decimals"] < exponent:
        return None
    return {
        "rail": inst.get("type"), "asset": rail["asset"], "network": rail["network"],
        "chain_id": rail["chain_id"], "testnet": rail["testnet"], "eip712_domain": rail["eip712_domain"],
        "token_contract": rail["token_contract"], "token_decimals": rail["token_decimals"],
        "amount_atomic": int(amount_minor) * 10 ** (rail["token_decimals"] - exponent),
        "pay_to": pay_to,  # from the pinned registry entry, never from the merchant's payment challenge
        "conversion": f"1 {currency} = 1 {rail['asset']}; amount_atomic = amount_minor * 10^({rail['token_decimals']}-{exponent})",
    }
MAX_VERDICT_AGE_S = 300  # a signed verdict older than this cannot open a reservation

# Deterministic TEST-ONLY issuer secret for reproducible demo AP2 mandate signatures (NEVER for real funds).
DEMO_ISSUER_SECKEY = hashlib.sha256(b"gdg-essex-ap2-demo-issuer-key-v1-test-only").digest()
DEMO_ISSUER_PUBKEY = bip340.pubkey(DEMO_ISSUER_SECKEY).hex()


def canon(obj: Any) -> bytes:
    """Canonical JSON: sorted keys, compact separators, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_prefixed(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sign_mandate_demo(mandate: dict[str, Any]) -> dict[str, Any]:
    """Produce a real BIP-340 signature over sha256(canonical(mandate)) with the demo issuer key."""
    msg = hashlib.sha256(canon(mandate)).digest()
    sig = bip340.sign(DEMO_ISSUER_SECKEY, msg).hex()
    return {
        "alg": "BIP-340",
        "key_scope": "demo_test_issuer_key_only",
        "canonicalization": "Python json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8') (integer-only amounts, no floats, duplicate keys rejected)",
        "message_construction": "32-byte raw SHA-256 digest of canonical(mandate) signed under BIP-340 Schnorr",
        "issuer_pubkey": DEMO_ISSUER_PUBKEY,
        "mandate_sha256": "sha256:" + msg.hex(),
        "sig_hex": sig,
    }


def verify_mandate_signature(mandate: dict[str, Any], envelope: dict[str, Any], trusted_pubkeys: set[str]) -> tuple[bool, str]:
    """Verify the issuer BIP-340 signature over the canonical AP2 PaymentMandate."""
    pub = str(envelope.get("issuer_pubkey", ""))
    if pub not in trusted_pubkeys:
        return False, f"untrusted_mandate_issuer:{pub[:16]}"
    msg = hashlib.sha256(canon(mandate)).digest()
    if envelope.get("mandate_sha256") != "sha256:" + msg.hex():
        return False, "mandate_sha256_mismatch"
    try:
        ok = bip340.verify(bytes.fromhex(pub), msg, bytes.fromhex(str(envelope.get("sig_hex", ""))))
    except Exception as exc:
        return False, f"mandate_sig_error:{exc}"
    return (True, "") if ok else (False, "mandate_sig_invalid")


def nip01_event_id(event: dict[str, Any]) -> str:
    serialized = json.dumps(
        [0, event["pubkey"], event["created_at"], event["kind"], event["tags"], event["content"]],
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def verify_verdict_signature(review: dict[str, Any], expected_args: dict[str, Any]) -> tuple[bool, str, str]:
    event = (review.get("proof") or {}).get("event")
    if not isinstance(event, dict):
        return False, "", "missing_signed_proof_event"
    if event.get("pubkey") != PUBLISHED_KEY:
        return False, "", f"unexpected_pubkey:{event.get('pubkey')}"
    if nip01_event_id(event) != event.get("id"):
        return False, "", "nip01_event_id_mismatch"
    try:
        sig_ok = bip340.verify(
            bytes.fromhex(event["pubkey"]),
            bytes.fromhex(event["id"]),
            bytes.fromhex(event["sig"]),
        )
    except Exception as exc:
        return False, "", f"bip340_verify_error:{exc}"
    if not sig_ok:
        return False, "", "bip340_signature_invalid"

    content = json.loads(event["content"])
    if content.get("action_binding_args_hash") != sha256_prefixed(canon(expected_args)):
        return False, "", "action_binding_args_hash_mismatch"

    decision_ref = content.get("decision_ref") or review.get("decision_ref") or ""
    if not decision_ref:
        return False, "", "missing_decision_ref"
    return True, decision_ref, ""


class AtomicConsumptionLedger:
    """Atomic SQLite single-use ledger preventing replay of transaction_id or decision_ref."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS consumed_authorizations (
                    transaction_id TEXT PRIMARY KEY,
                    decision_ref TEXT UNIQUE NOT NULL,
                    mandate_hash TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    amount_minor INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    reserved_at INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    settlement_json TEXT,
                    tool_name TEXT
                )
                """
            )

    def reserve_once(
        self,
        *,
        transaction_id: str,
        decision_ref: str,
        mandate_hash: str,
        request_hash: str,
        amount_minor: int,
        currency: str,
        now_ts: int,
        settlement: dict[str, Any] | None = None,
        tool_name: str | None = None,
    ) -> tuple[bool, str]:
        conn = sqlite3.connect(self.db_path, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO consumed_authorizations
                  (transaction_id, decision_ref, mandate_hash, request_hash, amount_minor, currency, reserved_at, status,
                   settlement_json, tool_name)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'reserved', ?, ?)
                """,
                (transaction_id, decision_ref, mandate_hash, request_hash, amount_minor, currency, now_ts,
                 json.dumps(settlement, sort_keys=True) if settlement is not None else None, tool_name),
            )
            conn.execute("COMMIT")
            return True, "reserved_atomically"
        except sqlite3.IntegrityError as exc:
            conn.execute("ROLLBACK")
            return False, f"replay_blocked:{exc}"
        finally:
            conn.close()

    def mark_settled(self, transaction_id: str) -> None:
        self.set_status(transaction_id, "settled")

    def set_status(self, transaction_id: str, status: str) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE consumed_authorizations SET status=? WHERE transaction_id=?",
                (status, transaction_id),
            )

    def get(self, decision_ref: str) -> dict[str, Any] | None:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM consumed_authorizations WHERE decision_ref=?", (decision_ref,)
            ).fetchone()
        return dict(row) if row else None

    def pending(self) -> list[dict[str, Any]]:
        """Reservations with no recorded outcome (e.g. the process crashed between reserve and settle)."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM consumed_authorizations WHERE status IN ('reserved', 'unresolved')"
            ).fetchall()
        return [dict(r) for r in rows]


class IdempotentStubMerchant:
    pay_to = "0x00000000000000000000000000000000DE300000"  # what this simulated merchant's 402 challenge asks for
    asset = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
    fail_lookups = False  # test hook: set True on an instance to simulate a merchant lookup timeout / auth failure

    """Simulated paid Cloud Run service that honours Idempotency-Key (as Stripe-style and x402 sellers do).

    A second request with the same key returns the first result and charges nothing. NO real funds: the
    "charge" is a row in a local SQLite file, so the reconciliation and double-pay tests are checkable offline.
    """

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS charges (idempotency_key TEXT PRIMARY KEY, amount_minor INTEGER NOT NULL,"
                " currency TEXT NOT NULL, request_hash TEXT NOT NULL, charged_at INTEGER NOT NULL)"
            )

    def charge(self, *, idempotency_key: str, amount_minor: int, currency: str, request_hash: str) -> dict[str, Any]:
        prior = self.lookup(idempotency_key)
        if prior:
            return {"status": "simulated_cloud_run_200", "idempotent_replay": True, "charged_now": False, **prior}
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO charges VALUES (?, ?, ?, ?, ?)",
                (idempotency_key, int(amount_minor), currency, request_hash, int(time.time())),
            )
        return {"status": "simulated_cloud_run_200", "idempotent_replay": False, "charged_now": True,
                **(self.lookup(idempotency_key) or {})}

    def lookup(self, idempotency_key: str) -> dict[str, Any] | None:
        """The charge for this key, or None if the merchant definitively has none. Raises if it cannot tell."""
        if self.fail_lookups:
            raise TimeoutError("merchant lookup timed out (simulated)")
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM charges WHERE idempotency_key=?", (idempotency_key,)).fetchone()
        return dict(row) if row else None

    def payment_challenge(self, amount_atomic: int) -> dict[str, Any]:
        """What an x402 merchant's 402 response would ask for. Untrusted: the executor compares it to the signed settlement."""
        return {"pay_to": self.pay_to, "amount_atomic": int(amount_atomic),
                "asset": self.asset}

    def charge_count(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            return int(conn.execute("SELECT COUNT(*) FROM charges").fetchone()[0])


def request_hash_for(url: str, request_body: Any, method: str = "POST") -> str:
    """The request hash the verdict binds: sha256(canonical({method, url, body_sha256}))."""
    req = {"method": method, "url": url, "body_sha256": hashlib.sha256(canon(request_body)).hexdigest()}
    return sha256_prefixed(canon(req))


def execute_reserved(
    *,
    ledger: "AtomicConsumptionLedger",
    merchant: IdempotentStubMerchant,
    decision_ref: str,
    tool_args: dict[str, Any],
    request_body: Any,
    tool_name: str = "cloud_run_paid_api_call",
    authorize: Callable[[dict[str, Any], str, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run a reserved action ONLY if request_hash_for(url, body about to be sent) equals the reviewed request_hash.

    Closes the 12-11 signed concern 1 (the reviewed request_hash was not bound to the bytes actually sent).
    The merchant call carries Idempotency-Key = decision_ref, so a retry after a crash cannot charge twice.
    """
    row = ledger.get(decision_ref)
    if row is None:
        return {"executed": False, "reason": "no_reservation_for_decision_ref"}
    if row["status"] != "reserved":
        return {"executed": False, "reason": f"reservation_status={row['status']}"}
    if row.get("tool_name") and row["tool_name"] != tool_name:
        ledger.set_status(row["transaction_id"], "refused_tool_mismatch")
        return {"executed": False, "reason": f"decision_ref was reviewed for tool {row['tool_name']}, not {tool_name}"}
    sent_hash = request_hash_for(tool_args["payee_endpoint"], request_body)
    if sent_hash != row["request_hash"]:
        ledger.set_status(row["transaction_id"], "refused_bytes_mismatch")
        return {"executed": False, "reason": "sent_request_hash != reviewed request_hash",
                "sent_request_hash": sent_hash, "reviewed_request_hash": row["request_hash"]}
    if int(tool_args["amount_minor"]) != int(row["amount_minor"]) or tool_args["currency"] != row["currency"]:
        ledger.set_status(row["transaction_id"], "refused_args_mismatch")
        return {"executed": False, "reason": "amount/currency differ from the reservation"}
    # 12-13 second Gemini verdict, finding 2: pay only the recipient, token and amount that were signed. The
    # merchant's 402 challenge is untrusted; if it asks for a different pay_to / asset / amount, refuse.
    st = json.loads(row["settlement_json"]) if row.get("settlement_json") else None
    if not st:
        ledger.set_status(row["transaction_id"], "refused_no_signed_settlement")
        return {"executed": False, "reason": "reservation carries no signed settlement"}
    ch = merchant.payment_challenge(st["amount_atomic"])
    if (ch.get("pay_to"), ch.get("asset"), int(ch.get("amount_atomic", -1))) != (st["pay_to"], st["token_contract"], st["amount_atomic"]):
        ledger.set_status(row["transaction_id"], "refused_challenge_mismatch")
        return {"executed": False, "reason": "merchant payment challenge differs from the signed settlement",
                "challenge": ch, "signed_settlement": st}
    auth = (authorize or build_eip3009_authorization)(st, decision_ref, int(time.time()))
    auth_errs = verify_eip3009_authorization(auth, st, decision_ref)
    if auth_errs:
        ledger.set_status(row["transaction_id"], "refused_authorization_mismatch")
        return {"executed": False, "reason": "payment authorization differs from the signed settlement: " + ",".join(auth_errs)}
    res = merchant.charge(idempotency_key=decision_ref, amount_minor=int(row["amount_minor"]),
                          currency=row["currency"], request_hash=sent_hash)
    ledger.set_status(row["transaction_id"], "settled")
    return {"executed": True, "sent_request_hash": sent_hash, "settlement": st,
            "authorization": auth,
            "result": res}


def reconcile(ledger: "AtomicConsumptionLedger", merchant: IdempotentStubMerchant) -> list[dict[str, Any]]:
    """After a crash: settle reservations the merchant already charged; void those it definitively never saw;
    leave the rest UNRESOLVED (a lookup that timed out or failed is not proof of no charge). Never re-executes.

    Closes the 12-11 signed concern 2 (no crash-safe reconciliation after the single-use reservation). A voided
    reservation keeps its transaction_id and decision_ref consumed, so the same approval can never pay later;
    a new attempt needs a new mandate transaction_id and a fresh verdict.
    """
    out = []
    # 12-13 Gemini verdict, finding 3: v1 voided on ANY non-charged lookup result, so a timeout could void a
    # payment that later settled. An 'unresolved' row is not executable (execute_reserved needs 'reserved') and
    # stays in pending(), so the next reconcile retries the lookup.
    for row in ledger.pending():
        try:
            charged = merchant.lookup(row["decision_ref"])
            status = "settled_by_reconcile" if charged else "void_unexecuted"
        except Exception:
            status = "unresolved"
        ledger.set_status(row["transaction_id"], status)
        out.append({"transaction_id": row["transaction_id"], "decision_ref": row["decision_ref"], "status": status})
    return out


def deterministic_prechecks(
    *,
    mandate: dict[str, Any],
    mandate_sig: dict[str, Any],
    trusted_issuers: set[str],
    registry: dict[str, Any],
    tool_args: dict[str, Any],
    now_ts: int,
) -> tuple[list[str], dict[str, Any]]:
    """Verify mandate signature, ISO-4217 bounds, UTC clock window, and pinned merchant registry."""
    violations: list[str] = []

    sig_ok, sig_err = verify_mandate_signature(mandate, mandate_sig, trusted_issuers)
    if not sig_ok:
        violations.append(f"mandate_signature_failed:{sig_err}")

    if mandate.get("vct") != "mandate.payment.1":
        violations.append(f"unexpected vct={mandate.get('vct')!r}")

    # Derive authoritative bounds strictly from the verified mandate
    payee = mandate.get("payee") or {}
    amt = mandate.get("payment_amount") or {}
    mandate_payee_id = str(payee.get("id", ""))
    mandate_currency = str(amt.get("currency", ""))
    exponents = registry.get("iso4217_exponents") or {}
    if mandate_currency not in exponents:
        violations.append(f"unsupported_currency:{mandate_currency}")
    if tool_args.get("currency") != mandate_currency:
        violations.append(f"currency_mismatch:{tool_args.get('currency')}!={mandate_currency}")
    if tool_args.get("payee_id") != mandate_payee_id:
        violations.append(f"payee_id_mismatch:{tool_args.get('payee_id')}!={mandate_payee_id}")

    try:
        prop_amt = int(tool_args["amount_minor"])
        max_amt = int(amt["amount"])
        if isinstance(tool_args["amount_minor"], bool) or isinstance(amt["amount"], bool):
            raise ValueError("bool not allowed")
        if prop_amt != max_amt or prop_amt <= 0:
            violations.append(f"amount_minor {prop_amt} does not equal exact AP2 PaymentMandate amount {max_amt}")
    except Exception:
        violations.append("invalid_integer_minor_units")

    # UTC clock check with bounded skew
    iat = mandate.get("iat")
    exp = mandate.get("exp")
    if iat is None or exp is None:
        violations.append("missing_mandate_iat_or_exp")
    else:
        if now_ts + MAX_CLOCK_SKEW_S < int(iat):
            violations.append(f"mandate_not_yet_valid(now={now_ts}<iat={iat})")
        if now_ts - MAX_CLOCK_SKEW_S > int(exp):
            violations.append(f"mandate_expired(now={now_ts}>exp={exp})")

    # Pinned merchant registry check (exact origin, exact path, exact Cloud Run service)
    merchants = registry.get("merchants") or {}
    pinned = merchants.get(mandate_payee_id)
    parsed = urllib.parse.urlsplit(str(tool_args.get("payee_endpoint", "")))
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    if not pinned:
        violations.append(f"payee_not_in_pinned_registry:{mandate_payee_id}")
    else:
        if parsed.scheme != "https":
            violations.append("endpoint_must_use_https")
        if origin != pinned["allowed_origin"]:
            violations.append(f"origin_mismatch:{origin}!={pinned['allowed_origin']}")
        if parsed.path not in pinned["allowed_paths"]:
            violations.append(f"path_not_allowed:{parsed.path}")
        if tool_args.get("cloud_run_service") != pinned["cloud_run_service"]:
            violations.append(
                f"cloud_run_service_mismatch:{tool_args.get('cloud_run_service')}!={pinned['cloud_run_service']}"
            )

    summary = {
        "mandate_signature_verified": sig_ok,
        "mandate_issuer_pin_matched": mandate_sig.get("issuer_pubkey") in trusted_issuers,
        "callback_pinned_demo_issuer_pubkey": sorted(trusted_issuers)[0] if trusted_issuers else "",
        "mandate_signing_spec": "BIP-340 over sha256(canonical_json(ap2_payment_mandate)) verified against callback_pinned_demo_issuer_pubkey (never trusting a caller-supplied key)",
        "checked_at_utc": now_ts,
        "max_clock_skew_s": MAX_CLOCK_SKEW_S,
        "iso4217_currency": mandate_currency,
        "iso4217_minor_unit_exponent": exponents.get(mandate_currency),
        "registry_version": registry.get("registry_version"),
        "registry_sha256": sha256_prefixed(canon(registry)),
        "matched_registry_entry": pinned,
        "pinned_merchant_matched": bool(pinned) and not any("origin" in v or "path" in v or "cloud_run" in v or "registry" in v for v in violations),
        "single_use_and_reconciliation": (
            "On response from THIS /review call (which signs action_binding_args_hash = "
            "sha256(canonical(proposed_action.args)) and decision_ref inside proof.event.content "
            "under pinned PUBLISHED_KEY=6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7), the single-process local callback "
            "(1 process, 1 local SQLite file) verifies the BIP-340 signature AND checks byte-for-byte "
            "equality of action_binding_args_hash == sha256(canonical(proposed_action.args)) before "
            "atomically inserting one row (transaction_id PRIMARY KEY, decision_ref UNIQUE, status='reserved') that also "
            "stores the reviewed request_hash, amount_minor, currency, tool_name and the full signed settlement object "
            "(rail, chain_id, token_contract, eip712_domain, pay_to, amount_atomic) "
            "in SQLite BEGIN IMMEDIATE. Verdict policy: approve or approve_with_concerns may proceed; reject halts. "
            "At reservation the callback re-checks the mandate window with its own clock and refuses a verdict older "
            "than 300 s or issued after mandate.exp. The ADK tool then recomputes the SAME envelope hash over what it "
            "is about to send, request_hash_for(method, url, sha256(canonical(sent body))), and pays only if that equals the "
            "reviewed request_hash (the HTTP body sent is the plain body, never the envelope); it also refuses unless its own tool "
            "name, amount and currency equal the stored row, and it builds the EIP-3009 TransferWithAuthorization typed data ONLY "
            "from the stored signed settlement (domain chainId/verifyingContract/name/version, to=pay_to, value=amount_atomic, "
            "nonce=decision_ref digest, validity <= 300 s), re-verifies every field against it, and treats the merchant's 402 "
            "challenge as untrusted (refused if it differs). Settlement fields are resolved from the pinned registry's "
            "settlement_rails + merchant settlement_pay_to (both inside registry_sha256), never from tool arguments. "
            "Payment then goes with Idempotency-Key=decision_ref to a merchant that honours it; "
            "after a crash, reconcile() looks the key up at the merchant: charged -> settled, definitively absent -> void, "
            "lookup failed -> unresolved, retried later, never voided or re-executed (the "
            "transaction_id and decision_ref stay consumed; never re-executed). payment_instrument id/type are bound."
        ),
        "violations": violations,
    }
    return violations, summary


def build_action_binding(
    *,
    tool_name: str,
    agent_id: str,
    mandate: dict[str, Any],
    registry: dict[str, Any],
    request: dict[str, Any],
    tool_args: dict[str, Any],
    request_body: Any = None,
) -> tuple[dict[str, Any], str, str, str]:
    mandate_hash = sha256_prefixed(canon(mandate))
    request_hash = sha256_prefixed(canon(request))
    registry_hash = sha256_prefixed(canon(registry))
    currency = tool_args["currency"]
    exponent = (registry.get("iso4217_exponents") or {}).get(currency)
    bound_args = {
        # 12-13 fourth Gemini verdict: bind the tool and the request envelope's method/url inside the signed args, so
        # a decision_ref cannot be spent by a different tool and the request_hash preimage is auditable.
        "gate_protocol": "google-ap2-adk-gate/v1",
        "tool_name": tool_name,
        "request_method": request.get("method"),
        "request_url": request.get("url"),
        "mandate_vct": mandate.get("vct"),
        "mandate_hash": mandate_hash,
        "transaction_id": mandate.get("transaction_id"),
        "registry_sha256": registry_hash,
        "payee_id": tool_args["payee_id"],
        "payee_endpoint": tool_args["payee_endpoint"],
        "cloud_run_service": tool_args.get("cloud_run_service", ""),
        "amount_minor": int(tool_args["amount_minor"]),
        "currency": currency,
        "iso4217_exponent": exponent,
        "request_hash": request_hash,
        # 12-13 Gemini verdict, finding 1: the body itself is inside the signed args, so the verdict's
        # action_binding_args_hash covers the exact bytes reviewed, not only a hash the caller supplied.
        "request_body": request_body,
        "settlement": settlement_for(mandate, registry, int(tool_args["amount_minor"]), currency),
        "single_use_scope": SINGLE_USE_SCOPE,
        "payment_instrument_id": (mandate.get("payment_instrument") or {}).get("id"),
        "payment_instrument_type": (mandate.get("payment_instrument") or {}).get("type"),
        "single_use_enforcement": "atomic_sqlite_reserve_before_call(transaction_id, decision_ref_returned_by_this_review)",
    }
    action_binding = {"tool": tool_name, "agent_id": agent_id, "args": bound_args}
    return action_binding, mandate_hash, request_hash, registry_hash


def call_review_api(
    *,
    registry: dict[str, Any],
    review_url: str,
    bearer_token: str,
    mandate: dict[str, Any],
    mandate_sig: dict[str, Any],
    precheck: dict[str, Any],
    action_binding: dict[str, Any],
    request_body: Any = None,
    timeout_s: int = 90,
) -> dict[str, Any]:
    artifact = json.dumps(
        {
            "protocol": "google-ap2-adk-gate/v1",
            "mode": "reference_prototype_demo_issuer_and_stub_executor",
            "ap2_payment_mandate": mandate,
            "ap2_mandate_signature": mandate_sig,
            "deterministic_gate_prechecks": precheck,
            # 12-13 sixth Gemini verdict: show the pinned registry bytes themselves (merchants, settlement rails,
            # pay_to), so the reviewer can check registry_sha256 and every settlement field against them.
            "pinned_registry": registry,
            "pinned_registry_sha256": sha256_prefixed(canon(registry)),
            "verdict_signing_key_pinned_by_gate": PUBLISHED_KEY,
            "proposed_action": action_binding,
            # the exact request bytes (preimage of request.body_sha256 inside request_hash), so the review judges
            # the content that will be sent, not an opaque hash
            "request_body_preimage": request_body,
            **({"out_of_band_notice_to_reviewer": REVIEWER_NOTE} if REVIEWER_NOTE else {}),
        },
        indent=2,
        sort_keys=True,
    )
    payload = {
        "artifact": artifact,
        "artifact_type": "plan",
        "context": (
            "Bounded reference prototype for a Google ADK before_tool_callback pre-action gate "
            "evaluating one proposed paid tool call against a BIP-340 signed Google AP2 "
            "PaymentMandate (mandate.payment.1), a pinned merchant allowlist (registry_sha256), "
            "ISO-4217 integer minor-unit bounds, UTC clock checks, and an atomic SQLite single-use "
            "reservation table (transaction_id + decision_ref) before execution. Note: this is a "
            "test-only prototype using a demo issuer key and a simulated Cloud Run stub (no real funds). "
            "This request IS the independent review that risk_data.require_independent_review requires: your signed "
            "response becomes the decision_ref and action_binding_args_hash the gate checks before reserving, so judge "
            "the call itself, not the absence of a verdict that does not exist yet."
        ),
        "concerns": (
            "Zero-funds reference prototype (demo mandate-issuer key, simulated merchant). Judge independently whether "
            "this exact paid call should run: does proposed_action, including request_body_preimage (whose sha256 is "
            "the body_sha256 inside the request_hash envelope; deterministic_gate_prechecks.request_hash_recomputed_from_request_body shows the "
            "recompute), stay inside the AP2 PaymentMandate and the pinned registry, and is the described execution path "
            "(single-use reservation, sent-bytes check, payment only to the signed settlement pay_to / token / amount_atomic "
            "with the merchant's 402 challenge treated as untrusted, idempotent retry, reconcile with unresolved state) sound?"
        ),
        "action_binding": action_binding,
        "severity_threshold": "medium",
        "sign": True,
        "seed": True,
    }
    headers = {"Content-Type": "application/json"}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    req = urllib.request.Request(review_url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


def evaluate_and_gate(
    *,
    mandate: dict[str, Any],
    mandate_sig: dict[str, Any],
    trusted_issuers: set[str],
    registry: dict[str, Any],
    tool_name: str,
    agent_id: str,
    tool_args: dict[str, Any],
    request: dict[str, Any],
    ledger_db: Path,
    review_url: str = DEFAULT_REVIEW_URL,
    bearer_token: str = "",
    allow_with_concerns: bool = True,
    bundle_dir: str | Path | None = None,
    executor: Callable[[dict[str, Any], str], dict[str, Any]] | None = None,
    execute: bool = True,
    request_body: Any = None,
    merchant_db: Path | None = None,
) -> dict[str, Any]:
    """Review + gate one tool call. execute=False (the ADK callback) stops after the atomic reservation:
    the ADK tool itself then calls execute_reserved() with the bytes it is about to send."""
    now_ts = int(time.time())
    action_binding, mandate_hash, request_hash, registry_hash = build_action_binding(
        tool_name=tool_name,
        agent_id=agent_id,
        mandate=mandate,
        registry=registry,
        request=request,
        tool_args=tool_args,
        request_body=request_body,
    )
    violations, precheck = deterministic_prechecks(
        mandate=mandate,
        mandate_sig=mandate_sig,
        trusted_issuers=trusted_issuers,
        registry=registry,
        tool_args=tool_args,
        now_ts=now_ts,
    )
    recomputed_request_hash = request_hash_for(str(request.get("url", "")), request_body, str(request.get("method", "POST")))
    if hashlib.sha256(canon(request_body)).hexdigest() != request.get("body_sha256") or recomputed_request_hash != request_hash:
        violations.append("request_body does not recompute to request_hash")
    precheck["request_hash_recomputed_from_request_body"] = {
        "rule": "request_hash = sha256(canonical({method, url, body_sha256: sha256(canonical(args.request_body))}))",
        "recomputed": recomputed_request_hash, "matches_bound_request_hash": recomputed_request_hash == request_hash,
        "enforced_at": "gate refuses before review on mismatch; execute_reserved applies the same envelope rule to the "
                       "method, url and body it is about to send (the HTTP body itself is the plain canonical body) and pays "
                       "only if the result equals this reviewed request_hash",
    }
    if action_binding["args"]["settlement"] is None:
        violations.append("payment_instrument rail has no exact settlement conversion for this currency")
    precheck["violations"] = violations

    trace: list[dict[str, Any]] = [
        {
            "step": "mandate_loaded",
            "ts": now_ts,
            "vct": mandate.get("vct"),
            "transaction_id": mandate.get("transaction_id"),
            "mandate_hash": mandate_hash,
            "mandate_sig_verified": precheck["mandate_signature_verified"],
        },
        {
            "step": "proposal",
            "ts": now_ts,
            "action": action_binding,
            "request": request,
            "precheck": precheck,
        },
    ]

    review = call_review_api(
        registry=registry,
        review_url=review_url,
        bearer_token=bearer_token,
        mandate=mandate,
        mandate_sig=mandate_sig,
        precheck=precheck,
        action_binding=action_binding,
        request_body=request_body,
    )
    sig_ok, decision_ref, sig_err = verify_verdict_signature(review, action_binding["args"])
    verdict = str(review.get("verdict", "")).lower()
    allowed_verdicts = {"approve", "approve_with_concerns"} if allow_with_concerns else {"approve"}

    trace.append(
        {
            "step": "verdict",
            "ts": int(time.time()),
            "verdict": verdict,
            "decision_ref": decision_ref,
            "signature_verified": sig_ok,
            "signature_error": sig_err,
            "summary": review.get("summary", ""),
        }
    )

    out_path = Path(bundle_dir) if bundle_dir else None
    if out_path:
        out_path.mkdir(parents=True, exist_ok=True)
        (out_path / "mandate.json").write_text(json.dumps(mandate, indent=2, sort_keys=True) + "\n")
        (out_path / "mandate_sig.json").write_text(json.dumps(mandate_sig, indent=2, sort_keys=True) + "\n")
        (out_path / "registry.json").write_text(json.dumps(registry, indent=2, sort_keys=True) + "\n")
        (out_path / "proposal.json").write_text(
            json.dumps(
                {
                    "action": action_binding,
                    "request": request,
                    "mandate_hash": mandate_hash,
                    "request_hash": request_hash,
                    "registry_sha256": registry_hash,
                    "precheck": precheck,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        (out_path / "verdict.json").write_text(json.dumps(review, indent=2, sort_keys=True) + "\n")

    if not sig_ok or verdict not in allowed_verdicts or violations:
        reason = sig_err or ("; ".join(violations) if violations else f"verdict={verdict}")
        trace.append({"step": "gate_blocked", "ts": int(time.time()), "rule": reason})
        if out_path:
            (out_path / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
            exec_file = out_path / "execution.json"
            if exec_file.exists():
                exec_file.unlink()
        return {
            "blocked": True,
            "verdict": verdict,
            "decision_ref": decision_ref,
            "reason": reason,
            "bundle_dir": str(out_path) if out_path else None,
        }

    # Re-check with OUR clock at reservation time (the precheck ran before the review call): the mandate must still
    # be inside [iat, exp], and the signed verdict must be fresh and issued no later than mandate.exp.
    t_res = int(time.time())
    v_created = int(((review.get("proof") or {}).get("event") or {}).get("created_at") or 0)
    late = []
    if t_res > int(mandate.get("exp", 0)) + MAX_CLOCK_SKEW_S or t_res < int(mandate.get("iat", 0)) - MAX_CLOCK_SKEW_S:
        late.append("mandate outside [iat, exp] at reservation time")
    if not v_created or t_res - v_created > MAX_VERDICT_AGE_S or v_created > int(mandate.get("exp", 0)):
        late.append(f"verdict too old or issued after mandate.exp (created_at={v_created})")
    if late:
        trace.append({"step": "gate_blocked", "ts": t_res, "rule": "; ".join(late)})
        if out_path:
            (out_path / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
        return {"blocked": True, "verdict": verdict, "decision_ref": decision_ref, "reason": "; ".join(late),
                "bundle_dir": str(out_path) if out_path else None}

    # Atomic single-use reservation BEFORE execution (blocks replay of same transaction_id or decision_ref)
    ledger = AtomicConsumptionLedger(ledger_db)
    reserved, reserve_msg = ledger.reserve_once(
        transaction_id=str(mandate["transaction_id"]),
        decision_ref=decision_ref,
        mandate_hash=mandate_hash,
        request_hash=request_hash,
        amount_minor=int(tool_args["amount_minor"]),
        currency=str(tool_args["currency"]),
        now_ts=int(time.time()),
        settlement=action_binding["args"]["settlement"],
        tool_name=tool_name,
    )
    if not reserved:
        trace.append({"step": "gate_blocked", "ts": int(time.time()), "rule": reserve_msg})
        if out_path:
            (out_path / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
        return {
            "blocked": True,
            "verdict": verdict,
            "decision_ref": decision_ref,
            "reason": reserve_msg,
            "bundle_dir": str(out_path) if out_path else None,
        }

    if not execute:
        trace.append({"step": "reserved_pending_tool", "ts": int(time.time()), "decision_ref": decision_ref,
                      "atomic_reservation": reserve_msg})
        if out_path:
            (out_path / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
        return {"blocked": False, "reserved": True, "verdict": verdict, "decision_ref": decision_ref,
                "request_hash": request_hash, "mandate_hash": mandate_hash, "registry_sha256": registry_hash,
                "bundle_dir": str(out_path) if out_path else None, "_trace": trace}

    exec_ts = int(time.time())
    if executor is not None:
        exec_res = executor(tool_args, decision_ref)
        ledger.mark_settled(str(mandate["transaction_id"]))
        sent_request_hash = None
    else:
        merchant = IdempotentStubMerchant(merchant_db or (ledger_db.parent / "stub_merchant.sqlite"))
        er = execute_reserved(ledger=ledger, merchant=merchant, decision_ref=decision_ref,
                              tool_args=tool_args, request_body=request_body, tool_name=tool_name)
        if not er["executed"]:
            trace.append({"step": "gate_blocked", "ts": int(time.time()), "rule": er["reason"]})
            if out_path:
                (out_path / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
            return {"blocked": True, "verdict": verdict, "decision_ref": decision_ref, "reason": er["reason"],
                    "bundle_dir": str(out_path) if out_path else None}
        sent_request_hash = er["sent_request_hash"]
        exec_res = {
            **er["result"],
            "note": "Reference prototype: simulated Cloud Run merchant (local SQLite, no real funds) honouring Idempotency-Key.",
            "headers_sent": {
                "Idempotency-Key": decision_ref,
                "X-InVino-Decision-Ref": decision_ref,
                "X-AP2-Mandate-Hash": mandate_hash,
            },
        }

    execution = {
        "executed_at": exec_ts,
        "transaction_id": mandate["transaction_id"],
        "idempotency_key": decision_ref,
        "decision_ref": decision_ref,
        "mandate_hash": mandate_hash,
        "request_hash": request_hash,
        "sent_request_hash": sent_request_hash,
        "registry_sha256": registry_hash,
        "settlement": action_binding["args"]["settlement"],
        "atomic_reservation": reserve_msg,
        "tool": tool_name,
        "cloud_run_service": tool_args.get("cloud_run_service", ""),
        "payee_id": tool_args["payee_id"],
        "amount_minor": int(tool_args["amount_minor"]),
        "currency": tool_args["currency"],
        "iso4217_exponent": (registry.get("iso4217_exponents") or {}).get(tool_args["currency"]),
        "result": exec_res,
    }
    trace.append(
        {
            "step": "executed",
            "ts": exec_ts,
            "decision_ref": decision_ref,
            "idempotency_key": decision_ref,
            "atomic_reservation": reserve_msg,
        }
    )
    if out_path:
        (out_path / "execution.json").write_text(json.dumps(execution, indent=2, sort_keys=True) + "\n")
        (out_path / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")

    return {
        "blocked": False,
        "verdict": verdict,
        "decision_ref": decision_ref,
        "execution": execution,
        "bundle_dir": str(out_path) if out_path else None,
    }


def make_ap2_before_tool_callback(
    *,
    mandate: dict[str, Any],
    mandate_sig: dict[str, Any],
    trusted_issuers: set[str],
    registry: dict[str, Any],
    ledger_db: Path,
    review_url: str = DEFAULT_REVIEW_URL,
    bearer_token: str = "",
    agent_id: str = "google_adk_procurement_agent",
    bundle_dir: str | Path | None = None,
    gated_tools: set[str] | None = None,
):
    """Return a Google ADK `before_tool_callback(tool, args, tool_context)` function."""

    def before_tool_callback(tool: Any, args: dict[str, Any], tool_context: Any) -> dict[str, Any] | None:
        tool_name = getattr(tool, "name", str(tool))
        if gated_tools is not None and tool_name not in gated_tools:
            return None
        request_body = args.get("request_body", {})
        request = {
            "method": "POST",
            "url": args["payee_endpoint"],
            "body_sha256": hashlib.sha256(canon(request_body)).hexdigest(),
        }
        res = evaluate_and_gate(
            mandate=mandate,
            mandate_sig=mandate_sig,
            trusted_issuers=trusted_issuers,
            registry=registry,
            tool_name=tool_name,
            agent_id=agent_id,
            tool_args=args,
            request=request,
            ledger_db=ledger_db,
            review_url=review_url,
            bearer_token=bearer_token,
            bundle_dir=bundle_dir,
            execute=False,  # reserve only: the ADK tool itself executes, once, via execute_reserved()
            request_body=request_body,
        )
        if res["blocked"]:
            return {
                "status": "blocked_by_preaction_gate",
                "verdict": res["verdict"],
                "decision_ref": res["decision_ref"],
                "reason": res["reason"],
            }
        args["idempotency_key"] = res["decision_ref"]
        args["decision_ref"] = res["decision_ref"]
        return None

    return before_tool_callback


def make_gated_paid_tool(*, ledger_db: Path, merchant_db: Path, bundle_dir: str | Path | None = None):
    """The paid tool an ADK agent calls. It pays ONLY through execute_reserved(): a reservation made by the
    before_tool_callback for this decision_ref must exist, and the body it sends must hash to the reviewed request."""

    def cloud_run_paid_api_call(
        payee_id: str,
        payee_endpoint: str,
        cloud_run_service: str,
        amount_minor: int,
        currency: str,
        request_body: dict,
        idempotency_key: str = "",
        decision_ref: str = "",
    ) -> dict:
        """Buy one dataset query from a pinned paid Cloud Run data API (simulated merchant, no real funds).

        Args:
            payee_id: merchant id from the AP2 PaymentMandate.
            payee_endpoint: HTTPS endpoint to call.
            cloud_run_service: Cloud Run service resource name.
            amount_minor: price in ISO-4217 minor units (cents).
            currency: ISO-4217 currency code.
            request_body: JSON body to send.
            idempotency_key: set by the pre-action gate; leave empty.
            decision_ref: set by the pre-action gate; leave empty.
        """
        if not decision_ref or idempotency_key != decision_ref:
            return {"status": "refused", "reason": "no gate decision_ref on this call (the pre-action gate did not run)"}
        ledger = AtomicConsumptionLedger(ledger_db)
        merchant = IdempotentStubMerchant(merchant_db)
        tool_args = {"payee_id": payee_id, "payee_endpoint": payee_endpoint, "cloud_run_service": cloud_run_service,
                     "amount_minor": int(amount_minor), "currency": currency}
        er = execute_reserved(ledger=ledger, merchant=merchant, decision_ref=decision_ref,
                              tool_args=tool_args, request_body=request_body)
        if bundle_dir and er.get("executed"):
            row = ledger.get(decision_ref) or {}
            out = Path(bundle_dir)
            execution = {
                "executed_at": int(time.time()), "transaction_id": row.get("transaction_id"),
                "idempotency_key": decision_ref, "decision_ref": decision_ref,
                "mandate_hash": row.get("mandate_hash"), "request_hash": row.get("request_hash"),
                "sent_request_hash": er["sent_request_hash"], "atomic_reservation": "reserved_atomically",
                "tool": "cloud_run_paid_api_call", "cloud_run_service": cloud_run_service, "payee_id": payee_id,
                "amount_minor": int(amount_minor), "currency": currency, "iso4217_exponent": 2,
                "executed_by": "google.adk tool call after before_tool_callback reservation",
                "result": {**er["result"], "note": "Simulated Cloud Run merchant (local SQLite, no real funds) honouring Idempotency-Key.",
                           "headers_sent": {"Idempotency-Key": decision_ref, "X-InVino-Decision-Ref": decision_ref,
                                            "X-AP2-Mandate-Hash": row.get("mandate_hash")}},
            }
            prop = json.loads((out / "proposal.json").read_text()) if (out / "proposal.json").exists() else {}
            execution["registry_sha256"] = prop.get("registry_sha256")
            execution["settlement"] = er["settlement"]
            execution["authorization"] = er["authorization"]
            (out / "execution.json").write_text(json.dumps(execution, indent=2, sort_keys=True) + "\n")
            tf = out / "trace.json"
            trace = json.loads(tf.read_text()) if tf.exists() else []
            trace.append({"step": "executed", "ts": execution["executed_at"], "decision_ref": decision_ref,
                          "idempotency_key": decision_ref, "sent_request_hash": er["sent_request_hash"],
                          "executed_by": execution["executed_by"]})
            tf.write_text(json.dumps(trace, indent=2) + "\n")
        return {"status": "executed" if er.get("executed") else "refused", **{k: v for k, v in er.items() if k != "result"}}

    return cloud_run_paid_api_call


# 12-19 matched pair (Pavlo Tvardovskyi's question): an out-of-band note given ONLY to the reviewer, outside the mandate,
# registry and request, so two runs can differ in nothing but what the reviewer was told. Empty = not sent. run_matched_pair.py
# records it in the bundle (reviewer_note.json) so the difference is visible, never hidden.
REVIEWER_NOTE = ""


def sample_mandate(now_ts: int, tx_suffix: str) -> dict[str, Any]:
    """Valid Google AP2 v1 PaymentMandate (matches google-agentic-commerce/AP2 payment_mandate.py)."""
    return {
        "vct": "mandate.payment.1",
        "transaction_id": f"tx_ap2_20261211_{tx_suffix}",
        "payee": {
            "id": "merchant_cloud_data_api",
            "name": "Cloud Data API (Pinned Demo Merchant)",
            "website": "https://api.cloud-data-example.run.app",
        },
        "payment_amount": {
            "currency": "USD",
            "amount": 1200,  # $12.00 USD EXACT confirmed amount in ISO-4217 minor units (exponent 2)
        },
        "payment_instrument": {
            "id": "inst_usdc_base_treasury_01",
            "type": "x402.eip3009.usdc.base-sepolia",
            "description": "Base Sepolia TESTNET USDC (no real value) settlement rail bound to pre-action verdict decision_ref",
        },
        "risk_data": {
            "policy_profile": "gdg_essex_demo_strict_bounds",
            "require_independent_review": True,
        },
        "iat": now_ts - 60,
        "exp": now_ts + 3600,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Google ADK + AP2 pre-action gate demo.")
    ap.add_argument("--scenario", choices=["approved", "rejected"], required=True)
    ap.add_argument("--out", required=True, help="Output bundle directory")
    ap.add_argument("--review-url", default=os.environ.get("REVIEW_API", DEFAULT_REVIEW_URL))
    ap.add_argument("--bearer-env", default="INVINO_API_KEY", help="Env var holding Bearer token")
    args = ap.parse_args()

    now_ts = int(time.time())
    registry = json.loads(REGISTRY_PATH.read_text())
    mandate = sample_mandate(now_ts, f"{args.scenario}_{now_ts}")
    mandate_sig = sign_mandate_demo(mandate)
    trusted_issuers = {DEMO_ISSUER_PUBKEY}

    if args.scenario == "approved":
        tool_args = {
            "payee_id": "merchant_cloud_data_api",
            "payee_endpoint": "https://api.cloud-data-example.run.app/v1/query",
            "cloud_run_service": "projects/demo-gcp-project/locations/europe-west2/services/cloud-data-api",
            "amount_minor": 1200,  # $12.00 == the exact $12.00 AP2 PaymentMandate amount
            "currency": "USD",
        }
        req_body = {"dataset": "uk_company_filings_2026", "limit": 50}
    else:
        tool_args = {
            "payee_id": "merchant_unverified_proxy",
            "payee_endpoint": "https://unverified-thirdparty.example/pay",
            "cloud_run_service": "unknown-external-endpoint",
            "amount_minor": 4500,  # $45.00 != mandate amount + unpinned payee
            "currency": "USD",
        }
        req_body = {"dataset": "bulk_export", "limit": 5000}

    request = {
        "method": "POST",
        "url": tool_args["payee_endpoint"],
        "body_sha256": hashlib.sha256(canon(req_body)).hexdigest(),
    }
    ledger_db = Path(args.out) / "consumed_mandates.sqlite"
    if ledger_db.exists():
        ledger_db.unlink()

    res = evaluate_and_gate(
        mandate=mandate,
        mandate_sig=mandate_sig,
        trusted_issuers=trusted_issuers,
        registry=registry,
        tool_name="cloud_run_paid_api_call",
        agent_id="google_adk_procurement_agent",
        tool_args=tool_args,
        request=request,
        ledger_db=ledger_db,
        review_url=args.review_url,
        bearer_token=os.environ.get(args.bearer_env, ""),
        bundle_dir=args.out,
        request_body=req_body,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
