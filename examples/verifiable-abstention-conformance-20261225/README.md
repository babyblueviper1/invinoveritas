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
