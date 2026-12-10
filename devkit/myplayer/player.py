#!/usr/bin/env python3
"""Minimal Rummikub player: read one JSON turn on stdin, always draw.

This is just the I/O skeleton — replace main() with your own algorithm.
See docs/PROTOCOL.md for the full protocol.
"""
import json
import sys


def main():
    turn = json.load(sys.stdin)  # the whole turn is one JSON document
    # turn has: game_id, turn, you, you_melded, hand, board, players, rules, limits
    # ... your algorithm here ...
    print(json.dumps({"draw": True}))  # this starter always draws


if __name__ == "__main__":
    main()
