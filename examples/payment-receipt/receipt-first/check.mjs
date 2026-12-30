// check.mjs -- the rules of check.py written a second time, sharing no code with it. Node 18 or later, no packages, no network.
//   node check.mjs                 runs every case in vectors.json, buyer_list.json and policy_fetch.json
//   node check.mjs my_case.json    one case
// Ed25519 comes from node:crypto.
import { createHash, createPublicKey, verify } from "node:crypto";
import { readFileSync } from "node:fs";

const REQUIRED = ["version", "mode", "issuer", "payer", "resource", "termsHash", "verdict", "standing", "intentBinding", "payToProof", "checkedAt", "expiry", "keyId", "signature"];
const CONTEXT = ["accepted", "authorization", "requestedUrl", "jwks", "policyObject", "publicSuffixes"];   // what the verifier brings; null is not the same as absent
const PAYTO_OK = ["verified", "absent", "unchecked", "forwarded", "malformed"];

// JCS (RFC 8785). JSON.stringify writes numbers and strings the right way and sort() orders keys by UTF-16 unit, but it does not refuse
// what JCS cannot carry: Infinity becomes null, and JSON.parse has already rounded a whole number beyond 2^53 - 1.
class NotCanonical extends Error {}
function jcs(x) {
  if (typeof x === "number" && !(Math.abs(x) < 2 ** 53)) throw new NotCanonical();
  if (typeof x === "string" && /\p{Surrogate}/u.test(x)) throw new NotCanonical();   // an unpaired surrogate
  if (Array.isArray(x)) return "[" + x.map(jcs).join(",") + "]";
  if (x && typeof x === "object") return "{" + Object.keys(x).sort().map((k) => jcs(k) + ":" + jcs(x[k])).join(",") + "}";
  return JSON.stringify(x);
}
const sha = (o) => createHash("sha256").update(jcs(o)).digest("hex");
const trySha = (o) => { try { return sha(o); } catch (e) { if (e instanceof NotCanonical) return null; throw e; } };
const absent = (x) => x === undefined || x === null || x === "";
const whole = (x) => typeof x === "number" && (Number.isInteger(x) || !Number.isFinite(x));   // a JSON integer; NOT_CANONICAL deals with the ones that are too large
// A string or a whole number as lowercase text. null for anything else: String([1]) is "1", and a list is not an address or an amount.
// A number of 2^53 or more matches nothing: JSON.parse has already rounded it. Send larger amounts as strings.
const text = (x) => typeof x === "string" ? x.toLowerCase() : Number.isSafeInteger(x) ? String(x) : null;
const same = (a, b) => !absent(text(a)) && text(a) === text(b);   // an absent field on either side equals nothing
const uint = (x) => /^[0-9]+$/.test(text(x) ?? "") ? Number(x) : NaN;                         // Number("") would be 0

// Registrable domain by the Public Suffix List algorithm, with its default rule "*". IP addresses and bare suffixes stand for themselves.
function owner(host, rules) {
  host = host.replace(/\.$/, "");
  rules = (Array.isArray(rules) ? rules : []).filter((x) => typeof x === "string");   // no list: only its default rule "*", which can refuse too much and never too little
  if (/^[0-9.]+$/.test(host) || host.startsWith("[")) return host;
  const labels = host.split(".");
  let suffix = 1;
  for (const rule of rules) {
    const exception = rule.startsWith("!");
    const parts = rule.replace(/^!/, "").split(".");
    if (parts.length > labels.length) continue;
    const tail = labels.slice(-parts.length);
    if (!parts.every((p, i) => p === "*" || p === tail[i])) continue;
    if (exception) { suffix = parts.length - 1; break; }
    suffix = Math.max(suffix, parts.length);
  }
  return labels.length > suffix ? labels.slice(-suffix - 1).join(".") : host;
}

function issuerKey(jwks, kid) {
  const found = (Array.isArray(jwks?.keys) ? jwks.keys : []).filter((k) => k?.kid === kid);
  return found.length === 1 && found[0].kty === "OKP" && found[0].crv === "Ed25519" && /^[A-Za-z0-9_-]{43}$/.test(found[0].x) ? found[0] : null;
}

const thumbprint = (k) => createHash("sha256").update(jcs({ crv: k.crv, kty: k.kty, x: k.x })).digest("base64url");   // RFC 7638

function check(c) {
  if (CONTEXT.some((k) => c[k] === undefined) || !whole(c.settledAt) || Number.isNaN(c.settledAt)) return "MISSING_FIELD";   // before anything in the receipt; NaN is no time, an infinite one is out of the window below
  const { receipt: r, accepted, authorization: au, requestedUrl, settledAt, jwks, policyObject, publicSuffixes } = c;
  if (!r || typeof r !== "object" || Array.isArray(r)) return "MISSING_FIELD";   // what the other side sent: any of it may be missing or of the wrong type
  if ("nonce" in r || "authorizationHash" in r) return "NONCE_IN_RECEIPT";
  if (REQUIRED.some((k) => absent(r[k])) || !whole(r.checkedAt) || !whole(r.expiry)) return "MISSING_FIELD";
  if (r.version !== "1" || r.mode !== "receipt_first_eip3009_nonce") return "WRONG_MODE";
  const { signature, ...body } = r;
  const digest = trySha(body), terms = trySha(accepted);
  if (!digest || !terms) return "NOT_CANONICAL";
  if (!same(au?.nonce, "0x" + digest)) return "NONCE_NOT_RECEIPT_DIGEST";
  let issuer;
  try { issuer = new URL(r.issuer); } catch { return "ISSUER_NOT_ORIGIN"; }
  if (issuer.protocol !== "https:" || issuer.origin !== r.issuer) return "ISSUER_NOT_ORIGIN";
  if (absent(r.alg)) return "MISSING_ALGORITHM";
  if (r.alg !== "Ed25519") return "WRONG_ALGORITHM";
  const key = issuerKey(jwks, r.keyId);
  if (!key) return "KEY_NOT_PUBLISHED";
  if (!/^0x[0-9a-f]{128}$/.test(signature)
    || !verify(null, Buffer.from(digest, "hex"), createPublicKey({ key, format: "jwk" }), Buffer.from(signature.slice(2), "hex"))) return "BAD_SIGNATURE";
  if (r.termsHash !== "0x" + terms) return "TERMS_MISMATCH";
  if (r.resource !== requestedUrl) return "RESOURCE_MISMATCH";
  if (owner(issuer.hostname, publicSuffixes) === owner(new URL(r.resource).hostname, publicSuffixes)) return "ISSUER_IS_SELLER";
  if (!same(au?.from, r.payer)) return "PAYER_MISMATCH";
  if (!same(au?.to, accepted?.payTo) || !same(au?.value, accepted?.amount)) return "PAYMENT_NOT_TERMS";
  if (r.verdict !== "approve") return "NOT_APPROVED";
  if (r.standing.outcome !== "pass" || r.intentBinding.outcome !== "pass") return "EVIDENCE_FAILED";
  if (!PAYTO_OK.includes(r.payToProof.outcome)) return "PAYTO_FAILED";
  const policy = r.intentBinding.policyVersion;
  if (!/^sha256:[0-9a-f]{64}$/.test(policy)) return "POLICY_NOT_PINNED";
  if (policyObject === null) return "POLICY_UNAVAILABLE";
  if (policy !== "sha256:" + trySha(policyObject)) return "POLICY_MISMATCH";
  if (!(uint(au.validBefore) <= Number(r.expiry))) return "AUTHORIZATION_OUTLIVES_RECEIPT";
  if (!(Number(r.checkedAt) <= Number(settledAt) && Number(settledAt) <= Number(r.expiry))) return "OUTSIDE_RECEIPT_WINDOW";
  return "BOUND";
}

// The body of a 200 response for the policy, as served. What is not JSON becomes NaN, which has no canonical form and so matches no digest.
const parsed = (body) => { try { return JSON.parse(body); } catch { return NaN; } };

// The buyer's own list comes last. No list: the check does not apply. An empty list accepts no issuer, and neither does anything that is not a list: a string that contains the thumbprint is not one.
function decide(c) {
  if (typeof c.policyBody === "string") c = { ...c, policyObject: parsed(c.policyBody) };
  const out = check(c);
  if (out !== "BOUND" || c.acceptedKeys === undefined || c.acceptedKeys === null) return out;
  return Array.isArray(c.acceptedKeys) && c.acceptedKeys.includes(thumbprint(issuerKey(c.jwks, c.receipt.keyId))) ? "BOUND" : "ISSUER_NOT_ALLOWED";
}

const load = (file) => JSON.parse(readFileSync(file, "utf8"));
if (process.argv[2]) {
  const out = decide(load(process.argv[2]));
  console.log(out);
  process.exit(out === "BOUND" ? 0 : 1);
}
let bad = 0;
for (const file of ["vectors.json", "buyer_list.json", "policy_fetch.json"]) {
  for (const c of load(new URL(file, import.meta.url)).cases) {
    const got = decide(c);
    if (got !== c.expect) bad += 1;
    console.log(got === c.expect ? "PASS" : "FAIL", c.name, got);
  }
}
console.log(bad ? `${bad} FAILED` : "ALL PASS");
process.exit(bad ? 1 : 0);
