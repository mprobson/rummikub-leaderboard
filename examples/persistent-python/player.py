#!/usr/bin/env python3
"""Minimal persistent-mode player: NDJSON message loop; always draws.

One JSON message per line on stdin/stdout, process stays alive for the game:
  {"type":"init"} -> {"type":"ready"}
  {"type":"turn", ...} -> {"type":"draw"}        (this starter always draws)
  {"type":"game_over"} -> exit

Replace the turn branch with your own algorithm. See docs/PROTOCOL.md.
"""
import json
import sys


def main():
    for line in sys.stdin:  # one JSON message per line
        msg = json.loads(line)
        mtype = msg.get("type")
        if mtype == "init":
            reply = {"type": "ready"}
        elif mtype == "turn":
            reply = {"type": "draw"}  # ... your algorithm here ...
        elif mtype == "game_over":
            break
        else:
            reply = {"type": "draw"}
        print(json.dumps(reply), flush=True)  # flush is mandatory in this mode


if __name__ == "__main__":
    main()
