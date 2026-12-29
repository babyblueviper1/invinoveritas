# Second implementation of the nenrin-ring-v1 builder

Rebuilds the monthly rings published in
[mcp-conduct-register](https://github.com/ogasurfproject-jpg/mcp-conduct-register) (Toshikatsu Oga) in Node.js, with no dependencies.

- `make_ring.js` rebuilt the August 2026 rings and is unchanged since September. It does not read witness records.
- `make_ring_v2.js` also covers the ring chain, the witness records and the conduct-v1.1 columns.

```
git clone https://github.com/ogasurfproject-jpg/mcp-conduct-register
node make_ring_v2.js mcp-conduct-register                    # every published ring, byte for byte
node make_ring_v2.js mcp-conduct-register --columns v1.1     # sha256 of each ring under the v1.1 columns
```

Results on 2026-12-29, register commit 8471de8:

- Published rings, August to November: 34 of 34 identical bytes.
- v1.1 columns, September to November: 26 of 26 identical to the output of `make_ring.py --columns v1.1` on the same inputs.
- One changed history record gives a mismatch, and one changed witness record stops the build.

What this does not show: `make_ring_v2.js` was written while reading `make_ring.py`, so it is a second implementation but not a
clean-room one. If the original misreads the specification, this repeats it. We are also a witness in the September ring of the
gate, under four names, so we are not a disinterested party for that month.
