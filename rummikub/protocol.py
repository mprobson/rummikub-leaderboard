"""The stdin/stdout JSON contract between the tournament runner and student code.

Once per turn the runner writes one JSON document to the student program's
stdin (build_turn_input) and reads one JSON document from its stdout
(parse_player_output). The engine separately validates legality.
"""
from __future__ import annotations

import json

from .tiles import is_valid_tile, normalize_tile

# Turn outcomes recorded in the database by the runner.
STATUS_OK = "ok"            # legal play
STATUS_DRAW = "draw"        # explicit draw (a pass also maps here)
STATUS_INVALID = "invalid"  # engine rejected the move
STATUS_ERROR = "error"      # crash, non-zero exit, bad JSON, bad schema
STATUS_TIMEOUT = "timeout"  # exceeded the wall-clock time limit


class ProtocolError(ValueError):
    """Student stdout did not conform to the protocol."""


def build_turn_input(
    *, game_id, turn, player_id, you_melded, board, hand, players, rules, limits
) -> str:
    """Serialize the per-turn stdin document for `player_id`.

    `you_melded` tells the player whether they have already made their initial
    meld — needed because each turn runs as a fresh process with no memory.
    """
    doc = {
        "game_id": game_id,
        "turn": turn,
        "you": player_id,
        "you_melded": bool(you_melded),
        "hand": [normalize_tile(t) for t in hand],
        "board": [[normalize_tile(t) for t in s] for s in board],
        "players": players,
        "rules": rules,
        "limits": limits,
    }
    return json.dumps(doc)


def parse_player_output(text: str) -> tuple[str, list | None, list | None]:
    """Parse student stdout.

    Returns (STATUS_DRAW, None, None) for {"draw": true}, or
    (STATUS_OK, new_board, new_hand) for a full-state move.
    Raises ProtocolError for anything else.
    """
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"stdout is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise ProtocolError("stdout JSON must be an object")
    keys = set(doc)
    if keys == {"draw"}:
        if doc["draw"] is not True:
            raise ProtocolError("'draw' must be true")
        return STATUS_DRAW, None, None
    if keys == {"board", "hand"}:
        board, hand = doc["board"], doc["hand"]
        if not isinstance(board, list) or not all(isinstance(s, list) for s in board):
            raise ProtocolError("'board' must be a list of tile-lists")
        if not isinstance(hand, list):
            raise ProtocolError("'hand' must be a list of tiles")
        flat = [t for s in board for t in s] + hand
        if not all(isinstance(t, str) and is_valid_tile(t) for t in flat):
            raise ProtocolError("board/hand contain invalid tile codes")
        return (
            STATUS_OK,
            [[normalize_tile(t) for t in s] for s in board],
            [normalize_tile(t) for t in hand],
        )
    raise ProtocolError(
        'output must be {"draw": true} or {"board": [...], "hand": [...]}'
    )
