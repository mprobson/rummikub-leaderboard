#!/usr/bin/env python3
"""Persistent-mode starter player: stays alive for a whole game and speaks
newline-delimited JSON (one message per line on stdin/stdout).

    {"type":"init", ...}   -> {"type":"ready"}
    {"type":"turn", ...}   -> {"type":"move","board":...,"hand":...} | {"type":"draw"}
    {"type":"game_over",..} -> exit

Because the process persists, you may keep ANY internal state between turns
(here: just whether we have melded). The engine still enforces the per-turn
time limit — on timeout your process is killed and respawned next turn, so
accumulated state is lost. Flush after every message!
"""
import itertools
import json
import sys


def tile_number(t: str) -> int:
    return 0 if t == "JOKER" else int(t[:-1])


def tile_value(t: str) -> int:
    return 30 if t == "JOKER" else tile_number(t)


def is_valid_set(tiles) -> bool:
    if not 3 <= len(tiles) <= 13:
        return False
    jokers = sum(1 for t in tiles if t == "JOKER")
    known = [t for t in tiles if t != "JOKER"]
    if known and len(known) + jokers <= 4:
        if len({tile_number(t) for t in known}) == 1 and len({t[-1] for t in known}) == len(known):
            return True
    if len({t[-1] for t in known}) <= 1:
        nums = sorted(tile_number(t) for t in known)
        if len(set(nums)) == len(nums) and len(nums) + jokers <= 13:
            span = (nums[-1] - nums[0] + 1) if nums else 1
            if span - len(nums) <= jokers:
                return True
    return False


def decide(msg: dict) -> dict:
    """Turn message -> reply. Starter strategy: first legal 3-4 tile set in
    hand (respecting the initial-meld minimum), otherwise draw."""
    hand = msg["hand"]
    melded = msg.get("you_melded", False)
    min_meld = msg["rules"]["initial_meld_minimum"]
    for size in (3, 4):
        for combo in itertools.combinations(range(len(hand)), size):
            tiles = [hand[i] for i in combo]
            if is_valid_set(tiles) and (melded or sum(tile_value(t) for t in tiles) >= min_meld):
                remaining = list(hand)
                for i in combo:
                    remaining.remove(hand[i])
                return {"type": "move", "board": msg["board"] + [tiles], "hand": remaining}
    return {"type": "draw"}


def main():
    for line in sys.stdin:  # one JSON message per line
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            print(json.dumps({"type": "draw"}), flush=True)
            continue
        mtype = msg.get("type")
        if mtype == "init":
            reply = {"type": "ready"}
        elif mtype == "turn":
            reply = decide(msg)
        elif mtype == "game_over":
            break
        else:
            reply = {"type": "draw"}
        print(json.dumps(reply), flush=True)  # flush is mandatory in persistent mode


if __name__ == "__main__":
    main()
