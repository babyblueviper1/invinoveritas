# ERC-8299 Case 4: an independent recompute of the re-signed branch

This recomputes the Case 4 re-signed-branch values that ethereum/ERCs#1810 added in `2114542` (from giskard09's replay). It builds them from the spec text alone: Sections 1, 3 and 4, the Case 1 identity URI, and the Case 3 domain and fields. It uses `eth_account` / `eth_abi` (Python) rather than Foundry `cast`, so it shares no tooling with the two checks already on the thread.

```
pip install eth-account eth-abi   # in a venv
python3 -I recompute_case4.py
```

Result at `2114542` (2026-11-30):
- the Case 3 `commitmentHash` matches;
- all six Case 4 values match: `rawInputHash`, `sanitizationPipelineHash`, `commitmentHash`, `digest`, the signature (deterministic RFC 6979 re-sign) and the recovered signer `0x3C44…93BC`;
- with `0x7099…79C8` as the only accepted attestor, check 1 fails, so the result is **refuted**, as the spec says.

The signing key is the spec's publicly known test key. Never use it outside testing.
