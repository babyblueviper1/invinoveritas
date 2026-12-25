# Verifiable Abstention v2 draft: independent check of the 18 vectors

A checker written from the text of `erc-xxxx.md` (v2 draft, 2026-12-25). The author's `verify-vectors.py` was not read or run.

Package: https://github.com/minikwave/erc-xxxx/releases/tag/v2-draft
SHA-256 `a3e4debb474930d3b352347c921a5a975ce3eeaebf64c770ae604f441908298f`

```
pip install eth-utils "eth-hash[pycryptodome]"
python3 check_verifiable_abstention.py verdict-vectors.json
```

The full output is in `output.txt`.

- 18/18 vectors match: digests, structural and binding validity, effective verdict, reason, disposition, stored-state errors, the alternative policies, V07 after its deadline, V10's four replays and V11's paired receipt. The type hash, domain separator, both `criteriaHash` worked values and the digest table match too.
- Each rule was then switched off, one at a time. 11 of 21 are noticed by a vector. The other 10 are not: a checker without them still scores 18/18. They include `now >= validUntil` for a recorded `PASS`, and `now < observedAt`.
- V01 and V11 match only if an independence policy is read as needing the signed `INDEPENDENT` value alone. Read with Independence rule 3 (a separate attestation is also required), both would be `HOLD`.
- V04 and V07 set the consumer's expected `criteriaHash` to zero. With a real expected value, step 2 rejects both receipts as `BindingMismatch`.

Not evaluated: signatures (no vector carries one), ERC-1271, the two Solidity contracts, and the consumption calls beyond the disposition.

## With ten extra inputs

[Pavlo Tvardovskyi's replay](https://github.com/pipavlo82/erc8373-independent-review/tree/fe635086fb6b5b8a5fcef4e62277aab92ea5c63d/verifiable-abstention-independence-20261225) reproduced the 11/21 split with a separate reader and adds one input for each of the other ten rules (`results/witnesses.json`, SHA-256 `914652069916ec08b31feeb6ebb8d4ec2ddbe67da9691563f1f761df356098be`). Pass that file as the second argument:

```
python3 check_verifiable_abstention.py verdict-vectors.json witnesses.json
```

10/10 match, with the rule on and with it off, and each input is noticed by its own rule only. The 18 vectors and the ten inputs together notice all 21 rules. The ten inputs are unsigned. The 21 rules are the ones this checker switches off, not every requirement in the draft. Output: `output-with-extra-inputs.txt`.
