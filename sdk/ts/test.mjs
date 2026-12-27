/** Hermetic tests for invinoveritas-verify (mocked fetch) + an optional live smoke.
 *  Run:  node test.mjs           (hermetic)
 *        node test.mjs --live     (also hits the live reference provider)
 */
import assert from "node:assert";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import {
  decisionRefOk,
  preflightVerify, discoverVerification, verifyAttachedProof,
  verifyProofLocal, nostrEventId, _rawIntegerLiteral,
} from "./index.js";

const SAMPLE = JSON.parse(readFileSync(new URL("./sample_proof.json", import.meta.url)));
const clone = (o) => JSON.parse(JSON.stringify(o));

const realFetch = globalThis.fetch;
function mockFetch(routes) {
  globalThis.fetch = async (url, opts) => {
    for (const [match, resp] of routes) {
      if (url.includes(match)) {
        return {
          ok: resp.ok !== false,
          status: resp.status || 200,
          headers: { get: (k) => (resp.headers || {})[k.toLowerCase()] || null },
          json: async () => resp.json || {},
        };
      }
    }
    return { ok: false, status: 404, headers: { get: () => null }, json: async () => ({}) };
  };
}
function restore() { globalThis.fetch = realFetch; }

let passed = 0;
async function test(name, fn) {
  try { await fn(); passed++; console.log("  ✓", name); }
  catch (e) { console.error("  ✗", name, "\n   ", e.message); process.exitCode = 1; }
  finally { restore(); }
}

const BLOCK = {
  scheme: "verdict-proof.v1",
  verify_endpoint: "https://p.example/verify-proof",
  track_record: "https://p.example/ledger",
  pubkey: "abc123",
  recompute: "check each entry's sig against pubkey",
};
const LEDGER = { count: 26, track_record: { wins: 10, losses: 9, win_rate_pct: 52.6, live_trades_closed: 19 } };

await test("verified provider → recommend pay, losses present", async () => {
  mockFetch([["/.well-known/x402", { json: { verification: BLOCK } }], ["/ledger", { json: LEDGER }]]);
  const rep = await preflightVerify("https://p.example");
  assert.equal(rep.hasSignal, true);
  assert.equal(rep.pubkey, "abc123");
  assert.equal(rep.trackRecord.losses, 9);
  assert.equal(rep.recommend, "pay");
  assert.equal(rep.ok, true);
});

await test("no signal → caution + require throws", async () => {
  mockFetch([["/.well-known/x402", { json: {} }], ["/", { json: {} }]]);
  const rep = await preflightVerify("https://nope.example");
  assert.equal(rep.hasSignal, false);
  assert.equal(rep.recommend, "caution");
  await assert.rejects(() => preflightVerify("https://nope.example", { require: true }));
});

await test("discover falls back to handshake header", async () => {
  const hdr = "invinoveritas.verification.v1; verify=https://p.example/verify-proof; ledger=https://p.example/ledger";
  mockFetch([["/.well-known/x402", { json: {} }], ["/", { headers: { "x-verification-handshake": hdr } }]]);
  const block = await discoverVerification("https://p.example");
  assert.ok(block);
  assert.equal(block.verify_endpoint, "https://p.example/verify-proof");
});

await test("verifyAttachedProof catches wrong signer", async () => {
  mockFetch([["/verify-proof", { json: { valid: true } }]]);
  const res = await verifyAttachedProof({ pubkey: "WRONG" }, { expectedPubkey: "EXPECTED" });
  assert.equal(res.valid, false);
  assert.equal(res.expected, "EXPECTED");
});

await test("verifyAttachedProof passes authentic", async () => {
  mockFetch([["/verify-proof", { json: { valid: true } }]]);
  const res = await verifyAttachedProof({ pubkey: "EXPECTED" }, { expectedPubkey: "EXPECTED" });
  assert.equal(res.valid, true);
});

// ── OFFLINE verifier (verifyProofLocal) — no network, real proof fixture ──────────────────────────
await test("offline: real proof verifies (all four checks)", async () => {
  const r = verifyProofLocal(SAMPLE);
  assert.equal(r.valid, true);
  assert.ok(Object.values(r.checks).every(Boolean));
  assert.equal(r.issued_by_invinoveritas, true);
});

await test("offline: content tamper fails id_integrity", async () => {
  const ev = clone(SAMPLE); ev.content = ev.content.slice(0, -2) + "XY";
  const r = verifyProofLocal(ev);
  assert.equal(r.valid, false);
  assert.equal(r.checks.id_integrity, false);
});

await test("offline: sig tamper fails signature_valid", async () => {
  const ev = clone(SAMPLE); ev.sig = ev.sig.slice(0, -2) + (ev.sig.slice(-2) !== "00" ? "00" : "11");
  const r = verifyProofLocal(ev);
  assert.equal(r.valid, false);
  assert.equal(r.checks.signature_valid, false);
});

await test("offline: foreign key not ours", async () => {
  const ev = clone(SAMPLE); ev.pubkey = ev.pubkey.slice(0, -2) + (ev.pubkey.slice(-2) !== "00" ? "00" : "11");
  const r = verifyProofLocal(ev);
  assert.equal(r.valid, false);
  assert.equal(r.checks.issued_by_invinoveritas, false);
});

await test("offline: malformed never throws", async () => {
  for (const bad of [null, {}, { id: "x" }, 42, "s"]) assert.equal(verifyProofLocal(bad).valid, false);
});

await test("offline: event id recompute matches", async () => {
  assert.equal(nostrEventId(SAMPLE).toLowerCase(), String(SAMPLE.id).toLowerCase());
});

await test("offline: strict NIP-01 -- coerced-type fields must not verify", async () => {
  for (const [f, v] of [
    ["created_at", String(SAMPLE.created_at)], ["kind", String(SAMPLE.kind)],
    ["pubkey", SAMPLE.pubkey.toUpperCase()], ["created_at", SAMPLE.created_at + 0.5],
    ["kind", true], ["created_at", null],
  ]) {
    const ev = clone(SAMPLE); ev[f] = v;
    const r = verifyProofLocal(ev);
    assert.equal(r.valid, false, `${f}=${String(v)} verified`);
    assert.equal(r.checks.id_integrity, false);
  }
  assert.equal(verifyProofLocal(SAMPLE).valid, true);
});

await test("offline: cross-language divergence -- CLOSED via opts.rawText (2026-09-23)", async () => {
  // Found by MattyIceMatrix (trustless-ai/recompute-kit#48, testing the PUBLISHED 0.4.1/1.1.2 packages, not just source review):
  // raw JSON `"created_at": 1781569676.0` -- Python's json.loads keeps it a float, so it correctly fails strict-typing and rejects.
  // JS's JSON.parse collapses 1781569676.0 to the plain number 1781569676; Number.isSafeInteger() then passes, and re-serializing
  // it (JSON.stringify) also drops the ".0", so the recomputed hash matches the original signed bytes. Same input bytes, different
  // verdict per language. Impact was always low (the hashed value is identical either way, nothing forged ever verified) but it
  // was a real, disclosed parity gap. Root cause: verifyProofLocal/nostrEventId take an ALREADY-PARSED object -- by the time this
  // library sees the value, the raw literal's int-vs-float distinction is already gone. Closed via opts.rawText: pass the exact
  // source text alongside the parsed object and it catches the decimal-point literal the parsed object alone cannot show.
  //
  // Real bug found fixing this test: the original replace() used a no-space pattern (`"created_at":${...}`) but this file's
  // actual JSON has a space after the colon (`"created_at": ${...}`) -- the replace was a silent no-op, so this test was
  // ALWAYS re-verifying the genuine untouched proof and never actually exercised the divergence it claimed to test. Fixed.
  const rawSource = readFileSync(new URL("./sample_proof.json", import.meta.url), "utf8");
  const rawTextFloat = rawSource.replace(`"created_at": ${SAMPLE.created_at}`, `"created_at": ${SAMPLE.created_at}.0`);
  assert.notEqual(rawTextFloat, rawSource, "test setup: the literal was not actually rewritten -- fix the replace pattern");
  const parsed = JSON.parse(rawTextFloat);
  assert.equal(Number.isSafeInteger(parsed.created_at), true, "JS collapses the .0 literal into a safe integer, as expected");

  // Without rawText: unchanged from before this fix -- every existing caller that never had a raw string is unaffected.
  assert.equal(verifyProofLocal(parsed).valid, true, "backward compat: no rawText means the divergence is still unchecked");
  assert.equal(verifyProofLocal(parsed).checks.strict_json_literals, true, "defaults to true (unchecked) with no rawText");

  // With rawText: the divergence is now caught -- this proof correctly fails, matching Python's behavior.
  const withRaw = verifyProofLocal(parsed, { rawText: rawTextFloat });
  assert.equal(withRaw.checks.strict_json_literals, false, "rawText must catch the decimal-point created_at literal");
  assert.equal(withRaw.valid, false, "closed: with rawText, JS now rejects this exactly like Python does");
  assert.equal(withRaw.checks.id_integrity, true, "id_integrity itself is unaffected -- same coerced value either way");

  // A genuinely strict proof's own real raw text must still verify with rawText supplied.
  assert.equal(verifyProofLocal(SAMPLE, { rawText: rawSource }).valid, true);
});

await test("offline: strict_json_literals_checked distinguishes unchecked from checked-and-passed", async () => {
  const r1 = verifyProofLocal(SAMPLE);
  assert.equal(r1.strict_json_literals_checked, false, "no rawText -> not checked");
  const r2 = verifyProofLocal(SAMPLE, { rawText: JSON.stringify(SAMPLE) });
  assert.equal(r2.strict_json_literals_checked, true, "rawText given -> checked (and passed here)");
});

// These three test the TOKENIZER (_rawIntegerLiteral) directly, not through verifyProofLocal --
// deliberately so, since these fixtures mutate raw-text CONTENT in ways that would change a real
// event's true hash, which the round-3/4 correspondence check (tested separately below) correctly
// refuses to trust. Testing the tokenizer in isolation is also simply the more precise way to test it.
await test("_rawIntegerLiteral: a NESTED same-name key must not be mistaken for the real top-level field", async () => {
  // Independent /review finding, 2026-09-23: the first cut used a whole-string regex, matching the FIRST
  // occurrence of "created_at" regardless of nesting depth -- a decoy nested key before the real
  // top-level one would have silently bypassed the check.
  const rawSource = readFileSync(new URL("./sample_proof.json", import.meta.url), "utf8");
  const decoyRaw = rawSource.replace("{", '{"decoy":{"created_at":1,"kind":1},', 1);
  assert.ok(decoyRaw.includes('{"created_at":1,"kind":1}'), "test setup: decoy was not actually inserted");
  assert.equal(_rawIntegerLiteral(decoyRaw, "created_at"), true, "the real top-level integer created_at must still be found, not the nested decoy");

  const decoyPlusRealFloat = decoyRaw.replace(`"created_at": ${SAMPLE.created_at}`, `"created_at": ${SAMPLE.created_at}.0`);
  assert.equal(_rawIntegerLiteral(decoyPlusRealFloat, "created_at"), false, "the real top-level float must still be caught even with a decoy nested integer present");
});

await test("_rawIntegerLiteral: duplicate top-level keys use JSON's own last-wins, not first-found", async () => {
  // Independent /review finding, round 2, 2026-09-23: the depth-aware scanner (v2) still returned on the
  // FIRST depth-1 match, but JSON.parse uses the LAST duplicate key's value. The tokenizer applies
  // last-wins directly by construction.
  const rawSource = readFileSync(new URL("./sample_proof.json", import.meta.url), "utf8");
  const dup = rawSource.replace(`"created_at": ${SAMPLE.created_at}`,
    `"created_at": ${SAMPLE.created_at}, "created_at": ${SAMPLE.created_at}.0`);
  assert.equal(JSON.parse(dup).created_at, SAMPLE.created_at, "sanity: JS resolves the duplicate to the later value");
  assert.equal(_rawIntegerLiteral(dup, "created_at"), false, "the LATER (float) duplicate must decide the check, matching JSON.parse");
});

await test("_rawIntegerLiteral: a unicode-escaped key name is decoded, not string-compared literally", async () => {
  // Independent /review finding, round 2, 2026-09-23: "\\u0063reated_at" is valid JSON that decodes to
  // the key "created_at" -- a literal string search for the spelling "created_at" never finds it.
  const rawSource = readFileSync(new URL("./sample_proof.json", import.meta.url), "utf8");
  const escapedKeyRaw = rawSource.replace('"created_at":', '"\\u0063reated_at":')
    .replace(`${SAMPLE.created_at}`, `${SAMPLE.created_at}.0`);
  assert.equal(JSON.parse(escapedKeyRaw).created_at, SAMPLE.created_at, "sanity: the escaped key really does decode to created_at");
  assert.equal(_rawIntegerLiteral(escapedKeyRaw, "created_at"), false, "the escaped key name must still be found and its float literal caught");
});

await test("offline: a rawText that does not correspond to proof is UNCHECKED, not silently trusted", async () => {
  // Independent /review finding, round 3, 2026-09-23: nothing previously verified rawText actually
  // matches the proof being checked -- a caller passing a strict-looking rawText for a DIFFERENT
  // document made the whole check meaningless. Must not silently pass (nor silently fail) in that case.
  const unrelatedRawText = JSON.stringify({ created_at: 1, kind: 1 }); // valid, strict, but UNRELATED
  const r = verifyProofLocal(SAMPLE, { rawText: unrelatedRawText });
  assert.equal(r.strict_json_literals_checked, false, "mismatched rawText must not be reported as checked");
  assert.equal(r.checks.strict_json_literals, true, "default (unchecked) value, not a claim either way");
  assert.equal(r.valid, true, "a genuinely valid proof must still verify when rawText is unusable/mismatched");

  const notJson = "this is not JSON at all {{{";
  const r2 = verifyProofLocal(SAMPLE, { rawText: notJson });
  assert.equal(r2.strict_json_literals_checked, false, "unparseable rawText must not be reported as checked");
  assert.equal(r2.valid, true);
});

await test("offline: matching created_at/kind alone is NOT sufficient correspondence (round 4)", async () => {
  // Independent /review finding, round 4, 2026-09-23: round 3's fix compared only created_at/kind --
  // an attacker (or buggy caller) could pass rawText whose created_at/kind happen to match the real
  // proof while every OTHER field (pubkey, tags, content, id) is completely unrelated. The fix requires
  // rawText's own id to match AND to be a genuine self-consistent hash of rawText's other fields.
  const decoyRawWithMatchingScalarsOnly = JSON.stringify({
    id: "0".repeat(64), pubkey: SAMPLE.pubkey, created_at: SAMPLE.created_at, kind: SAMPLE.kind,
    tags: [], content: "totally different content, not the real proof at all",
  });
  const r = verifyProofLocal(SAMPLE, { rawText: decoyRawWithMatchingScalarsOnly });
  assert.equal(r.strict_json_literals_checked, false,
    "matching created_at/kind alone must not be treated as correspondence -- the id must be a genuine hash of the WHOLE decoy, and must equal SAMPLE.id");
  assert.equal(r.valid, true, "SAMPLE itself is still genuinely valid regardless of the unusable rawText");
});

await test("decision_ref is rebuilt from the signed content, not trusted", () => {
  const body = { verdict: "approve", verified_at: 1, decision_ref_preimage_fields: ["verified_at", "verdict", "absent"] };
  body.decision_ref = "sha256:" + createHash("sha256").update('{"absent":null,"verdict":"approve","verified_at":1}').digest("hex");
  assert.equal(decisionRefOk(body), true);
  assert.equal(decisionRefOk({ ...body, decision_ref: "sha256:" + "5e".repeat(32) }), false);
  assert.equal(decisionRefOk({ ...body, verdict: "reject" }), false);
  assert.equal(decisionRefOk({ ...body, decision_ref_preimage_fields: [] }), false);
});

if (process.argv.includes("--live")) {
  await test("LIVE: preflight our own reference provider", async () => {
    const rep = await preflightVerify("https://api.babyblueviper.com");
    assert.equal(rep.ok, true);
    assert.ok(rep.trackRecord.entries > 0);
    console.log("    live:", rep.trustFlag, JSON.stringify(rep.trackRecord));
  });
}

console.log(`\n${passed} passed`);
