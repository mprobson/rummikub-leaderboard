#!/usr/bin/env python3
"""Minimal Rummikub player (starter code).

Reads one JSON turn document from stdin, writes one JSON move to stdout.
Strategy: play the first legal 3-4 tile set found in hand (respecting the
initial-meld minimum), otherwise draw. Replace main() with your algorithm.
"""
import itertools
import json
import sys


def tile_number(t: str) -> int:
    return 0 if t == "JOKER" else int(t[:-1])


def tile_value(t: str) -> int:
    return 30 if t == "JOKER" else tile_number(t)


def is_valid_set(tiles) -> bool:
    """A legal run (same color, consecutive, 3-13 tiles) or group (same
    number, 3-4 distinct colors); jokers are wild."""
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


def main():
    doc = json.load(sys.stdin)  # the whole turn arrives as one JSON document
    hand = doc["hand"]
    melded = doc.get("you_melded", False)
    min_meld = doc["rules"]["initial_meld_minimum"]
    for size in (3, 4):  # starter: tries only 3-4 tile sets; extend as you like
        for combo in itertools.combinations(range(len(hand)), size):
            tiles = [hand[i] for i in combo]
            if is_valid_set(tiles) and (melded or sum(tile_value(t) for t in tiles) >= min_meld):
                remaining = list(hand)
                for i in combo:
                    remaining.remove(hand[i])
                print(json.dumps({"board": doc["board"] + [tiles], "hand": remaining}))
                return
    print(json.dumps({"draw": True}))


if __name__ == "__main__":
    main()
