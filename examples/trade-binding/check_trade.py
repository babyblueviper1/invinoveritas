#!/usr/bin/env python3
"""Check on your own machine that a Hyperliquid trade was the one a signed verdict approved. Nothing is sent to invinoveritas.

  pip install invinoveritas-verify rfc8785
  python3 check_trade.py bundle.json        # {"event": <signed /review event>, "args": <the order terms it bound>}

Reads Hyperliquid's public API only. Exit code 0 = valid or stale, 1 = anything else."""
import json
import sys

from invinoveritas_verify import verify_proof     # recomputes the event id and signature against our published key

import trade_binding

if __name__ == "__main__":
    b = json.load(open(sys.argv[1]))
    out = trade_binding.verify_trade(b["event"], b["args"], verify_proof)
    print(json.dumps(out, indent=2))
    sys.exit(0 if out["valid"] else 1)
