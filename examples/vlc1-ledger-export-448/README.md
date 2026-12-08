# /ledger export, entries 40 to 448, for vlc-1 grading

`export.jsonl` (sha256 `104650667265f85d41ed9bdc8e3787195d602f7829028880abc0ec20fdc30098`) is the file graded on
MattyIceMatrix/vlc-1#3. Structural L2 with `adapters/invinoveritas-ledger-l2.json`; entry 448 is the first
`invinoveritas.ledger_checkpoint.v1`.

Layout, so the bytes can be rebuilt:
- One JSON object per line, written with Python `json.dumps(obj, ensure_ascii=False)`, i.e. the default separators
  `", "` and `": "`, keys in insertion order. Each line ends with `\n`, including the last.
- Lines 1 to 409, entries 40 to 448: `class` ("ledger-entry"), `entry`, `content_hash`, `prev_head_hash`, `head_hash`,
  `record_canonical`. The chain fields are as served at `GET /ledger/{n}`. `record_canonical` is
  `json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))` of the served record, and its
  SHA-256 is `content_hash`.
- Line 410: `{"class": "chain-head", ...}` followed by the kind-30078 head event for entry 448 as nos.lol returned it, in
  the relay's key order (`content`, `created_at`, `id`, `kind`, `pubkey`, `sig`, `tags`). Its head is
  `bc211878bd6fddc00d7163497296c0a1df55a959d0132ea2d1a90efb49c9acfe`.
