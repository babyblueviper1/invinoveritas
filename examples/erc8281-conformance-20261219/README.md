# ERC-8281: live verification of the first Base Sepolia commitment (2026-12-19)

Independent live run of the reference verifier against the first commitment on the Base Sepolia
reference deployment `0xf29588e8dCCf6fD54857B49512c2Bd6EBA7Be641`, posted by the author at
https://ethereum-magicians.org/t/28399/39.

- `verify.mjs`: the reference verifier as merged on ethereum/ERCs master (after #2402),
  sha256 `330a1f81299e82bce91a072c73f2ccb9cb0092361c85e8f38ff6a87255de9037`.
- `run.mjs`: the envelope and the 109-byte observation exactly as posted, run against two
  independent public RPC endpoints (sepolia.base.org, base-sepolia-rpc.publicnode.com).
- `result.json`: output.

| case | sepolia.base.org | publicnode |
|---|---|---|
| genuine envelope + observation | valid | valid |
| observation with one bit flipped | reject `digest_mismatch` | reject `digest_mismatch` |
| tx_hash with the last nibble changed | reject `receipt_not_found` | reject `receipt_not_found` |

Rerun: `node run.mjs` (Node 18+, no dependencies).
Not covered: one transaction, one chain, the sha2-256 path only; the RPC endpoints are trusted
for the receipt they return (the verifier binds it to tx_hash, but does not check a block proof).
