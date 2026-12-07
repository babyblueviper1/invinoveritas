"""Recover the signer of an EIP-3009 transferWithAuthorization signature, standard library only.

Keccak-256 (the pre-NIST padding Ethereum uses; hashlib's sha3_256 is NOT it) and secp256k1 public-key recovery, using the
curve arithmetic in bip340.py. Used by check.py to confirm offline that the signature in trace.json was made by the payer
the verdict bound. Verification only; nothing here signs."""
import bip340

_RC = [0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000, 0x000000000000808B, 0x0000000080000001,
       0x8000000080008081, 0x8000000000008009, 0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
       0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003, 0x8000000000008002, 0x8000000000000080,
       0x000000000000800A, 0x800000008000000A, 0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
_M = (1 << 64) - 1


def _rol(x, n):
    return ((x << n) | (x >> (64 - n))) & _M if n else x


def _f(a):
    for rc in _RC:
        c = [a[x][0] ^ a[x][1] ^ a[x][2] ^ a[x][3] ^ a[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
        a = [[a[x][y] ^ d[x] for y in range(5)] for x in range(5)]
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rol(a[x][y], _ROT[x][y])
        a = [[b[x][y] ^ (~b[(x + 1) % 5][y] & b[(x + 2) % 5][y]) for y in range(5)] for x in range(5)]
        a[0][0] ^= rc
    return a


def keccak256(data: bytes) -> bytes:
    rate = 136
    q = rate - len(data) % rate              # pad10*1 with Keccak's 0x01 domain bits: 1..rate bytes
    msg = bytearray(data) + (b"\x81" if q == 1 else b"\x01" + b"\x00" * (q - 2) + b"\x80")
    a = [[0] * 5 for _ in range(5)]
    for off in range(0, len(msg), rate):
        blk = msg[off:off + rate]
        for i in range(rate // 8):
            x, y = i % 5, i // 5
            a[x][y] ^= int.from_bytes(blk[8 * i:8 * i + 8], "little")
        a = _f(a)
    return b"".join(a[i % 5][i // 5].to_bytes(8, "little") for i in range(4))


def _addr_from_point(pt) -> str:
    return "0x" + keccak256(pt[0].to_bytes(32, "big") + pt[1].to_bytes(32, "big"))[-20:].hex()


def ecrecover(digest: bytes, sig: bytes) -> str:
    """Address that produced the 65-byte r||s||v signature over the 32-byte digest (v = 27/28 or 0/1). Raises ValueError."""
    if len(sig) != 65:
        raise ValueError("signature must be 65 bytes")
    r, s, v = int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:64], "big"), sig[64]
    v = v - 27 if v >= 27 else v
    if not (0 < r < bip340.N and 0 < s < bip340.N and v in (0, 1)):
        raise ValueError("signature out of range")
    y2 = (pow(r, 3, bip340.P) + 7) % bip340.P
    y = pow(y2, (bip340.P + 1) // 4, bip340.P)
    if y * y % bip340.P != y2:
        raise ValueError("r is not an x coordinate on the curve")
    if y & 1 != v:
        y = bip340.P - y
    z = int.from_bytes(digest, "big")
    rinv = pow(r, -1, bip340.N)
    q = bip340._add(bip340._mul((r, y), s * rinv % bip340.N), bip340._mul(bip340.G, (-z * rinv) % bip340.N))
    if q is None:
        raise ValueError("recovered point at infinity")
    return _addr_from_point(q)


def _u(x) -> bytes:
    return int(x).to_bytes(32, "big")


def _a(addr) -> bytes:
    return bytes(12) + bytes.fromhex(addr.lower().removeprefix("0x"))


def transfer_with_authorization_digest(auth, chain_id, verifying_contract, name="USD Coin", version="2") -> bytes:
    """EIP-712 digest of TransferWithAuthorization for the token's domain (USDC: name "USD Coin", version "2")."""
    dt = keccak256(b"EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)")
    dom = keccak256(dt + keccak256(name.encode()) + keccak256(version.encode()) + _u(chain_id) + _a(verifying_contract))
    tt = keccak256(b"TransferWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)")
    st = keccak256(tt + _a(auth["from"]) + _a(auth["to"]) + _u(auth["value"]) + _u(auth["validAfter"]) + _u(auth["validBefore"])
                   + bytes.fromhex(auth["nonce"].lower().removeprefix("0x")))
    return keccak256(b"\x19\x01" + dom + st)
