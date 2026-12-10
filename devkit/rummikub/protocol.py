"""The stdin/stdout contract between the tournament runner and student code.

Two execution modes share one document schema:

- **per-turn** (default): the runner spawns the program once per turn; the turn
  arrives as one JSON document on stdin (build_turn_input) and the move as one
  JSON document on stdout (parse_player_output).
- **persistent**: the program stays alive for a whole game and speaks
  newline-delimited JSON — init_message, then one turn_message per turn, each
  answered by a one-line reply (parse_reply), then game_over_message.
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

# Persistent-mode envelope message types.
MSG_INIT = "init"
MSG_READY = "ready"
MSG_TURN = "turn"
MSG_MOVE = "move"
MSG_DRAW = "draw"
MSG_GAME_OVER = "game_over"


class ProtocolError(ValueError):
    """Output did not conform to the protocol."""


def _turn_doc(*, game_id, turn, player_id, you_melded, board, hand, players, rules, limits) -> dict:
    """The per-turn state document. `you_melded` tells the player whether they
    have already made their initial meld — needed because a per-turn process
    has no memory (in persistent mode they can also track it themselves)."""
    return {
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


def build_turn_input(**fields) -> str:
    """Serialize the per-turn stdin document (per-turn mode)."""
    return json.dumps(_turn_doc(**fields))


def turn_message(**fields) -> dict:
    """Wrap a turn document in the persistent-mode envelope."""
    return {"type": MSG_TURN, **_turn_doc(**fields)}


def init_message(*, player_id, game_id, players, rules, limits) -> dict:
    return {
        "type": MSG_INIT,
        "player_id": player_id,
        "game_id": game_id,
        "players": players,
        "rules": rules,
        "limits": limits,
    }


def game_over_message(*, game_id, winner, scores) -> dict:
    return {"type": MSG_GAME_OVER, "game_id": game_id, "winner": winner, "scores": scores}


def _loads(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"not valid JSON: {exc}") from exc


def _parse_board_hand(doc) -> tuple[list, list]:
    """Validate a {"board": ..., "hand": ...} payload; return normalized copies."""
    board, hand = doc["board"], doc["hand"]
    if not isinstance(board, list) or not all(isinstance(s, list) for s in board):
        raise ProtocolError("'board' must be a list of tile-lists")
    if not isinstance(hand, list):
        raise ProtocolError("'hand' must be a list of tiles")
    flat = [t for s in board for t in s] + hand
    if not all(isinstance(t, str) and is_valid_tile(t) for t in flat):
        raise ProtocolError("board/hand contain invalid tile codes")
    return (
        [[normalize_tile(t) for t in s] for s in board],
        [normalize_tile(t) for t in hand],
    )


def parse_player_output(text: str) -> tuple[str, list | None, list | None]:
    """Parse per-turn stdout.

    Returns (STATUS_DRAW, None, None) for {"draw": true}, or
    (STATUS_OK, new_board, new_hand) for a full-state move.
    Raises ProtocolError for anything else.
    """
    doc = _loads(text)
    if not isinstance(doc, dict):
        raise ProtocolError("stdout JSON must be an object")
    keys = set(doc)
    if keys == {"draw"}:
        if doc["draw"] is not True:
            raise ProtocolError("'draw' must be true")
        return STATUS_DRAW, None, None
    if keys == {"board", "hand"}:
        board, hand = _parse_board_hand(doc)
        return STATUS_OK, board, hand
    raise ProtocolError(
        'output must be {"draw": true} or {"board": [...], "hand": [...]}'
    )


def parse_reply(text: str) -> tuple[str, object]:
    """Parse one persistent-mode reply line.

    Returns (MSG_READY, None), (MSG_DRAW, None), or (MSG_MOVE, (board, hand)).
    Raises ProtocolError for anything else.
    """
    doc = _loads(text)
    if not isinstance(doc, dict):
        raise ProtocolError("reply must be a JSON object")
    mtype = doc.get("type")
    if mtype == MSG_READY and set(doc) == {"type"}:
        return MSG_READY, None
    if mtype == MSG_DRAW and set(doc) == {"type"}:
        return MSG_DRAW, None
    if mtype == MSG_MOVE and set(doc) == {"type", "board", "hand"}:
        return MSG_MOVE, _parse_board_hand(doc)
    raise ProtocolError(
        f'bad reply: expected type ready/draw/move, got {text[:200]!r}'
    )
