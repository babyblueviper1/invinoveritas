# Receipt Gate: an independent check of a proof bundle and its key rotation

> **Maintained copy:** this folder is the first-round snapshot. The same checker, extended to an action receipt and the session attestations, is kept at [preaction-governance-conformance `examples/receipt-gate-verifier-architecture-35710`](https://github.com/babyblueviper1/preaction-governance-conformance/tree/274362c/examples/receipt-gate-verifier-architecture-35710).

[Vertice's Receipt Gate](https://github.com/verticecriativo/receipt-gate-evidence) signs a receipt for every action an agent takes, chains the receipts, batches them into RFC 9162 Merkle trees and anchors each batch head on Bitcoin (OpenTimestamps) and on Ethereum Sepolia.

`check_bundle.py` checks one of its proof bundles, plus the public key-rotation record, **without Vertice's code or its offline verifier page**. It was written from two texts only: Vertice's Verifier-side notes (v2, field map `f0fce03`, sent 14 Dec 2026) and the public NOTICE in `receipt-gate-evidence` at `240e348`. The Bitcoin merkle roots are compared with **our own Bitcoin node**, not an explorer.

This checker is ours (invinoveritas). Vertice did not write it or review its code.

## Result (14 Dec 2026)

`run-2026-12-14.txt`: **ALL PASS: 42 checks pass, 1 finding**.

| what | how it was recomputed |
|---|---|
| Pin | `sha256(raw 32-byte Ed25519 key)` = `sha256:9115f435…7aac`, the pin Vertice sent over a second channel; the keyring and the rotation record's `newPublicKeyHex` agree |
| Signatures | Ed25519 over `JCS(record)` (RFC 8785) for receipts #35710, #35777, #35778, #35779, #35918, all under the new key |
| Inclusion | RFC 9162 path from `JCS(#35710)` (index 0, tree size 67) reaches batch head #35777's root |
| Head chain | #35777's `previousHeadDigest` = #35710's `headDigest`; `headDigest = sha256(JCS(head))` |
| Bitcoin | `head-35777.json` = `JCS(record)`; its SHA-256 is the `stampedDigest`; the `.ots` walks to merkle root `e5fbbb3a…7c40` = block 979990 on our node |
| Sepolia | `head(1250)` on log `0x94fb39af…8cb8` returns the head's `headDigest` |
| Rotation #35709 | signed by the new key; the old key's continuity signature verifies over the 671-byte handover (and fails with cutoff + 1); the record's digest is #35710's `previousRecordDigest`, so the rotation sits on the chain |
| Cutoff heads | head #33377: earliest attestation block 979802 (10:38:48 UTC, 8 min after the 10:30:40 exposure; a second attestation at 979804). Head #33207: block 979782 (07:43:47 UTC, 2 h 47 min before the exposure). Both merkle roots match our node |

Four tampered copies fail: one byte changed in the receipt, the leaf index, the batch root, or the head file.

## Findings sent to Vertice

1. **`headDigest` was not defined in the notes.** It recomputes as `sha256(JCS(head))`, found by trying candidates. Vertice will add the line.
2. **Naming:** the rotation record's `cutoff.headDigest` and the keyring's `cutoffHeadDigest` hold the record digest `sha256(JCS(record))` of #33377, while a record's own `headDigest` field is `sha256(JCS(head))`. Same name, two values. The checker tests the binding that holds and reports the name as a finding. Vertice will document it next to the signed record and rename the field from the next rotation.
3. **Not covered by this bundle:** the sealed-content claim (receipt #35710 is a batch head, not an action receipt) and the session attestation. Vertice is sending one of each.

## What this does not show

- That the receipts describe what the agent really did: the gate signs what it observed, and the gate key and the user key sit on the same machine (Vertice's own trust model).
- Precedence for #33208 to #33377: those rest on the OpenTimestamps calendars' receipt time, not on Bitcoin (as Vertice's corrected NOTICE says). Bitcoin alone covers up to #33207.
- Bitcoin block timestamps are miner-set and accepted up to about two hours ahead of real time, so the block times above bound the heads only to that precision.
- Sepolia is a testnet.

## Rerun

```
python3 -m zipfile -e bundle/receipt-35710-proof-2026-12-13T221004.zip /tmp/rg
python3 -I check_bundle.py /tmp/rg/receipt-35710-proof-2026-12-13T221004 \
  --pin sha256:9115f43529f27067b89642c4e47c1acf101251437763b6f4ad8923e32b156aac \
  --btc-cli bitcoin-cli --sepolia-rpc https://ethereum-sepolia-rpc.publicnode.com --rotation notice
```

Needs Python 3.9+ and `cryptography`. The Sepolia read also needs `pycryptodome` or `eth-utils` for the keccak selector. Get the pin from Vertice, not from this page: a pin copied from the same place as the bundle proves only that the bundle is consistent, not who signed it.

Inputs are pinned in `SHA256SUMS`: the bundle zip as Vertice exported it (`proof.json` sha256 `6fcb4aca…9b22`), and the notice files as published at `receipt-gate-evidence@240e348`.
