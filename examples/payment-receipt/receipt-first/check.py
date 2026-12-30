#!/usr/bin/env python3
"""check.py -- does an EIP-3009 payment commit to a check that was signed before it? Standard library only.

  python3 check.py                 # runs every case in vectors.json, buyer_list.json and policy_fetch.json
  python3 check.py my_case.json    # one case: {"receipt", "accepted", "requestedUrl", "authorization", "settledAt",
                                   #            "jwks", "policyObject", "publicSuffixes"}

Receipt-first: the verifier signs the receipt, and the payer uses the receipt's digest as the authorization nonce.
  receiptDigest = sha256(JCS(receipt without "signature")), as 0x-prefixed bytes32
The digest is always rebuilt from the receipt's own fields. A digest the receipt states about itself is never used.
The signature is Ed25519 over the 32 raw bytes of that digest. "jwks" is what the issuer serves at
{issuer}/.well-known/jwks.json, "policyObject" is what it serves for the policy digest named in the receipt
(null: could not be fetched); a case may give "policyBody" instead, the text of a 200 response. "publicSuffixes" is the rules of the Public Suffix List that the verifier loaded
(publicsuffix.org); in ASCII form (xn--); a case carries only the ones it needs. Nothing is fetched here.
"acceptedKeys" is the buyer's own list: RFC 7638 thumbprints of the issuer keys it accepts. Without one, the receipt is
only checked against itself and the buyer still has to decide about the issuer.
JCS refuses non-finite numbers, whole numbers beyond 2^53 - 1 (a parser that reads doubles has already rounded them) and
unpaired surrogates.
"""
import base64, hashlib, ipaddress, json, math, re, socket, sys
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ed25519 import verify

REQUIRED = ("version", "mode", "issuer", "payer", "resource", "termsHash", "verdict", "standing", "intentBinding", "payToProof", "checkedAt", "expiry", "keyId", "signature")
CONTEXT = ("accepted", "authorization", "requestedUrl", "jwks", "policyObject", "publicSuffixes")      # what the verifier brings; null is not the same as absent
PAYTO_OK = ("verified", "absent", "unchecked", "forwarded", "malformed")      # x402 issue 4524; "mismatch" and anything unknown stop the payment


def number(x):
    """A JSON number the way JCS (ECMAScript) writes it."""
    if abs(x) >= 2 ** 53 or not math.isfinite(x): raise ValueError("JCS cannot carry this number")      # every double from 2^53 up is whole
    if isinstance(x, int): return str(x)
    if x == 0: return "0"
    sign, digits, e = Decimal(repr(x)).normalize().as_tuple(); d = "".join(map(str, digits)); k = len(d); n = k + e
    if k <= n <= 21: s = d + "0" * (n - k)
    elif 0 < n <= 21: s = d[:n] + "." + d[n:]
    elif -6 < n <= 0: s = "0." + "0" * -n + d
    else: s = d[0] + ("." + d[1:] if k > 1 else "") + "e" + ("+" if n > 0 else "-") + str(abs(n - 1))
    return "-" * sign + s


def jcs(o):
    def w(x):
        if isinstance(x, dict):
            return "{" + ",".join(w(k) + ":" + w(x[k]) for k in sorted(x, key=lambda k: k.encode("utf-16-be", "surrogatepass"))) + "}"
        if isinstance(x, list): return "[" + ",".join(map(w, x)) + "]"
        if isinstance(x, (int, float)) and not isinstance(x, bool): return number(x)
        return json.dumps(x, ensure_ascii=False)
    return w(o).encode()                                          # an unpaired surrogate raises a ValueError here


digest = lambda o: "0x" + hashlib.sha256(jcs(o)).hexdigest()
whole = lambda x: not isinstance(x, bool) and (isinstance(x, int) or isinstance(x, float) and (x.is_integer() or not math.isfinite(x)))      # a JSON integer; NOT_CANONICAL deals with the ones that are too large


def text(x):
    """A string or a whole number as lowercase text. None for anything else: a list or true is not an address or an amount,
    and a number of 2^53 or more has already been rounded by a parser that reads doubles. Send larger amounts as strings."""
    return x.lower() if isinstance(x, str) else str(int(x)) if whole(x) and abs(x) < 2 ** 53 else None


same = lambda a, b: text(a) not in (None, "") and text(a) == text(b)      # an absent field on either side equals nothing, not even the word "none"
uint = lambda x: int(text(x)) if re.fullmatch(r"[0-9]+", text(x) or "") else None


def outcome(r, k): return r[k].get("outcome") if isinstance(r[k], dict) else None


def key(jwks, kid):
    """The issuer's Ed25519 public key with this id, or None."""
    k = jwks.get("keys") if isinstance(jwks, dict) else None
    k = [k for k in (k if isinstance(k, list) else []) if isinstance(k, dict) and k.get("kid") == kid]
    if len(k) != 1 or (k[0].get("kty"), k[0].get("crv")) != ("OKP", "Ed25519") or not re.fullmatch(r"[A-Za-z0-9_-]{43}", str(k[0].get("x"))): return None
    return base64.urlsafe_b64decode(k[0]["x"] + "=")


def owner(host, rules):
    """The registrable domain by the list's own algorithm (longest rule, "*." wildcards, "!" exceptions, and "*" when no
    rule matches). An IP address, or a name that is itself a public suffix, stands for itself."""
    try: return str(ipaddress.ip_address(host))
    except ValueError: pass
    rules = rules if isinstance(rules, list) else []      # no list: only its default rule "*", which can refuse too much and never too little
    p = host.split("."); tail = lambda n: ".".join(p[len(p) - n:])
    n = 1
    for i in range(1, len(p) + 1):
        if "!" + tail(i) in rules: n = i - 1; break
        if tail(i) in rules or (i > 1 and "*." + tail(i - 1) in rules): n = i
    return tail(n + 1) if len(p) > n else host


def written(h):
    """A host the way the WHATWG URL standard writes it: lowercase ASCII, IPv4 as four plain numbers, IPv6 in its short form.
    ValueError if it is not a host. xn-- labels are not checked against the IDNA tables."""
    if h.startswith("["):
        if "%" in h: raise ValueError("a zone is not part of a host")
        b = ipaddress.IPv6Address(h.strip("[]")).packed; g = [f"{b[i] << 8 | b[i + 1]:x}" for i in range(0, 16, 2)]      # not .exploded: newer Pythons write ::ffff:0:0/96 with a dotted tail
        runs = [(n, -i) for i in range(8) for n in range(2, 9 - i) if set(g[i:i + n]) == {"0"}]
        if not runs: return "[" + ":".join(g) + "]"
        n, i = max(runs); return "[" + ":".join(g[:-i]) + "::" + ":".join(g[n - i:]) + "]"
    h = unquote(h, errors="strict").lower()
    if not h.isascii(): h = h.encode("idna").decode().lower()
    if not re.fullmatch(r"[!\"$&'()*+,\-.0-9;=_`a-z{}~]+", h): raise ValueError("not a host")
    for x in (x[4:] for x in h.split(".") if x.startswith("xn--")):
        if (u := x.encode().decode("punycode")).isascii() or u.encode("punycode").decode() != x: raise ValueError("not a host")
    if re.fullmatch(r"[0-9]+|0x[0-9a-f]*", h.removesuffix(".").split(".")[-1]):
        try: return socket.inet_ntoa(socket.inet_aton(re.sub(r"0x(?=\.|$)", "0", h.removesuffix("."))))
        except OSError: raise ValueError("not an address")
    return h


def is_origin(s):
    """An https origin exactly as the WHATWG URL standard writes it: no path, and no port when it is the default one."""
    m = re.fullmatch(r"https://(\[[^\]]*\]|[^/?#@:\\\[\]]+)(?::(0|[1-9][0-9]{0,4}))?", str(s))
    try: return bool(m) and written(m[1]) == m[1] and (m[2] is None or (int(m[2]) <= 65535 and m[2] != "443"))
    except ValueError: return False


def host(url):
    h = urlsplit(url.replace("\\", "/")).hostname or ""
    try: h = written(f"[{h}]" if ":" in h else h).strip("[]")
    except ValueError: pass
    return h.rstrip(".")


def check(c):
    if any(k not in c for k in CONTEXT) or not whole(c.get("settledAt")) or c["settledAt"] != c["settledAt"]: return "MISSING_FIELD"      # before anything in the receipt; NaN is no time, an infinite one is out of the window below
    r, acc, au = c["receipt"], c["accepted"], c["authorization"]      # what the other side sent: any of it may be missing or of the wrong type
    if not isinstance(r, dict): return "MISSING_FIELD"
    if not isinstance(au, dict): au = {}
    if "nonce" in r or "authorizationHash" in r: return "NONCE_IN_RECEIPT"
    if any(r.get(k) in (None, "") for k in REQUIRED) or not whole(r["checkedAt"]) or not whole(r["expiry"]): return "MISSING_FIELD"
    if (r["version"], r["mode"]) != ("1", "receipt_first_eip3009_nonce"): return "WRONG_MODE"
    try: rd, th = digest({k: v for k, v in r.items() if k != "signature"}), digest(acc)
    except ValueError: return "NOT_CANONICAL"
    if not same(au.get("nonce"), rd): return "NONCE_NOT_RECEIPT_DIGEST"
    if not is_origin(r["issuer"]): return "ISSUER_NOT_ORIGIN"
    if r.get("alg") in (None, ""): return "MISSING_ALGORITHM"
    if r["alg"] != "Ed25519": return "WRONG_ALGORITHM"
    pk = key(c["jwks"], r["keyId"])
    if pk is None: return "KEY_NOT_PUBLISHED"
    if not re.fullmatch(r"0x[0-9a-f]{128}", str(r["signature"])) or not verify(pk, bytes.fromhex(rd[2:]), bytes.fromhex(r["signature"][2:])): return "BAD_SIGNATURE"
    if r["termsHash"] != th: return "TERMS_MISMATCH"
    if r["resource"] != c["requestedUrl"]: return "RESOURCE_MISMATCH"
    if owner(host(r["issuer"]), c["publicSuffixes"]) == owner(host(r["resource"]), c["publicSuffixes"]): return "ISSUER_IS_SELLER"
    if not same(au.get("from"), r["payer"]): return "PAYER_MISMATCH"
    if not isinstance(acc, dict) or not same(au.get("to"), acc.get("payTo")) or not same(au.get("value"), acc.get("amount")): return "PAYMENT_NOT_TERMS"
    if r["verdict"] != "approve": return "NOT_APPROVED"
    if outcome(r, "standing") != "pass" or outcome(r, "intentBinding") != "pass": return "EVIDENCE_FAILED"
    if outcome(r, "payToProof") not in PAYTO_OK: return "PAYTO_FAILED"
    pv = r["intentBinding"].get("policyVersion")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", str(pv)): return "POLICY_NOT_PINNED"
    if c["policyObject"] is None: return "POLICY_UNAVAILABLE"
    try: same_policy = pv == "sha256:" + digest(c["policyObject"])[2:]
    except ValueError: same_policy = False
    if not same_policy: return "POLICY_MISMATCH"
    if uint(au.get("validBefore")) is None or uint(au["validBefore"]) > int(r["expiry"]): return "AUTHORIZATION_OUTLIVES_RECEIPT"
    if not r["checkedAt"] <= c["settledAt"] <= r["expiry"]: return "OUTSIDE_RECEIPT_WINDOW"
    return "BOUND"


def thumbprint(pk):
    """RFC 7638 thumbprint of an Ed25519 key (members per RFC 8037)."""
    b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
    return b64(hashlib.sha256(jcs({"crv": "Ed25519", "kty": "OKP", "x": b64(pk)})).digest())


def parsed(body):
    """The body of a 200 response for the policy. What is not JSON becomes NaN, which has no canonical form and so matches no digest."""
    try: return json.loads(body)
    except ValueError: return math.nan


def decide(c):
    """check(), then the buyer's own list if there is one. An empty list accepts nobody, and neither does anything that is not a list: a string that contains the thumbprint is not one."""
    if isinstance(c.get("policyBody"), str): c = {**c, "policyObject": parsed(c["policyBody"])}
    out, listed = check(c), c.get("acceptedKeys")
    if out != "BOUND" or listed is None: return out
    return "BOUND" if isinstance(listed, list) and thumbprint(key(c["jwks"], c["receipt"]["keyId"])) in listed else "ISSUER_NOT_ALLOWED"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        c = json.loads(Path(sys.argv[1]).read_text()); out = decide(c)
        print(out, *(["-- issuer:", c["receipt"]["issuer"], "key:", thumbprint(key(c["jwks"], c["receipt"]["keyId"])), "(no buyer list given: accept it only if you know this key)"] if out == "BOUND" and c.get("acceptedKeys") is None else [])); sys.exit(out != "BOUND")
    bad = 0
    for c in [c for f in ("vectors.json", "buyer_list.json", "policy_fetch.json") for c in json.loads((Path(__file__).parent / f).read_text())["cases"]]:
        got = decide(c); bad += got != c["expect"]
        print("PASS" if got == c["expect"] else "FAIL", c["name"], got)
    print("ALL PASS" if not bad else f"{bad} FAILED"); sys.exit(bool(bad))
