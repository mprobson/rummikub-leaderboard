"""Pure Rummikub game logic: set validation, move legality, game flow, scoring.

No I/O here — the runner and web layers handle processes and storage.

Move contract (full-board): a player submits a complete new board plus their
remaining hand. The move is legal iff the new board is entirely valid, tiles
are conserved between (old board + old hand) and (new board + new hand), and
— if the player has not melded yet — the tiles played from the hand total at
least `initial_meld_min` points. Submitting the unchanged state is a pass.
"""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field

from .tiles import (
    JOKER,
    is_valid_tile,
    new_deck,
    normalize_tile,
    parse_tile,
    shuffle_deck,
    sort_key,
    tile_value,
)

INITIAL_HAND_SIZE = 14
DEFAULT_INITIAL_MELD_MIN = 30


class IllegalMoveError(ValueError):
    """Raised when a player's submitted move is not legal."""


def _norm_set(tiles) -> list[str]:
    return [normalize_tile(t) for t in tiles]


def is_valid_set(tiles) -> bool:
    """True if `tiles` form one legal set: a run (same color, 3-13 consecutive
    numbers, jokers wild) or a group (same number, 3-4 distinct colors)."""
    if not isinstance(tiles, list) or not (3 <= len(tiles) <= 13):
        return False
    if not all(isinstance(t, str) and is_valid_tile(t) for t in tiles):
        return False
    tiles = _norm_set(tiles)
    jokers = sum(1 for t in tiles if t == JOKER)
    known = [t for t in tiles if t != JOKER]
    return _is_run(known, jokers) or _is_group(known, jokers)


def _is_run(known: list[str], jokers: int) -> bool:
    if len({parse_tile(t)[1] for t in known}) > 1:
        return False  # mixed colors
    numbers = sorted(parse_tile(t)[0] for t in known)
    if len(set(numbers)) != len(numbers):
        return False  # duplicate number
    if len(numbers) + jokers > 13:
        return False  # runs are at most 1..13
    span = (numbers[-1] - numbers[0] + 1) if numbers else 1
    return (span - len(numbers)) <= jokers  # jokers must fill every gap


def _is_group(known: list[str], jokers: int) -> bool:
    if not known:
        return False  # an all-joker set is impossible with only 2 jokers
    if not (3 <= len(known) + jokers <= 4):
        return False
    if len({parse_tile(t)[0] for t in known}) > 1:
        return False  # mixed numbers
    colors = [parse_tile(t)[1] for t in known]
    return len(set(colors)) == len(colors)  # distinct colors


def is_valid_board(board) -> bool:
    """True if every entry of `board` is a valid set."""
    return isinstance(board, list) and all(is_valid_set(s) for s in board)


def played_tiles(old_hand, new_hand) -> list[str]:
    """Multiset difference: the tiles that left the hand in this move."""
    diff = Counter(_norm_set(old_hand)) - Counter(_norm_set(new_hand))
    return sorted(diff.elements(), key=sort_key)


def check_move(
    old_board,
    old_hand,
    new_board,
    new_hand,
    *,
    has_melded: bool,
    initial_meld_min: int = DEFAULT_INITIAL_MELD_MIN,
) -> tuple[bool, str, list[str]]:
    """Validate a full-board move. Returns (ok, reason, played_tiles)."""
    if not isinstance(new_board, list) or not all(
        isinstance(s, list) for s in new_board
    ):
        return False, "'board' must be a list of tile-lists", []
    if not isinstance(new_hand, list):
        return False, "'hand' must be a list of tiles", []
    new_board = [_norm_set(s) for s in new_board]
    new_hand = _norm_set(new_hand)
    flat = [t for s in new_board for t in s] + new_hand
    if not all(is_valid_tile(t) for t in flat):
        return False, "board/hand contain invalid tile codes", []
    if not is_valid_board(new_board):
        return False, "new board contains an invalid set", []
    old_all = Counter(t for s in old_board for t in _norm_set(s)) + Counter(
        _norm_set(old_hand)
    )
    new_all = Counter(t for s in new_board for t in s) + Counter(new_hand)
    if old_all != new_all:
        return False, "tiles are not conserved between old and new state", []
    played = played_tiles(old_hand, new_hand)
    if not played:
        return True, "pass (no hand tiles played)", []
    if not has_melded:
        points = sum(tile_value(t) for t in played)
        if points < initial_meld_min:
            return False, (
                f"initial meld must total at least {initial_meld_min} points "
                f"from the hand (got {points})"
            ), played
    return True, "ok", played


@dataclass
class GameConfig:
    initial_meld_min: int = DEFAULT_INITIAL_MELD_MIN
    initial_hand_size: int = INITIAL_HAND_SIZE
    seed: int | None = None


@dataclass
class Game:
    """One Rummikub game between 2-4 players."""

    players: list[str]
    config: GameConfig = field(default_factory=GameConfig)
    board: list[list[str]] = field(default_factory=list)
    hands: dict[str, list[str]] = field(default_factory=dict)
    stock: list[str] = field(default_factory=list)
    melded: set[str] = field(default_factory=set)
    turn_no: int = 0
    current_index: int = 0
    over: bool = False
    winner: str | None = None
    end_reason: str | None = None

    def __post_init__(self):
        if not (2 <= len(self.players) <= 4):
            raise ValueError("Rummikub needs 2-4 players")
        if len(set(self.players)) != len(self.players):
            raise ValueError("player ids must be unique")
        rng = random.Random(self.config.seed)
        deck = shuffle_deck(new_deck(), rng)
        size = self.config.initial_hand_size
        for p in self.players:
            self.hands[p] = sorted(deck[:size], key=sort_key)
            deck = deck[size:]
        self.stock = deck

    @property
    def current_player(self) -> str:
        return self.players[self.current_index]

    def players_view(self) -> list[dict]:
        return [{"id": p, "tiles_left": len(self.hands[p])} for p in self.players]

    def play(self, player_id: str, new_board, new_hand) -> dict:
        """Apply a validated full-board move; raises IllegalMoveError if illegal."""
        self._check_turn(player_id)
        ok, reason, played = check_move(
            self.board,
            self.hands[player_id],
            new_board,
            new_hand,
            has_melded=player_id in self.melded,
            initial_meld_min=self.config.initial_meld_min,
        )
        if not ok:
            raise IllegalMoveError(reason)
        self.board = [list(s) for s in new_board]
        self.hands[player_id] = sorted(_norm_set(new_hand), key=sort_key)
        if played:
            self.melded.add(player_id)
        if not self.hands[player_id]:
            self._finish(winner=player_id, reason="emptied hand")
        else:
            self._advance()
        return {"played": played, "reason": reason}

    def draw(self, player_id: str) -> str | None:
        """Player takes one tile from the stock and the turn passes. If the
        stock is empty the game ends: lowest hand total wins."""
        self._check_turn(player_id)
        if not self.stock:
            lowest = min(self.players, key=lambda p: hand_total(self.hands[p]))
            self._finish(winner=lowest, reason="stock exhausted; lowest hand total wins")
            return None
        tile = self.stock.pop()
        self.hands[player_id].append(tile)
        self.hands[player_id].sort(key=sort_key)
        self._advance()
        return tile

    def forfeit(self, player_id: str, penalty_tiles: int = 0):
        """Turn forfeited (timeout / error / illegal move): draw up to
        `penalty_tiles` tiles from the stock and pass the turn. With the
        default penalty of 1 this is exactly a normal draw; 0 is a pure pass.
        If the stock is empty when a tile is needed, the game ends with the
        lowest hand total winning (same rule as a draw)."""
        self._check_turn(player_id)
        for _ in range(penalty_tiles):
            if not self.stock:
                self.end_by_lowest_hand("stock exhausted; lowest hand total wins")
                return
            self.hands[player_id].append(self.stock.pop())
        self.hands[player_id].sort(key=sort_key)
        self._advance()

    def end_by_lowest_hand(self, reason: str = "turn limit reached; lowest hand total wins"):
        lowest = min(self.players, key=lambda p: hand_total(self.hands[p]))
        self._finish(winner=lowest, reason=reason)

    def _check_turn(self, player_id: str):
        if self.over:
            raise IllegalMoveError("game is already over")
        if player_id != self.current_player:
            raise IllegalMoveError(
                f"not {player_id}'s turn (it is {self.current_player}'s)"
            )

    def _advance(self):
        self.turn_no += 1
        self.current_index = (self.current_index + 1) % len(self.players)

    def _finish(self, winner: str, reason: str):
        self.over = True
        self.winner = winner
        self.end_reason = reason


def hand_total(hand) -> int:
    return sum(tile_value(t) for t in _norm_set(hand))


def score_game(game: Game) -> dict[str, int]:
    """winner_takes_pot: the winner gains the sum of all opponents' remaining
    tile values; every other player loses their own remaining value."""
    if not game.over:
        raise ValueError("cannot score a game that is not over")
    scores = {p: -hand_total(game.hands[p]) for p in game.players}
    pot = sum(hand_total(game.hands[p]) for p in game.players if p != game.winner)
    scores[game.winner] += pot
    return scores
