#!/usr/bin/env python3
"""Independent check of a Receipt Gate proof bundle (Vertice), written from the Verifier-side notes alone
(VERIFIER-NOTES.md v2, field map f0fce03), without the gate's code or its verify-receipt.html.

usage: python3 -I check_bundle.py <bundle dir> --pin sha256:<fingerprint from a second channel>
           [--btc-cli bitcoin-cli] [--sepolia-rpc URL]

Every check prints PASS / FAIL / UNDERSPECIFIED (the notes do not say how to recompute it) / SKIP (needs a tool not given).
Needs: Python 3.9+, `cryptography` (Ed25519). Bitcoin check: your own node's bitcoin-cli. Sepolia check: any JSON-RPC endpoint.
"""
import argparse, base64, hashlib, json, subprocess, sys, urllib.request
from pathlib import Path

RES = []
def out(status, name, detail=""):
    RES.append(status); print(f"{status:<15} {name}" + (f"  ({detail})" if detail else ""))
def check(name, ok, detail=""): out("PASS" if ok else "FAIL", name, detail)

# ---- RFC 8785 JCS (enough for these records: strings, ints, bools, null, nested objects/lists; no floats) ----
def jcs(o):
    if isinstance(o, float): raise ValueError("float in record: JCS number serialization not implemented here")
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
# Note: Python sorts keys by code point; RFC 8785 sorts by UTF-16 code units. Identical for the ASCII keys in these records.
def H(b): return hashlib.sha256(b).digest()
def sha(b): return "sha256:" + hashlib.sha256(b).hexdigest()
def unhex(s): return bytes.fromhex(s.split(":", 1)[-1])
def b64u(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def ed25519_ok(pub_hex, msg, sig_b64u):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(b64u(sig_b64u), msg); return True
    except Exception:
        return False

# ---- RFC 9162 inclusion proof (section 2.1.3.2) ----
def rfc9162_root(leaf_hash, index, size, path):
    if index >= size: return None
    fn, sn, r = index, size - 1, leaf_hash
    for p in path:
        if sn == 0: return None
        if fn & 1 or fn == sn:
            r = H(b"\x01" + p + r)
            if not fn & 1:
                while fn & 1 == 0 and fn != 0: fn >>= 1; sn >>= 1
        else:
            r = H(b"\x01" + r + p)
        fn >>= 1; sn >>= 1
    return r if sn == 0 else None

# ---- OpenTimestamps: minimal walker (sha256/ripemd160 + append/prepend + reverse/hexlify not needed here) ----
OTS_MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
BTC_TAG = bytes.fromhex("0588960d73d71901")
class R:
    def __init__(s, b): s.b, s.i = b, 0
    def byte(s): v = s.b[s.i]; s.i += 1; return v
    def bytes_(s, n): v = s.b[s.i:s.i + n]; s.i += n; return v
    def varuint(s):
        v, sh = 0, 0
        while True:
            c = s.byte(); v |= (c & 0x7f) << sh; sh += 7
            if not c & 0x80: return v
    def varbytes(s): return s.bytes_(s.varuint())
def ots_walk(r, msg, found):
    while True:
        tag = r.byte()
        if tag == 0xff:                       # fork: the next item is a branch, then continue on this one
            ots_walk_one(r, msg, found); continue
        return ots_apply(r, tag, msg, found)
def ots_walk_one(r, msg, found):
    tag = r.byte(); return ots_apply(r, tag, msg, found)
def ots_apply(r, tag, msg, found):
    if tag == 0x00:                           # attestation
        atag = r.bytes_(8); payload = r.varbytes()
        if atag == BTC_TAG: found.append(("bitcoin", R(payload).varuint(), msg))
        else: found.append(("other:" + atag.hex(), None, msg))
        return
    if tag == 0x08: msg = H(msg)
    elif tag == 0x03: msg = hashlib.new("ripemd160", msg).digest()
    elif tag == 0xf0: msg = msg + r.varbytes()
    elif tag == 0xf1: msg = r.varbytes() + msg
    else: raise ValueError(f"OTS op 0x{tag:02x} not implemented in this walker")
    ots_walk(r, msg, found)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle"); ap.add_argument("--pin", required=True)
    ap.add_argument("--btc-cli", default=None); ap.add_argument("--sepolia-rpc", default=None)
    ap.add_argument("--rotation", default=None, help="public notice folder with rotation-35709.json and head-<N>.json(.ots)")
    a = ap.parse_args()
    B = Path(a.bundle); P = json.loads((B / "proof.json").read_text())
    gate, rec, head = P["gate"], P["receipt"], P["batchHead"]

    print("== pin and keyring (claim 2; pin from a second channel)")
    fp_bundle = sha(bytes.fromhex(gate["publicKeyHex"]))
    check("fingerprint = sha256(raw 32-byte public key)", fp_bundle == gate["fingerprint"], fp_bundle)
    check("bundle fingerprint == pin given out of band", gate["fingerprint"] == a.pin)
    ring = gate["keyring"]
    check("keyring current key == bundle gate key", ring["current"]["publicKeyHex"] == gate["publicKeyHex"])
    keys = {ring["current"]["keyId"]: (ring["current"]["publicKeyHex"], None)}
    for k in ring.get("retired", []):
        keys[k["keyId"]] = (k["publicKeyHex"], k)
        print(f"   retired {k['keyId']} fp {sha(bytes.fromhex(k['publicKeyHex']))} cutoff #{k.get('cutoffSequence')} "
              f"bitcoinOnly #{k.get('bitcoinOnlySequence')} rotation #{k.get('rotationSequence')}")

    def sig_check(label, obj):
        r, s = obj["record"], obj["signature"]
        pub, retired = keys.get(s["keyId"], (None, None))
        if pub is None: return out("FAIL", f"{label}: signing keyId {s['keyId']} not in keyring")
        check(f"{label}: Ed25519 over JCS(record), key {s['keyId']}", ed25519_ok(pub, jcs(r), s["value"]))
        if retired is not None:
            check(f"{label}: retired key used at or below its cutoff (#{retired['cutoffSequence']})",
                  r["sequence"] <= retired["cutoffSequence"], f"sequence #{r['sequence']}")

    print("== signatures (claim 2)")
    sig_check(f"receipt #{rec['record']['sequence']}", rec)
    sig_check(f"batch head #{head['record']['sequence']}", head)
    for an in P.get("anchors", []):
        for k in ("anchorReceipt", "confirmedReceipt"):
            if k in an: sig_check(f"{an.get('method')} {k} #{an[k]['record']['sequence']}", an[k])

    print("== record chain and head digest (claims 2-3)")
    hr = head["record"]
    check("previousHeadDigest(#35777) == headDigest(receipt #35710)", hr["head"]["previousHeadDigest"] == rec["record"].get("headDigest"))
    # headDigest's preimage is not stated in the notes: try the obvious readings and report which, if any, matches.
    cands = {
        "sha256(JCS(head))": sha(jcs(hr["head"])),
        "sha256(JCS(record without headDigest))": sha(jcs({k: v for k, v in hr.items() if k != "headDigest"})),
        "sha256(JCS(record))": sha(jcs(hr)),
    }
    hit = [k for k, v in cands.items() if v == hr["headDigest"]]
    out("PASS" if hit else "UNDERSPECIFIED", "headDigest recomputes", hit[0] if hit else "none of: " + ", ".join(cands))
    for an in P.get("anchors", []):
        ar = an.get("anchorReceipt", {}).get("record")
        if ar and ar.get("sequence") == hr["sequence"] + 1:
            check("anchor record #35778 previousRecordDigest == sha256(JCS(head #35777))", ar["previousRecordDigest"] == sha(jcs(hr)))

    print("== inclusion (claim 3)")
    m = P["merkle"]; idx = rec["record"]["sequence"] - hr["head"]["firstSeq"]
    check("index = sequence - firstSeq matches merkle.leafIndex", idx == m["leafIndex"], f"{idx}")
    check("treeSize matches head", m["treeSize"] == hr["head"]["treeSize"] == hr["head"]["lastSeq"] - hr["head"]["firstSeq"] + 1)
    leaf = H(b"\x00" + jcs(rec["record"]))
    path = [unhex(x) if isinstance(x, str) else unhex(x.get("hash")) for x in m["inclusionPath"]]
    root = rfc9162_root(leaf, idx, m["treeSize"], path)
    check("RFC 9162 path from JCS(receipt) reaches the head's root", root is not None and "sha256:" + root.hex() == hr["head"]["root"])

    print("== Bitcoin anchor (claim 4)")
    for an in P.get("anchors", []):
        if an.get("method") != "opentimestamps": continue
        hf = B / "anchors" / f"head-{hr['sequence']}.json"
        hb = hf.read_bytes()
        check(f"{hf.name} == JCS(batchHead.record)", hb == jcs(hr))
        check("stampedDigest == sha256(head file)", an["stampedDigest"] == sha(hb))
        check("stampedDigest != headDigest (two different values, as the notes say)", an["stampedDigest"] != hr["headDigest"])
        raw = (B / "anchors" / (hf.name + ".ots")).read_bytes()
        check("bundle otsProof (base64) == the .ots file", base64.b64decode(an["otsProof"]) == raw)
        r = R(raw)
        if r.bytes_(len(OTS_MAGIC)) != OTS_MAGIC: out("FAIL", "OTS magic"); continue
        r.varuint(); op = r.byte(); fdig = r.bytes_(32)
        check("OTS file digest (sha256) == stampedDigest", op == 0x08 and "sha256:" + fdig.hex() == an["stampedDigest"])
        found = []; ots_walk(r, fdig, found)
        btc = [f for f in found if f[0] == "bitcoin"]
        for _, height, mroot in btc:
            print(f"   walked to Bitcoin block {height}, merkle root {mroot[::-1].hex()} (display order)")
            if a.btc_cli:
                bh = subprocess.run([a.btc_cli, "getblockhash", str(height)], capture_output=True, text=True).stdout.strip()
                hdr = json.loads(subprocess.run([a.btc_cli, "getblockheader", bh], capture_output=True, text=True).stdout)
                check(f"merkle root == OUR node's block {height} header", hdr["merkleroot"] == mroot[::-1].hex(),
                      f"block time {hdr['time']}")
            else:
                out("SKIP", "compare with your own node (--btc-cli)")
        check("Bitcoin height in proof == bundle bitcoinBlockHeight", any(h == an.get("bitcoinBlockHeight") for _, h, _ in btc))

    print("== Sepolia anchor (claim 5)")
    if a.sepolia_rpc:
        readme = (B / "README.txt").read_text()
        import re
        addr = re.search(r"log (0x[0-9a-fA-F]{40})", readme).group(1); n = int(re.search(r"log head #(\d+)", readme).group(1))
        sel = keccak4("head(uint256)")
        data = "0x" + sel + n.to_bytes(32, "big").hex()
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_call", "params": [{"to": addr, "data": data}, "latest"]}).encode()
        res = json.loads(urllib.request.urlopen(urllib.request.Request(a.sepolia_rpc, body, {"Content-Type": "application/json",
                         "User-Agent": "receipt-gate-check/0.1"}), timeout=30).read())["result"]
        check(f"Sepolia head({n}) first word == headDigest", res[2:66] == hr["headDigest"].split(":")[1], "0x" + res[2:18] + "...")
    else:
        out("SKIP", "Sepolia read (--sepolia-rpc)")

    if a.rotation:
        if not a.btc_cli: out("SKIP", "rotation heads need --btc-cli")
        else: check_rotation(a.rotation, a.bundle, a.pin, a.btc_cli)
    print()
    print("RESULT:", ("ALL PASS" if all(s in ("PASS", "SKIP", "FINDING") for s in RES) else
          f"{RES.count('FAIL')} FAIL, {RES.count('UNDERSPECIFIED')} UNDERSPECIFIED, {RES.count('PASS')} PASS")
          + (f"; {RES.count('FINDING')} finding(s)" if "FINDING" in RES else ""))

def keccak4(sig):
    try:
        from Crypto.Hash import keccak
        k = keccak.new(digest_bits=256); k.update(sig.encode()); return k.hexdigest()[:8]
    except ImportError:
        from eth_utils import keccak as K
        return K(text=sig).hex()[:8]



def check_rotation(notice_dir, bundle_dir, pin, btc_cli):
    """Rotation record #35709 + cutoff heads, from the public notice folder (receipt-gate-evidence, notices/2026-12-12-key-exposure)."""
    import datetime as D
    N = Path(notice_dir); env = json.loads((N / "rotation-35709.json").read_text()); r, s = env["record"], env["signature"]
    print("== rotation record #35709 (NOTICE: envelope {record, signature}, Ed25519 over JCS(record) by the new key)")
    check("newPublicKeyHex hashes to the new pin", sha(bytes.fromhex(r["newPublicKeyHex"])) == pin == r["newFingerprint"])
    check("signed by the NEW key over JCS(record)", s["keyId"] == r["newKeyId"] and ed25519_ok(r["newPublicKeyHex"], jcs(r), s["value"]))
    P = json.loads((Path(bundle_dir) / "proof.json").read_text())
    old = [k for k in P["gate"]["keyring"]["retired"] if k["keyId"] == r["oldKeyId"]][0]
    check("oldFingerprint == sha256(old public key in the bundle keyring)", sha(bytes.fromhex(old["publicKeyHex"])) == r["oldFingerprint"])
    handover = {"gateId": r["gateId"], "oldFingerprint": r["oldFingerprint"], "newFingerprint": r["newFingerprint"],
                "newPublicKeyHex": r["newPublicKeyHex"], "cutoff": r["cutoff"], "rotationPreviousRecordDigest": r["previousRecordDigest"]}
    hb = jcs(handover)
    check(f"continuity signature by the OLD key over JCS(handover) ({len(hb)} bytes; continuity only, not proof)",
          ed25519_ok(old["publicKeyHex"], hb, r["continuity"]["value"]))
    bad = dict(handover, cutoff=dict(r["cutoff"], sequence=r["cutoff"]["sequence"] + 1))
    check("  ... and fails with cutoff +1", not ed25519_ok(old["publicKeyHex"], jcs(bad), r["continuity"]["value"]))
    rd = sha(jcs(r))
    check("sha256(JCS(rotation record)) == receipt #35710's previousRecordDigest (rotation sits on the chain)",
          rd == P["receipt"]["record"]["previousRecordDigest"], rd[:23] + "...")
    check("gapStatement chain head == record's previousRecordDigest (#35708)", r["gapStatement"]["chainHeadDigest"] == r["previousRecordDigest"])
    check("keyring cutoff/bitcoinOnly/rotation match the record", old["cutoffSequence"] == r["cutoff"]["sequence"]
          and old["bitcoinOnlySequence"] == r["bitcoinOnly"]["sequence"] and old["rotationSequence"] == r["sequence"])
    exposed = D.datetime.fromisoformat(r["exposedAt"].replace("Z", "+00:00")).timestamp()
    for seq, want_digest, want_height in ((r["cutoff"]["sequence"], r["cutoff"]["headDigest"], r["cutoff"]["anchor"]["bitcoinBlockHeight"]),
                                          (r["bitcoinOnly"]["sequence"], None, r["bitcoinOnly"]["bitcoinBlockHeight"])):
        print(f"== head #{seq}")
        hb = (N / f"head-{seq}.json").read_bytes(); h = json.loads(hb)
        check(f"head-{seq}.json is canonical (== JCS of itself)", jcs(h) == hb)
        check(f"headDigest == sha256(JCS(head))", h.get("headDigest") == sha(jcs(h["head"])))
        if want_digest:
            check("rotation cutoff.headDigest == sha256(JCS(head record)) (the record digest, as the NOTICE defines it)", want_digest == sha(hb))
            if want_digest != h.get("headDigest"):
                out("FINDING", "naming: cutoff.headDigest / keyring cutoffHeadDigest hold the RECORD digest, while a record's own "
                    "headDigest field is sha256(JCS(head)); same name, two values")
        raw = (N / f"head-{seq}.json.ots").read_bytes(); rr = R(raw)
        if rr.bytes_(len(OTS_MAGIC)) != OTS_MAGIC: out("FAIL", "OTS magic"); continue
        rr.varuint(); op = rr.byte(); fd = rr.bytes_(32)
        check("OTS commits to sha256(head file)", op == 0x08 and fd == H(hb))
        found = []; ots_walk(rr, fd, found)
        btc = [f for f in found if f[0] == "bitcoin"]
        check(f"earliest Bitcoin attestation == record's claimed height {want_height}", min(h for _, h, _ in btc) == want_height,
              f"{len(btc)} attestation(s): " + ", ".join(str(h) for _, h, _ in btc))
        for _, height, mroot in btc:
            bh = subprocess.run([btc_cli, "getblockhash", str(height)], capture_output=True, text=True).stdout.strip()
            hdr = json.loads(subprocess.run([btc_cli, "getblockheader", bh], capture_output=True, text=True).stdout)
            check(f"block {height} merkle root == our node", hdr["merkleroot"] == mroot[::-1].hex())
            t = hdr["time"]; mtp = hdr["mediantime"]
            print(f"   block {height}: header time {D.datetime.fromtimestamp(t, D.UTC):%Y-%m-%d %H:%M:%S}Z, median-time-past "
                  f"{D.datetime.fromtimestamp(mtp, D.UTC):%H:%M:%S}Z; exposure {r['exposedAt']}; header time - exposure = {int(t - exposed)} s")


if __name__ == "__main__":
    main()
