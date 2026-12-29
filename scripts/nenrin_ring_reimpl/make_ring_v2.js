#!/usr/bin/env node
// Second implementation (Node.js, no dependencies) of the nenrin-ring-v1 builder, for months from 2026-08 on,
// including the ring chain, the witness records and the conduct-v1.1 columns.
//
// Provenance, stated plainly: make_ring.js in this directory rebuilt the August rings and is left as it was.
// This file was written while reading Toshikatsu Oga's scripts/make_ring.py in
// ogasurfproject-jpg/mcp-conduct-register at commit 8471de8. It is a second implementation in another language.
// It is NOT a clean-room one: a rule that make_ring.py misreads from the specification is repeated here, so
// agreement shows that the published bytes follow from the published inputs, not that the rules are the right ones.
//
//   node make_ring_v2.js <register directory>                   rebuild every published ring under its own columns, compare bytes
//   node make_ring_v2.js <register directory> --columns v1      the same, with every ring under the v1 columns
//   node make_ring_v2.js <register directory> --columns v1.1    print the sha256 of every ring under the v1.1 columns
//   ... --out DIR                                               also write the rebuilt rings to DIR/<slug>/<month>.json
"use strict";
const fs = require("fs"), path = require("path"), crypto = require("crypto");

const V11_FROM = "2026-09";
const GATE = { name: "gate.horizonshield.dev", vantage: "cloudflare-worker" };
const OP_DOMAINS = ["horizonshield.dev", "the-horizons-innovation.com", "ogasurfproject-jpg.github.io"];
const OP_NAMES = ["horizon shield", "toshikatsu oga", "gate.horizonshield.dev", "gate-az.horizonshield.dev"];
const WALK = "a2a-conduct-walk-v1: ";

const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");
const isObj = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
const read = (p) => new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(fs.readFileSync(p));
const inMonth = (at, m) => typeof at === "string" && at.slice(0, 7) === m;
const die = (m) => { throw new Error(m); };
// Compare by code point, as Python does. JavaScript's < compares UTF-16 units, which differs above U+FFFF.
function cmp(a, b) {
  const x = Array.from(a), y = Array.from(b), n = Math.min(x.length, y.length);
  for (let i = 0; i < n; i++) if (x[i] !== y[i]) return x[i].codePointAt(0) - y[i].codePointAt(0);
  return x.length - y.length;
}
const cmpAll = (a, b) => { for (let i = 0; i < a.length; i++) { const c = cmp(a[i], b[i]); if (c) return c; } return 0; };
const uniq = (a) => Array.from(new Set(a)).sort(cmp);
const sorted = (x) => Array.isArray(x) ? x.map(sorted)
  : isObj(x) ? new Map(Object.keys(x).sort(cmp).map((k) => [k, sorted(x[k])])) : x;
// Written out by hand: a JavaScript object would move integer-like keys to the front.
function dump(x, pad = "") {
  const deep = pad + "  ";
  if (Array.isArray(x)) return x.length ? "[\n" + x.map((v) => deep + dump(v, deep)).join(",\n") + "\n" + pad + "]" : "[]";
  if (x instanceof Map) return x.size
    ? "{\n" + [...x].map(([k, v]) => deep + JSON.stringify(k) + ": " + dump(v, deep)).join(",\n") + "\n" + pad + "}" : "{}";
  return JSON.stringify(x);
}
const ringBytes = (r) => Buffer.from(dump(sorted(r)) + "\n", "utf-8");
const canonical = (x) => { const f = (v) => Array.isArray(v) ? "[" + v.map(f).join(",") + "]"
  : v instanceof Map ? "{" + [...v].map(([k, w]) => JSON.stringify(k) + ":" + f(w)).join(",") + "}" : JSON.stringify(v); return f(sorted(x)); };

function normalise(w) {
  if (!isObj(w)) return null;
  if (isObj(w.record) && !("record_canonical" in w)) w = { ...w.record, sha: w.record.sha || w.sha };
  if (isObj(w.witness) && w.at) return w;
  let walk = w.record_canonical;
  if (typeof walk === "string") { try { walk = JSON.parse(walk); } catch { walk = null; } }
  if (!isObj(walk)) walk = {};
  let id = isObj(walk.witness) && Object.keys(walk.witness).length ? walk.witness : null;
  if (!id) { if (!w.witness_name) return null; id = { name: w.witness_name, vantage: w.vantage || "" }; }
  const nodes = Array.isArray(walk.nodes) ? walk.nodes : [];
  const out = {
    at: walk.walked_at || w.submitted_at || w.at,
    witness: { name: id.name, vantage: id.vantage || "" },
    urls: [walk.base, ...nodes.map((n) => isObj(n) && isObj(n.request) ? n.request.url : null)].filter(Boolean),
    walk: nodes.length > 0, purpose: walk.purpose || w.purpose || "", ledger: true, sha: w.sha,
    signed_domain: w.signed_domain || null, mode: w.mode || walk.mode || "full", counted: w.counted !== false,
  };
  if (w.discrepancy_sha256) out.discrepancy_sha256 = w.discrepancy_sha256;
  else if (isObj(walk.verdict) && (walk.verdict.ok === false || walk.verdict.result === false))
    out.discrepancy_sha256 = w.sha || sha(canonical(walk));
  return out;
}
function covers(w, endpoint) {
  if (w.endpoint) return w.endpoint === endpoint;
  if (w.ledger && !w.walk) return w.purpose === WALK + endpoint;
  if (!w.urls || !w.urls.length) return true;
  const origin = endpoint.split("/mcp")[0];
  return w.urls.some((u) => u === endpoint || u.startsWith(endpoint) || u.replace(/\/+$/, "") === origin);
}
function isOperator(w) {
  const dom = String(w.signed_domain || "").toLowerCase();
  if (dom) return OP_DOMAINS.some((d) => dom === d || dom.endsWith("." + d));
  const n = String(w.witness.name || "").trim().toLowerCase();
  return OP_NAMES.some((o) => n.startsWith(o));
}
function whyUnmeasured(e) {
  const r = String(((e.conditions || {}).determinism || {}).reason || "");
  if (e.reachable == null || r.includes("the gate's relay path was unavailable")) return "instrument";
  return r.includes("does not call tools on a server without the owner") ? "consent" : "other";
}
const nOf = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const tally = (list) => { const t = Object.create(null); for (const s of list) t[s] = (t[s] || 0) + 1; return { ...t }; };

function buildRing(endpoint, month, entries, prev, records, columns) {
  const v11 = columns === "v1.1", late = month >= V11_FROM;
  if (v11 && !late) die("the v1.1 columns start with " + V11_FROM);
  const seen = new Set();
  const ents = entries.filter((e) => inMonth(e.at, month)).filter((e) => {
    const k = e.record_sha256 || "noid:" + e.at; return seen.has(k) ? false : (seen.add(k), true);
  }).sort((a, b) => cmpAll([a.at || "", a.record_sha256 || ""], [b.at || "", b.record_sha256 || ""]));

  const hashes = [], changes = []; let last = null;
  for (const e of ents) {
    const h = isObj(e.surface) ? e.surface.manifest_hash : null;
    if (!h) continue;
    if (!hashes.includes(h)) hashes.push(h);
    if (last !== null && h !== last) changes.push({ at: e.at, from: last, to: h });
    last = h;
  }

  const host = new URL(endpoint).hostname, covering = []; let walkedAsWitness = 0;
  for (const raw of records) {
    const w = normalise(raw);
    if (!w || !inMonth(w.at, month)) continue;
    if (w.signed_domain === host && w.counted && w.walk) walkedAsWitness++;
    if (isObj(w.witness) && w.witness.name && covers(w, endpoint)) covering.push(w);
  }
  const order = (w) => [String(w.at || ""), String(w.sha || ""), String(w.witness.name)];
  covering.sort((a, b) => cmpAll(order(a), order(b)));

  const wit = new Map([[GATE.name, GATE]]), ops = new Set(), names = new Set(), domains = new Set();
  const disc = [], discThird = new Set(), signed = new Set(), unsigned = new Set(), dSigned = [], dUnsigned = [], dayOnce = new Set();
  let commitments = 0;
  for (const w of covering) {
    const name = w.witness.name, dom = w.signed_domain, own = isOperator(w), d = w.discrepancy_sha256;
    if (!wit.has(name)) wit.set(name, { name, vantage: w.witness.vantage || "" });
    (own ? ops : dom ? domains : names).add(own ? name : dom || name);
    if (d) { disc.push(d); if (!own) discThird.add(d); }
    if (!w.counted) continue;
    if (w.mode === "commitment") { commitments++; continue; }
    if (own) continue;
    const id = dom ? "domain:" + dom : "name:" + name;
    (dom ? signed : unsigned).add(id);
    const day = JSON.stringify([id, String(w.at || "").slice(0, 10)]);
    if (d && !dayOnce.has(day)) { dayOnce.add(day); (dom ? dSigned : dUnsigned).push(d); }
  }
  ops.delete(GATE.name);

  const lim = [];
  if (wit.size === 1) lim.push("one witness only, so no discrepancy could have been recorded this month; " +
    "a single witness can be wrong and nobody was positioned to say so");
  else if (late && !domains.size && !names.size) lim.push("no third party measured this endpoint this month: besides the gate, every " +
    "witness counted here is a client run by the gate's own operator, so no outside discrepancy could have been recorded");
  else if (late) {
    lim.push(`witnesses are counted by the name they gave; the third parties among them are ${nOf(domains.size, "domain that signed",
      "domains that signed")} and ${nOf(names.size, "name that did not", "names that did not")}`);
    if (ops.size) lim.push(nOf(ops.size, "of the witnesses is", "of the witnesses are") + " run by the gate's own operator and no third party");
  }
  if (late && disc.length) lim.push(nOf(discThird.size, "of the discrepancies was", "of the discrepancies were") + " filed by a third party");
  if (v11) {
    lim.push("witnesses_signed and witnesses_unsigned count third parties only; the gate is the measurer, counted once under witnesses as before");
    if (unsigned.size) lim.push("unsigned witnesses are counted by the name they gave");
  } else if (late) lim.push("this month is published under the v1 columns; the columns of conduct-v1 section 11.8 wait for a second " +
    "implementation that agrees byte for byte");
  if (!ents.length) lim.push("no measurement this month; a ring with zero instants is a recorded gap, not an absence of a ring");
  const un = ents.filter((e) => ((e.conditions || {}).determinism || {}).measured === false);
  if (late) {
    const broken = ents.filter((e) => e.reachable == null).length;
    if (broken) lim.push(`on ${broken} of ${ents.length} instants the gate's own instrument failed; they are sampled and not reached, ` +
      "and they say nothing about the endpoint");
    if (un.length) {
      const why = tally(un.map(whyUnmeasured));
      const parts = [["instrument", "because the gate's own instrument failed"], ["consent", "without the owner's consent to call a tool"],
        ["other", "for the reason the record gives"]].filter(([k]) => why[k]).map(([k, t]) => `${why[k]} ${t}`);
      lim.push(`determinism was not measured on ${un.length} of ${ents.length} instants (${parts.join(", ")}); unmeasured is not failed`);
    }
  } else if (un.length) lim.push(`determinism was not measured on ${un.length} of ${ents.length} instants (no owner consent to call a tool); ` +
    "unmeasured is not failed");
  lim.push("counts only; the ring never states a rate, a score or a rank, and any reader who computes one has left the record");

  const a = ents[0], z = ents[ents.length - 1], val = (e, k) => e && e[k] !== undefined ? e[k] : null;
  const ring = {
    schema: "nenrin-ring-v1", ring: month, endpoint, witnesses: wit.size,
    witness_identities: [...wit.values()].sort((x, y) => cmp(x.name, y.name)),
    instants_sampled: ents.length, instants_reached: ents.filter((e) => e.reachable === true).length,
    instants_by_status: tally(ents.map((e) => String(e.status || "unknown"))),
    instants_by_consent_source: tally(ents.map((e) => String(e.consent_source || "none"))),
    manifest_hashes_observed: hashes, surface_changes: changes, discrepancies: uniq(disc),
    first_instant: val(a, "at"), last_instant: val(z, "at"),
    record_sha256_first: val(a, "record_sha256"), record_sha256_last: val(z, "record_sha256"),
    prev_ring_sha256: prev ? sha(prev.bytes) : null, prev_ring: prev ? prev.month : null, limits: lim.join("; "),
    recompute: "python3 make_ring.py --verify <this file> --history <the /history export> [--prev <previous ring>]" +
      (late ? " --witness-dir <the ledger's witness bytes> --batches-to <n>" : "") + ". Same bytes in, same sha256 out. Anyone can.",
  };
  if (v11) {
    const derived = (v) => ents.filter((e) => isObj(e.coordinate_derivation) && e.coordinate_derivation.derived === v).length;
    const yes = derived(true), no = derived(false);
    Object.assign(ring, { witnesses_signed: signed.size, witnesses_unsigned: unsigned.size, discrepancies_signed: uniq(dSigned),
      discrepancies_unsigned: uniq(dUnsigned), commitments_unrevealed: commitments, walked_as_witness: walkedAsWitness,
      instants_derived: yes, instants_legacy: no, instants_no_coordinate_block: ents.length - yes - no });
  }
  return ring;
}

// Every record the ledger entries name, read as bytes. A missing, repeated or altered record stops the build.
function loadWitness(dir, to) {
  const out = [], seen = new Set();
  const ns = fs.readdirSync(path.join(dir, "batches")).filter((f) => /^[0-9]+\.json$/.test(f)).map((f) => parseInt(f, 10)).sort((a, b) => a - b);
  for (const n of ns.filter((x) => x <= to)) {
    const b = JSON.parse(read(path.join(dir, "batches", n + ".json")));
    if (b.schema !== "nenrin-witness-batch-v1" || !Array.isArray(b.records) || b.count !== b.records.length) die(`entry ${n} is not a sound batch`);
    for (const row of b.records) {
      if (!/^[0-9a-f]{64}$/.test(row.sha || "")) die(`entry ${n} names a record without a sha256`);
      if (seen.has(row.sha)) die(`record ${row.sha} appears twice`); seen.add(row.sha);
      const p = path.join(dir, "records", row.sha);
      if (sha(fs.readFileSync(p)) !== row.sha) die(`record ${row.sha} does not hash to its own name`);
      out.push({ ...row, record_canonical: read(p) });
    }
  }
  return out;
}

function main(argv) {
  const opt = (k, d) => { const i = argv.indexOf(k); return i < 0 ? d : argv[i + 1]; };
  const dir = argv[0], columns = opt("--columns", "published"), outDir = opt("--out", null);
  if (!dir || !["published", "v1", "v1.1"].includes(columns)) die("usage: node make_ring_v2.js <register directory> [--columns v1|v1.1] [--out DIR]");
  const eps = read(path.join(dir, "rings", "endpoints.txt")).split("\n").filter((l) => l && !l.startsWith("#")).map((l) => l.trim().split(/\s+/));
  const months = fs.readdirSync(path.join(dir, "rings")).map((f) => /^(\d{4}-\d{2})\.sha256$/.exec(f)).filter(Boolean).map((m) => m[1]).sort();
  const wit = Object.create(null); let ok = 0, bad = 0;
  for (const m of months) {
    if (columns === "v1.1" && m < V11_FROM) continue;
    if (m >= V11_FROM) wit[m] = loadWitness(path.join(dir, "witness"),
      JSON.parse(read(path.join(dir, "rings", m + ".inputs.json"))).witness.batches_to);
    for (const [endpoint, first] of eps.filter((e) => e[1] <= m)) {
      const slug = endpoint.replace("https://", "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
      const at = (x) => path.join(dir, "rings", slug, x + ".json");
      const h = JSON.parse(read(path.join(dir, "history", slug + ".json")));
      const i = months.indexOf(m), pm = m > first && i > 0 ? months[i - 1] : null;   // the chain runs over the published files
      // The published ring says itself which columns it is under. An explicit --columns is never overridden.
      const cols = columns !== "published" ? columns : "witnesses_signed" in JSON.parse(read(at(m))) ? "v1.1" : "v1";
      const bytes = ringBytes(buildRing(endpoint, m, Array.isArray(h) ? h : h.entries, pm && { month: pm, bytes: fs.readFileSync(at(pm)) }, wit[m] || [], cols));
      if (outDir) { fs.mkdirSync(path.join(outDir, slug), { recursive: true }); fs.writeFileSync(path.join(outDir, slug, m + ".json"), bytes); }
      if (columns === "v1.1") { console.log(sha(bytes), `${slug}/${m}`); continue; }
      const same = bytes.equals(fs.readFileSync(at(m))); same ? ok++ : bad++;
      console.log(same ? "MATCH   " : "MISMATCH", sha(bytes), `${slug}/${m}`);
    }
  }
  if (columns !== "v1.1") console.log(`${ok} match, ${bad} differ`);
  return bad ? 1 : 0;
}
if (require.main === module) process.exit(main(process.argv.slice(2)));
module.exports = { buildRing, ringBytes, loadWitness };
