#!/usr/bin/env bash
# Always "plays" a no-op: returns the board and hand unchanged.
python3 -c 'import sys, json; d = json.load(sys.stdin); print(json.dumps({"board": d["board"], "hand": d["hand"]}))'
