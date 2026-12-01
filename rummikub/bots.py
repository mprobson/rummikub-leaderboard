"""Baseline players used to fill empty seats and to test the runner.

Each bot is a callable taking a turn document (the same dict the protocol sends)
and returning a bare reply: {"board": ..., "hand": ...} or {"draw": true}.
"""
from __future__ import annotations

import random
from itertools import combinations

from .engine import hand_total, is_valid_set
from .tiles import tile_value


def enumerate_moves(board, hand, *, melded: bool, min_meld: int):
    """All (new_board, new_hand) moves that play at least one hand tile: new
    melds from the hand, plus single-tile extensions of existing board sets."""
    moves = []
    for size in (3, 4):
        if len(hand) < size:
            break
        for combo in combinations(range(len(hand)), size):
            tiles = [hand[i] for i in combo]
            if not is_valid_set(tiles):
                continue
            points = sum(tile_value(t) for t in tiles)
            if not melded and points < min_meld:
                continue
            remaining = list(hand)
            for i in combo:
                remaining.remove(hand[i])
            moves.append((board + [tiles], remaining))
    if melded:  # extending existing sets only counts after the initial meld
        for si, s in enumerate(board):
            for t in hand:
                if is_valid_set(s + [t]):
                    nb = [list(x) for x in board]
                    nb[si] = s + [t]
                    remaining = list(hand)
                    remaining.remove(t)
                    moves.append((nb, remaining))
    return moves


def random_legal_bot(rng: random.Random | None = None):
    rng = rng or random.Random()

    def fn(doc: dict) -> dict:
        moves = enumerate_moves(
            doc["board"], doc["hand"],
            melded=doc.get("you_melded", False),
            min_meld=doc["rules"]["initial_meld_minimum"],
        )
        if not moves:
            return {"draw": True}
        board, hand = rng.choice(moves)
        return {"board": board, "hand": hand}

    return fn


def greedy_bot(rng: random.Random | None = None):
    """Plays the move that leaves the lowest total value in hand."""
    rng = rng or random.Random()

    def fn(doc: dict) -> dict:
        moves = enumerate_moves(
            doc["board"], doc["hand"],
            melded=doc.get("you_melded", False),
            min_meld=doc["rules"]["initial_meld_minimum"],
        )
        if not moves:
            return {"draw": True}
        best = min(hand_total(h) for _, h in moves)
        board, hand = rng.choice([m for m in moves if hand_total(m[1]) == best])
        return {"board": board, "hand": hand}

    return fn


def make_bot(difficulty: str, seed: int | None = None):
    rng = random.Random(seed)
    if difficulty == "greedy":
        return greedy_bot(rng)
    return random_legal_bot(rng)
