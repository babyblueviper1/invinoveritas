# check-payment cases (for a reproducible corpus, e.g. TSUNAGI check-payment-v0)

Seven cases for `../check_payment.py`. Each stands without a live node: `rpc.json` holds the recorded answers to every RPC read
the checker makes for that tx (written with `--record`, replayed with `--replay`), and the verdict lookup is off (`--offline`).

```
python3 run_cases.py            # 7/7, no network
```

| case | settled | reviewed | what it shows |
|---|---|---|---|
| accept-onesource-reviewed-with-args | VERIFIED | VERIFIED | real OneSource purchase; nonce = decision_ref; bound payer/payee/amount match chain and signed args hash |
| accept-variable-price-reviewed | VERIFIED | VERIFIED | real Synap402 per-request payment governed by its verdict |
| accept-unreviewed-random-payment | VERIFIED | NOT REVIEWED | a random live EIP-3009 payment on Base: settled, no verdict |
| refuse-verdict-of-another-payment | VERIFIED | INVALID | a real verdict presented for a different payment |
| refuse-untrusted-key | VERIFIED | INVALID | same content re-signed under a valid key not on the trusted list |
| refuse-one-byte-changed-in-verdict | VERIFIED | INVALID | one byte of the verdict content changed |
| refuse-bound-args-edited | VERIFIED | INVALID | bound args edited (amount) |

`expected.json` in each case holds the two answers on their own. A checker with the trusted-key check removed fails
`refuse-untrusted-key` (negative control). The recorded answers come from base-rpc.publicnode.com on 2026-12-06; a live-RPC
score belongs in a separate row, so a node outage never reads as a disagreement.
