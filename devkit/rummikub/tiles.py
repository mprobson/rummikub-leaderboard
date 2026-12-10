"""Tile encoding, deck construction, and tile values.

A tile is a short string: "<1-13><color>" where color is one of R, B, Y, K
(red, blue, yellow, black), e.g. "7R"; or "JOKER". Standard Rummikub deck:
2 copies of each of the 52 numbered tiles plus 2 jokers = 106 tiles.
"""
from __future__ import annotations

import random

COLORS = ("R", "B", "Y", "K")
NUMBERS = tuple(range(1, 14))
JOKER = "JOKER"
COPIES_PER_TILE = 2
JOKER_COUNT = 2
JOKER_VALUE = 30
DECK_SIZE = len(COLORS) * len(NUMBERS) * COPIES_PER_TILE + JOKER_COUNT  # 106


class TileError(ValueError):
    """Raised for malformed tile codes."""


def parse_tile(code: str) -> tuple[int | None, str | None]:
    """Return (number, color); (None, None) for a joker. Raises TileError."""
    if not isinstance(code, str):
        raise TileError(f"tile code must be a string, got {code!r}")
    code = code.strip().upper()
    if code == JOKER:
        return (None, None)
    if len(code) < 2 or code[-1] not in COLORS or not code[:-1].isdigit():
        raise TileError(f"bad tile code: {code!r}")
    number = int(code[:-1])
    if number not in NUMBERS:
        raise TileError(f"number out of range in {code!r}")
    return (number, code[-1])


def is_valid_tile(code) -> bool:
    try:
        parse_tile(code)
        return True
    except TileError:
        return False


def normalize_tile(code: str) -> str:
    """Canonical form: uppercased, stripped."""
    return code.strip().upper()


def tile_value(code: str) -> int:
    """Point value of a tile left in hand at game end (joker = 30)."""
    number, _ = parse_tile(code)
    return JOKER_VALUE if number is None else number


def sort_key(code: str):
    """Deterministic ordering: numbered tiles by (color, number), jokers last."""
    number, color = parse_tile(code)
    if number is None:
        return (1, "", 0)
    return (0, color, number)


def new_deck() -> list[str]:
    deck = [
        f"{n}{c}" for c in COLORS for n in NUMBERS for _ in range(COPIES_PER_TILE)
    ]
    deck += [JOKER] * JOKER_COUNT
    return deck


def shuffle_deck(deck: list[str], rng: random.Random | None = None) -> list[str]:
    rng = rng or random
    deck = list(deck)
    rng.shuffle(deck)
    return deck
