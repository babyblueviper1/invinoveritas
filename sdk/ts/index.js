/**
 * invinoveritas-verify — verify-before-pay / demand-a-proof primitives for the
 * x402 + agent-to-agent ecosystem (TypeScript/JavaScript).
 *
 * Make peer verification a DEFAULT, not an opt-in. The way browsers made "Not Secure"
 * a warning until HTTPS was table-stakes, an agent about to pay or rely on another agent
 * should check whether that counterparty carries a *verifiable* track record — and refuse
 * to silently trust an unverifiable one.
 *
 *   preflightVerify(providerUrl)   — before paying an x402 provider, check it advertises a
 *       verifiable track record (reads the x402-signals `verification` block on
 *       /.well-known/x402, falling back to the X-Verification-Handshake header). Returns a
 *       report with a human-readable trust flag — the "Not Secure" warning for payments.
 *
 *   verifyAttachedProof(proof)     — when an agent attaches a signed verdict proof to its
 *       output, confirm it is authentically the named verifier's — WITHOUT trusting the
 *       presenter (free, no-auth schnorr check against the published key). This is the call
 *       that makes peer verification real and ungameable.
 *
 *   verifyProofLocal(proof)        — verify a proof OFFLINE, recomputing the NIP-01 event id and the
 *       BIP-340 schnorr signature against the published key on YOUR machine. No API call, no trust in
 *       us at all — the trustless path. (verifyAttachedProof is the convenient online equivalent.)
 *
 * Convention: x402-signals verification signal (github.com/sF1nX/x402-signals/issues/2).
 * Reference provider (block + header are live): https://api.babyblueviper.com
 * The online primitives (discover/preflight/verifyAttachedProof) use only global fetch (Node 18+,
 * browsers, workers). verifyProofLocal adds OFFLINE verification via @noble/curves (audited).
 */
import { schnorr } from "@noble/curves/secp256k1";
import { sha256 } from "@noble/hashes/sha256";

export const DEFAULT_VERIFIER = "https://api.babyblueviper.com";
const HANDSHAKE_HEADER = "x-verification-handshake";

// invinoveritas's published verifier key (x-only hex). Re-derive any time:
// GET https://api.babyblueviper.com/.well-known/agent-handshake → verifier_pubkey.
export const PUBLISHED_PUBKEY = "6786e18a864893a900bd9858e650f67ccc3513f248fed374b591e2ff6922fbb7";
const PROOF_KIND = 30078;
const SCHEMA_PREFIX = "invinoveritas.";

/** @param {string} value @returns {Record<string,string>} */
function parseHandshakeHeader(value) {
  /** @type {Record<string,string>} */
  const out = {};
  for (const part of (value || "").split(";")) {
    const p = part.trim();
    const i = p.indexOf("=");
    if (i > 0) out[p.slice(0, i).trim()] = p.slice(i + 1).trim();
  }
  return out;
}

async function _fetch(url, opts, timeout) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), (timeout || 10) * 1000);
  try {
    return await fetch(url, { ...(opts || {}), signal: ctrl.signal });
  } finally {
    clearTimeout(t);
  }
}

/**
 * Return the provider's verification pointer, or null if it advertises none.
 * @param {string} providerUrl
 * @param {number} [timeout] seconds
 * @returns {Promise<Object|null>}
 */
export async function discoverVerification(providerUrl, timeout = 10) {
  const base = providerUrl.replace(/\/+$/, "");
  // 1) the structured x402-signals verification block
  try {
    const r = await _fetch(`${base}/.well-known/x402`, {}, timeout);
    if (r.ok) {
      const body = await r.json();
      const block = body && body.verification;
      if (block && typeof block === "object" && block.pubkey) return { ...block };
    }
  } catch (_) { /* fall through */ }
  // 2) the header beacon (present on every response of a conforming provider)
  try {
    const r = await _fetch(`${base}/`, {}, timeout);
    const hv = r.headers.get(HANDSHAKE_HEADER);
    if (hv) {
      const kv = parseHandshakeHeader(hv);
      if (kv.verify) {
        return {
          scheme: kv.scheme || "handshake.header",
          verify_endpoint: kv.verify,
          handshake: kv.handshake,
          track_record: kv.ledger,
          pubkey: kv.pubkey, // may be absent on the header form
        };
      }
    }
  } catch (_) { /* fall through */ }
  return null;
}

/**
 * @typedef {Object} VerificationReport
 * @property {string} providerUrl
 * @property {boolean} hasSignal
 * @property {string} trustFlag
 * @property {"pay"|"caution"|"review"} recommend
 * @property {string=} pubkey
 * @property {string=} verifyEndpoint
 * @property {string=} trackRecordUrl
 * @property {Object} trackRecord
 * @property {string} detail
 * @property {boolean} ok
 */

/**
 * Check whether an x402 provider carries a verifiable track record BEFORE you pay it.
 * @param {string} providerUrl
 * @param {{require?: boolean, timeout?: number}} [opts]
 * @returns {Promise<VerificationReport>}
 */
export async function preflightVerify(providerUrl, opts = {}) {
  const { require: req = false, timeout = 10 } = opts;
  const block = await discoverVerification(providerUrl, timeout);
  if (!block) {
    if (req) throw new Error(`preflightVerify: ${providerUrl} has no verifiable track record`);
    return {
      providerUrl, hasSignal: false, trustFlag: "⚠ no verifiable track record",
      recommend: "caution", trackRecord: {}, ok: false,
      detail: "Provider advertises no x402-signals verification block or handshake header. " +
              "You would be trusting it on assertion alone.",
    };
  }
  let summary = {};
  if (block.track_record) {
    try {
      const r = await _fetch(block.track_record, {}, timeout);
      if (r.ok) {
        const d = await r.json();
        const tr = (d && d.track_record) || {};
        summary = {
          entries: d.count ?? d.ledger_entries,
          wins: tr.wins, losses: tr.losses,
          winRatePct: tr.win_rate_pct, settled: tr.live_trades_closed,
        };
      }
    } catch (_) { /* best-effort */ }
  }
  const showsLosses = Number.isInteger(summary.losses) && summary.losses > 0;
  const recommend = showsLosses ? "pay" : "review";
  const trustFlag = showsLosses
    ? "✓ verifiable track record"
    : "✓ verification signal (verify the record yourself)";
  return {
    providerUrl, hasSignal: true, trustFlag, recommend,
    pubkey: block.pubkey, verifyEndpoint: block.verify_endpoint,
    trackRecordUrl: block.track_record, trackRecord: summary,
    ok: recommend !== "caution",
    detail: "Recompute it yourself: " + (block.recompute ||
      "verify each entry's signature against pubkey; outcomes settle where the issuer can't edit them."),
  };
}

/**
 * Confirm a signed verdict proof an agent attached to its output is authentic — WITHOUT
 * trusting the presenter. Free, no-auth schnorr check against the verifier's published key.
 * @param {Object} proof signed event {id,pubkey,created_at,kind,tags,content,sig}
 * @param {{verifyEndpoint?: string, expectedPubkey?: string, timeout?: number}} [opts]
 * @returns {Promise<Object>} result; `valid` is the authenticity boolean
 */
export async function verifyAttachedProof(proof, opts = {}) {
  const { verifyEndpoint, expectedPubkey, timeout = 10 } = opts;
  const endpoint = verifyEndpoint || `${DEFAULT_VERIFIER}/verify-proof`;
  let result;
  try {
    const r = await _fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event: proof }),
    }, timeout);
    result = await r.json();
  } catch (e) {
    result = { valid: false, error: String((e && e.message) || e) };
  }
  if (expectedPubkey && result && result.valid) {
    const signer = (proof && proof.pubkey) || result.pubkey;
    if (signer !== expectedPubkey) {
      return { valid: false, error: "signature valid but signer != expectedPubkey", signer, expected: expectedPubkey };
    }
  }
  return result;
}

function _toHex(bytes) {
  return Array.from(bytes).map((b) => b.toString(16).padStart(2, "0")).join("");
}

// 2026-09-23 (real cross-language parity gap, found by MattyIceMatrix on trustless-ai/recompute-kit#48):
// an integral-valued float literal in the raw JSON source (e.g. "created_at":1781569676.0) is
// indistinguishable from the int 1781569676 once JSON.parse has run -- JS has no separate int/float
// type, so Number.isSafeInteger(1781569676.0) is true. Python's json.loads DOES keep the distinction
// (type(x) is int vs float) and services/proof_signing.py's verifier already rejects the float case on
// that type check -- so a proof our Python verifier fails could pass here. No forgery is possible either
// way (the hash is computed from the already-coerced value, identical regardless of which literal form
// produced it) -- this closes a STRICTNESS/parity gap between the two published verifiers, not a security
// hole.
//
// History (kept so the design isn't re-tried): v1 was a whole-string regex (matched the FIRST
// "created_at" occurrence anywhere, so a decoy NESTED key bypassed it). v2 added depth-tracking to fix
// that, but still (a) matched the FIRST depth-1 occurrence, not JSON's own LAST-KEY-WINS for duplicate
// top-level keys, and (b) string-compared the literal key spelling, so a key name written with a
// unicode escape (valid JSON, decodes to the same string) was invisible to it. Two real review rounds
// found a genuine bypass each time -- the right fix is an actual minimal JSON tokenizer for this one
// job, not another patch to a heuristic scan.
//
// _topLevelRawNumberLiterals: given a raw JSON object's source text, returns {key: rawNumericLiteralText}
// for every TOP-LEVEL member whose value is a bare number -- decoding string-key escapes and applying
// JSON's last-key-wins semantics for duplicates, matching JSON.parse's own actual behavior exactly.
// Not a general parser: nested object/array VALUES are skipped over (their contents never matter here).
function _topLevelRawNumberLiterals(rawText) {
  const out = {};
  if (typeof rawText !== "string") return out;
  const n = rawText.length;
  let i = 0;
  const skipWs = () => { while (i < n && /\s/.test(rawText[i])) i++; };
  const readString = () => {
    i++; // opening quote
    let s = "";
    while (i < n) {
      const c = rawText[i];
      if (c === '"') { i++; return s; }
      if (c === "\\") {
        const esc = rawText[i + 1];
        if (esc === "u") { s += String.fromCharCode(parseInt(rawText.slice(i + 2, i + 6), 16)); i += 6; continue; }
        const map = { '"': '"', "\\": "\\", "/": "/", b: "\b", f: "\f", n: "\n", r: "\r", t: "\t" };
        s += map[esc] !== undefined ? map[esc] : esc; i += 2; continue;
      }
      s += c; i++;
    }
    return s; // unterminated string (malformed input) -- caller's downstream checks handle malformed events
  };
  const skipValue = () => {
    skipWs();
    const c = rawText[i];
    if (c === '"') { readString(); return null; }
    if (c === "{" || c === "[") {
      const open = c, close = c === "{" ? "}" : "]";
      let depth = 0, inStr = false, esc = false;
      do {
        const ch = rawText[i];
        if (inStr) {
          if (esc) esc = false;
          else if (ch === "\\") esc = true;
          else if (ch === '"') inStr = false;
        } else if (ch === '"') { inStr = true; }
        else if (ch === open) depth++;
        else if (ch === close) depth--;
        i++;
      } while (i < n && depth > 0);
      return null;
    }
    if (rawText.startsWith("true", i)) { i += 4; return null; }
    if (rawText.startsWith("false", i)) { i += 5; return null; }
    if (rawText.startsWith("null", i)) { i += 4; return null; }
    const m = rawText.slice(i).match(/^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/);
    if (!m) { i++; return null; } // malformed; advance defensively, never hang
    i += m[0].length;
    return m[0];
  };
  skipWs();
  if (rawText[i] !== "{") return out;
  i++; // opening brace of the top-level object
  skipWs();
  if (rawText[i] === "}") return out;
  while (i < n) {
    skipWs();
    if (rawText[i] !== '"') break; // malformed; stop rather than loop forever
    const key = readString();
    skipWs();
    if (rawText[i] !== ":") break;
    i++; // colon
    const lit = skipValue();
    out[key] = lit; // last-key-wins: a later duplicate key overwrites the earlier entry, matching JSON.parse
    skipWs();
    if (rawText[i] === ",") { i++; continue; }
    break;
  }
  return out;
}

// True = written as a plain JSON integer, false = written as a float/exponent literal, null = not a
// number at all (missing key, or the value was a string/object/etc) at the TOP level. Exported (despite
// the underscore) so test.mjs can unit-test the tokenizer directly, independent of verifyProofLocal's
// correspondence check -- see test.mjs for why that separation matters.
export function _rawIntegerLiteral(rawText, key) {
  const lit = _topLevelRawNumberLiterals(rawText)[key];
  if (lit === undefined || lit === null) return null;
  return !/[.eE]/.test(lit);
}

/** decision_ref == sha256(JCS({field: value})) over the fields the signed content lists; absent fields count as null. */
export function decisionRefOk(body) {
  const fields = body && body.decision_ref_preimage_fields;
  if (!Array.isArray(fields) || !fields.length || !fields.every((f) => typeof f === "string")) return false;
  const jcs = (v) => Array.isArray(v) ? `[${v.map(jcs).join(",")}]`
    : v && typeof v === "object" ? `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${jcs(v[k])}`).join(",")}}`
    : JSON.stringify(v);
  const val = (f) => (Object.prototype.hasOwnProperty.call(body, f) ? body[f] : null);
  const raw = `{${[...new Set(fields)].sort().map((f) => `${JSON.stringify(f)}:${jcs(val(f))}`).join(",")}}`;
  return `sha256:${_toHex(sha256(new TextEncoder().encode(raw)))}` === body.decision_ref;
}

/**
 * Recompute the canonical NIP-01 event id from a signed event's fields.
 * @param {Object} ev @returns {string} hex id
 */
export function nostrEventId(ev) {
  // STRICT NIP-01 (2026-09-21, pipavlo82 on trustless-ai/recompute-kit#48): hash EXACTLY the supplied typed/cased values, no
  // String()/Number()/toLowerCase() normalization. A string created_at/kind or an uppercase pubkey is not the object that was signed.
  const tags = ev.tags === undefined ? [] : ev.tags;
  if (typeof ev.pubkey !== 'string' || !/^[0-9a-f]{64}$/.test(ev.pubkey)) throw new Error('pubkey must be 64 lowercase hex characters');
  if (!Number.isSafeInteger(ev.created_at) || !Number.isSafeInteger(ev.kind)) throw new Error('created_at and kind must be JSON integers');
  if (!Array.isArray(tags) || typeof ev.content !== 'string') throw new Error('tags must be an array and content a string');
  const serial = JSON.stringify([0, ev.pubkey, ev.created_at, ev.kind, tags, ev.content]);
  return _toHex(sha256(new TextEncoder().encode(serial)));
}

/**
 * Verify an invinoveritas proof OFFLINE — recompute the event id, BIP-340 schnorr-check it against the
 * published key, confirm authorship + proof shape — entirely on your machine, with no API call and no
 * trust in us. Never throws; returns { valid, checks, ... }. From 1.1.5 a stated
 * decision_ref is rebuilt from the signed content. The online /verify-proof runs these checks and a few more (field
 * registry, freshness, companion signature), so it can refuse a proof this accepts.
 * @param {Object} proof signed event {id,pubkey,created_at,kind,tags,content,sig}
 * @param {{expectedPubkey?: string, rawText?: string}} [opts] rawText: the exact source text `proof` was
 *   parsed from (before JSON.parse) -- when given, catches a created_at/kind written as a non-integer
 *   literal (e.g. 1781569676.0) that JSON.parse would otherwise silently coerce to a safe integer.
 *   Omitting it leaves behavior identical to before this option existed (fully backward compatible).
 * @returns {{valid: boolean, checks: Object, issued_by_invinoveritas: boolean, published_pubkey: string}}
 */
export function verifyProofLocal(proof, opts = {}) {
  const pin = (opts.expectedPubkey || PUBLISHED_PUBKEY || "").trim().toLowerCase();
  const checks = {
    id_integrity: false, signature_valid: false,
    issued_by_invinoveritas: false, is_proof_event: false,
    strict_json_literals: true,
  };
  const out = {
    valid: false, checks, published_pubkey: PUBLISHED_PUBKEY, issued_by_invinoveritas: false,
    // Independent /review, 2026-09-23: "strict_json_literals: true" alone cannot distinguish "checked
    // and passed" from "never checked" (rawText omitted) -- kept OUTSIDE `checks` on purpose (checks
    // feeds `Object.values(checks).every(Boolean)` for `valid`; this flag must never affect that).
    strict_json_literals_checked: false,
    how_to_verify: "Recompute id = sha256(JSON [0,pubkey,created_at,kind,tags,content]); schnorr-verify " +
      "sig over it vs pubkey; confirm pubkey == published_pubkey. NIP-01.",
  };
  if (!proof || typeof proof !== "object") { out.error = "proof must be an object"; return out; }
  const content = proof.content ?? "";
  const tags = proof.tags ?? [];
  if (typeof content !== "string" || content.length > 65536) { out.error = "content too large/not a string"; return out; }
  if (!Array.isArray(tags) || tags.length > 256 || JSON.stringify(tags).length > 65536) { out.error = "tags too large"; return out; }
  for (const k of ["id", "pubkey", "created_at", "kind", "content", "sig"]) {
    if (proof[k] === undefined || proof[k] === null || proof[k] === "") { out.error = "missing required fields"; return out; }
  }
  if (typeof opts.rawText === "string") {
    // Independent /review, rounds 3+4, 2026-09-23: round 3 found nothing verified opts.rawText actually
    // corresponds to `proof`; round 4 found that comparing just created_at/kind is ITSELF forgeable --
    // an attacker (or a buggy caller) could pass rawText = '{"created_at":<real>,"kind":<real>}' with
    // every OTHER field unrelated, and the two-field check would call that "corresponding". The
    // cryptographically sound fix: reparsed.id must equal proof.id (same claimed identity) AND
    // nostrEventId(reparsed) must recompute to that SAME id (reparsed is internally self-consistent --
    // proves its own pubkey/created_at/kind/tags/content genuinely hash to that id, a SHA-256 preimage
    // binding, not a copyable string). Since proof.id is separately verified against nostrEventId(proof)
    // by the id_integrity check just below, this transitively proves reparsed and proof describe the
    // IDENTICAL logical event -- not just two coincidentally-matching scalar fields.
    //
    // DISCLOSED RESIDUAL LIMITATION (independent /review, round 5, 2026-09-23): nostrEventId hashes the
    // COERCED numeric value, so "1781569676" and "1781569676.0" produce the IDENTICAL id/signature --
    // this is exactly the semantic gap this whole feature exists to detect, so no cryptographic check
    // built from id/signature can ever fully bind rawText's literal SPELLING to the signed event. A
    // caller could substitute a differently-spelled-but-value-equal rawText and this correspondence
    // check would still call it corresponding. Real-world impact is narrow: this is a caller-side,
    // unsigned, self-reported check (not part of the signed proof, never relied on by a third party),
    // so the only party a substituted rawText could mislead is the caller itself -- there is no
    // attack surface against anyone else. Closing this fully needs a different, breaking API shape
    // (parse rawText INTERNALLY instead of accepting a separately-parsed proof object) -- a real,
    // scoped follow-up, not something to improvise as a 6th patch to the current shape.
    let corresponds = false;
    try {
      const reparsed = JSON.parse(opts.rawText);
      corresponds = !!reparsed && reparsed.id === proof.id
        && nostrEventId(reparsed).toLowerCase() === String(reparsed.id).toLowerCase();
    } catch (_) { corresponds = false; }
    if (corresponds) {
      const createdAtStrict = _rawIntegerLiteral(opts.rawText, "created_at");
      const kindStrict = _rawIntegerLiteral(opts.rawText, "kind");
      // Correspondence is confirmed, so a null (the tokenizer failed to find the literal despite a
      // matching reparse) is now treated as a FAILURE, not a pass -- no more "maybe it's just unusual
      // formatting" excuse once we know rawText genuinely parses to this exact proof.
      checks.strict_json_literals = createdAtStrict === true && kindStrict === true;
      out.strict_json_literals_checked = true;
    }
    // corresponds === false: leave strict_json_literals_checked at its false default -- we genuinely
    // could not check anything, so we make no claim either way.
  }
  try {
    checks.id_integrity = nostrEventId(proof).toLowerCase() === String(proof.id).toLowerCase();
    try {
      checks.signature_valid = schnorr.verify(String(proof.sig), String(proof.id), String(proof.pubkey));
    } catch (_) { checks.signature_valid = false; }
    checks.issued_by_invinoveritas = !!pin && String(proof.pubkey).trim().toLowerCase() === pin;
    let schema = "";
    try { schema = (JSON.parse(String(proof.content)).schema) || ""; } catch (_) { schema = ""; }
    checks.is_proof_event = Number.isSafeInteger(proof.kind) && proof.kind === PROOF_KIND
      && typeof schema === "string" && schema.startsWith(SCHEMA_PREFIX);
    // decision_ref, when the proof states one, is rebuilt from the signed content instead of being trusted.
    if (checks.is_proof_event) {
      const body = JSON.parse(proof.content);
      if (body.decision_ref != null && "decision_ref_preimage_fields" in body) checks.decision_ref_recomputes = decisionRefOk(body);
    }
  } catch (e) {
    out.error = `malformed event: ${e}`;
    return out;
  }
  out.issued_by_invinoveritas = checks.issued_by_invinoveritas;
  out.valid = Object.values(checks).every(Boolean);
  if (checks.signature_valid && checks.issued_by_invinoveritas && !checks.is_proof_event) {
    out.error = "authentically signed by invinoveritas, but NOT a verdict/action proof (wrong kind/schema).";
  }
  if (checks.id_integrity && checks.signature_valid && !checks.strict_json_literals) {
    out.error = "id and signature verify, but created_at/kind were written as non-integer JSON literals " +
      "(e.g. a float like 1781569676.0) -- the Python verifier rejects this; re-emit with plain integers.";
  }
  try { out.proof_payload = JSON.parse(proof.content); } catch (_) { out.proof_payload = null; }
  return out;
}

export default {
  DEFAULT_VERIFIER, PUBLISHED_PUBKEY,
  discoverVerification, preflightVerify, verifyAttachedProof, verifyProofLocal, nostrEventId, decisionRefOk,
};
