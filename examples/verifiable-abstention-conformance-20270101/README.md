# Verifiable Abstention v3 draft: independent check of the 38 vectors, and 13 more

A checker written from the text of `erc-xxxx-v3.md` (v3 draft, 2027-01-01) and the layout of the vector file. The author's `verify-vectors-v3.py` and `verify-v3-signatures.py` were not read or run.

Package: https://github.com/minikwave/erc-xxxx at `5a521d4a99f38bd46f20d13e0b138cff66229c12`
`verdict-vectors-v3.json` SHA-256 `d9d84bbdccd297add56b50892019893fa32639e56b63354090b16a65554f6413`
`extra-vectors.json` SHA-256 `83c25b7246136dcbd50181ce5fff3ac3c799816bee9877cf2bfe7256a903ec2e`

```
pip install eth-utils eth-keys "eth-hash[pycryptodome]"
python3 check_verifiable_abstention_v3.py verdict-vectors-v3.json extra-vectors.json
```

The full output is in `output.txt`.

- 38/38 vectors match: digests, the signed receipt, the five attestation digests and signatures, validity, freshness, effective verdict, reason, disposition, attestation result and alternative policies. Both type hashes, the domain separator and the `criteriaHash` worked values match too.
- Each rule was then switched off, one at a time. 28 of 41 are noticed by a vector. The other 13 are not. Every signature in the file is valid, so a checker that never verifies a signature still scores 38/38.
- `extra-vectors.json` adds one input for each of the 13. All match, and each is noticed by its own rule only (beside the gate that requires an attestation at all). The 51 inputs together notice all 41 rules.

| Extra inputs | Rule |
| --- | --- |
| X01 to X03 | `evidenceRuleHash` zero; `observationFinality` 0 and 3 on a `PASS` |
| X04, X05 | receipt signed by another key; the evaluator's signature in high-s form |
| X06, X07 | the same two for the attestation |
| X08 to X12 | attestation for another `requestId`, `targetContract`, `evaluator`, `client`, `provider` |
| X13 | attestation used before `attestedAt` |

They use the same layout and domain as the draft's file, and are signed with the synthetic test keys the draft publishes. `make_extra_vectors.py` rebuilds the file byte for byte. The draft does not name three of the errors, so these names are ours: `InvalidSignature`, `ATTESTATION_SIGNATURE_INVALID`, `ATTESTATION_NOT_YET_VALID`.

Not evaluated: ERC-1271, the two Solidity contracts, and the consumption calls beyond the disposition. The 41 rules are the ones this checker switches off, not every requirement in the draft. The check of the earlier draft is in `../verifiable-abstention-conformance-20261225`.
