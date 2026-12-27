# invinoveritas-verify

**Verify before you pay.** Primitives that make peer verification a *default* in x402 / agent-to-agent commerce — the way browsers made "Not Secure" a warning until HTTPS was table-stakes. Verify a proof **online** (one call to the verifier) or **fully offline** (recompute it yourself, trusting no one — not even us).

```bash
npm install invinoveritas-verify
```

```js
import { preflightVerify, verifyAttachedProof } from "invinoveritas-verify";

// Before paying an x402 provider, check it carries a VERIFIABLE track record:
const rep = await preflightVerify("https://some-agent-service.example");
if (rep.recommend === "caution") {
  console.warn(rep.trustFlag);        // "⚠ no verifiable track record" — trusting on assertion alone
} else {
  console.log(rep.trustFlag, rep.trackRecord);  // "✓ verifiable track record" {entries, wins, losses, ...}
}
// preflightVerify(url, { require: true }) hard-gates a pay flow: throws on an unverifiable provider.

// When an agent attaches a signed verdict proof to its output, confirm it's authentic
// WITHOUT trusting the presenter (free, no-auth schnorr check against the published key):
const res = await verifyAttachedProof(proofEvent, { expectedPubkey: "<their published key>" });
if (!res.valid) throw new Error("unverifiable output");   // valid-but-wrong-signer is caught too

// Or verify the SAME proof OFFLINE — no network, no API, no trust in us. Recomputes the NIP-01 event
// id + BIP-340 schnorr signature against the published key on your machine. A stated decision_ref is rebuilt too (1.1.5+).
import { verifyProofLocal } from "invinoveritas-verify";
const local = verifyProofLocal(proofEvent);   // { valid, checks: { id_integrity, signature_valid, issued_by_invinoveritas, is_proof_event, strict_json_literals, decision_ref_recomputes? } }
if (!local.valid) throw new Error("proof did not verify locally");

// If you have the exact raw text the proof was parsed from (not just the parsed object), pass it as
// rawText for a stricter check that also rejects a created_at/kind written as a non-integer JSON
// literal (see "cross-language divergence" below). Omitting it leaves behavior unchanged.
const strict = verifyProofLocal(proofEvent, { rawText: rawProofText });
```

> **Online vs offline.** `verifyAttachedProof` is the convenient path (one call to the verifier).
> `verifyProofLocal` is the *trustless* path — you run the checks yourself, so you depend
> on neither our uptime nor our honesty. That's "recomputable, not a score" in your hands.

## What it reads

A provider advertises a verifiable track record via the [x402-signals](https://github.com/sF1nX/x402-signals) `verification` block on its `/.well-known/x402` (or the `X-Verification-Handshake` response header):

```json
"verification": {
  "scheme": "verdict-proof.v1",
  "verify_endpoint": "https://provider/verify-proof",
  "track_record": "https://provider/ledger",
  "pubkey": "<key every entry/proof verifies against>",
  "recompute": "verify each entry's signature against pubkey; outcomes settle where the issuer can't edit them; wins AND losses both published."
}
```

`preflightVerify` reads it and summarizes the record; `verifyAttachedProof` checks a proof against the verifier's `/verify-proof` (free, no-auth) and rejects a valid signature from the wrong signer. The norm both ways: **demand a proof on what you receive, attach one to what you ship.**

Live reference provider (serves the block + header + `/verify-proof` + a public `/ledger`): `https://api.babyblueviper.com`.

## API

- `preflightVerify(url, { require?, timeout? })` → `VerificationReport` (`{ hasSignal, trustFlag, recommend, pubkey, trackRecord, ok, ... }`)
- `verifyAttachedProof(proof, { verifyEndpoint?, expectedPubkey?, timeout? })` → `{ valid, ... }` (online)
- `verifyProofLocal(proof, { expectedPubkey?, rawText? })` → `{ valid, checks{...}, issued_by_invinoveritas, ... }` (offline, no network)
- `discoverVerification(url, timeout?)` → the raw verification block or `null`
- `nostrEventId(event)` → recompute a signed event's canonical NIP-01 id
- `PUBLISHED_PUBKEY` → the reference verifier's key (re-derive: `GET /.well-known/agent-handshake`)

Node 18+ / browsers / workers. The online primitives use global `fetch`; `verifyProofLocal` uses [`@noble/curves`](https://github.com/paulmillr/noble-curves) (audited) for the schnorr check. Ships typed (`index.d.ts`). MIT.

**Cross-language divergence — closed 2026-09-23 via `opts.rawText`:** `verifyProofLocal`/`nostrEventId` take an already-`JSON.parse`'d object by default, so by the time this library sees a value, JS's parser has already collapsed an integral-valued float literal (e.g. `1781569676.0`) into a plain safe integer — indistinguishable from `1781569676`. The Python package (`invinoveritas-verify` on PyPI) sees the raw text and correctly rejects the float. Pass the exact source text as `opts.rawText` and `verifyProofLocal` now catches the same divergence (`checks.strict_json_literals`) — omit it and behavior is exactly as before (fully backward compatible; every existing caller that only ever had a parsed object is unaffected). `rawText` is verified to re-parse to a genuinely self-consistent event whose id matches `proof`'s (`strict_json_literals_checked` tells you whether that verification — and the scan — actually ran; a mismatched or unparseable `rawText` is reported as unchecked, never as a silent pass or fail). Disclosed residual limitation: since the event id/signature are computed over the *coerced* numeric value, no cryptographic check can fully bind `rawText`'s exact literal spelling to the signed event — a caller could in principle substitute a differently-spelled-but-value-equal `rawText`. This only matters caller-side (it's an unsigned, local check never relied on by a third party); closing it fully needs a different API shape (parsing `rawText` internally rather than accepting a separate `proof` object), tracked as a real follow-up, not attempted here. Same signed bytes hash identically either way regardless, so nothing forged ever verified even before this fix — this always was a verdict-parity gap on an edge case, not a security issue. Tested in `test.mjs` ("cross-language divergence -- CLOSED via opts.rawText"). Found by an external reviewer testing the published packages directly; thank you.
