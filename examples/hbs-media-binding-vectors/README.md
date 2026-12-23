# Media-binding test vectors for the HBS image provenance spec

Files for the three vectors listed under "Media binding" in the [spec](https://gist.github.com/TMerlini/ffd44a7f2e2f730cf2be51993bbfcd3e),
each with both carriers (`iTXt` and pixel). Encoded with `@tunnckocore/hbs` 0.5.1 (HBS2), HIGHSCRIPT, size 2, gap 3.

| Vector | Carrier files | Verifier holds the registered file | Payload integrity | Media identity |
|---|---|---|---|---|
| 1. Match | `match_itxt.png`, `match_pixel.png` | yes | pass | match |
| 2. Carrier hash | `carrier_hash_itxt.png`, `carrier_hash_pixel.png` | yes | pass | **mismatch** |
| 3. Original unavailable (proposed by @pipavlo82) | the two files of vector 1 | **no** | pass | **UNVERIFIABLE** |

The registered file is `original.jpg`, SHA-256 `e81b0d573337e3b9b8ef36d727fc77801545ce25121eb6f9f60557f1bbcc5dd2`
([certificate](https://api.babyblueviper.com/media/e81b0d573337e3b9b8ef36d727fc77801545ce25121eb6f9f60557f1bbcc5dd2/certificate)).
`expected.json` has the SHA-256 of every file and the expected result of every case.

```
npm i --ignore-scripts @tunnckocore/hbs@0.5.1 sharp
node vectors.mjs
```

## Notes
- A picture cannot contain the hash of its own final bytes. In vector 2, `media_sha256` is the hash of the carrying picture *before* the payload
  was added (`carrier_*_before_embedding.png`), which is the mistake an implementer would make.
- The carriers are reduced copies of the picture (480 px wide for `iTXt`, a 40x40 miniature for pixel). Identity is decided by the payload's
  digest and the registered file, never by the carrier.
- The payloads hold only `vector` and `media_sha256`. The attestation fields and `l4_signature` are not in them, so these vectors say nothing
  about who made the claim.
- `media_phash` is not covered: the spec has not fixed its algorithm yet.
- When integrity fails, `vectors.mjs` reports identity as `NOT_EVALUATED`. That word is ours, not the spec's.
