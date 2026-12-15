"""Tournament orchestration: round-robin scheduling, game loop, scoring, persistence."""
from __future__ import annotations

import json
import math
import random
import secrets
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import combinations

from .bots import make_bot
from .db import DB
from .engine import Game, GameConfig, IllegalMoveError, score_game
from .protocol import STATUS_DRAW, STATUS_OK
from .runner import make_runner
from .sandbox import Limits


def schedule_round_robin(players: list[str], table_size: int = 4,
                         rounds="auto", games_per_round: int = 1,
                         rng: random.Random | None = None) -> list[list[list[str]]]:
    """Round-robin schedule. Returns a list of rounds; each round is a list of
    tables (lists of player ids). Tables are always FULL (table_size seats)
    whenever there are enough players — bots are only used for practice games
    or when a single student is left alone:

    - roster divides evenly (n % table_size == 0): circle method, each round
      is n/table_size full tables, rotating until every pair has shared a table
      (rounds="auto") or for the explicit number of rounds. A bye dummy is added
      when the cycle length would be even, so "opposite" pairs can meet.
    - roster doesn't divide evenly (n % table_size != 0): each round is every
      combination of table_size players — e.g. 5 students at table size 4
      gives ABCD, ABCE, ABDE, ACDE, BCDE — so everyone sits out the same
      number of games and every table is full. rounds="auto" stops after one
      such pass (it already covers every pair).

    games_per_round repeats the WHOLE round that many times (interleaved:
    ABDE, CBAD, DBAE, DABC, ABDE, ... — not ABDE, ABDE, CBAD, CBAD, ...) so
    everyone's game count stays balanced as the round progresses.
    If rng is given, the table order (and the starting rotation) is shuffled
    with it, so the first game is not always the first-listed players; the same
    seed always yields the same order.
    """
    n = len(players)
    if n < 2:
        return []
    table_size = min(table_size, n)
    max_rounds = n if rounds == "auto" else int(rounds)

    if n % table_size != 0:
        # uneven roster: all full-table combinations per round, shuffled per round
        combos = [list(c) for c in combinations(players, table_size)]
        schedule: list[list[list[str]]] = []
        r = 0
        while r < max_rounds:
            tables = [list(c) for c in combos]
            if rng is not None:
                rng.shuffle(tables)
            schedule.append([t for _ in range(games_per_round) for t in tables])
            r += 1
            if rounds == "auto":
                break  # one pass of all combinations covers every pair already
        return schedule

    all_pairs = {frozenset(p) for p in combinations(players, 2)}
    rotation = list(players)
    if rng is not None:
        rng.shuffle(rotation)
    if (n - 1) % 2 == 0:
        rotation.append(None)  # bye dummy
    m = len(rotation)
    covered: set = set()
    schedule = []
    r = 0
    while r < max_rounds:
        chunks = [rotation[i:i + table_size] for i in range(0, m, table_size)]
        tables = [[p for p in chunk if p is not None] for chunk in chunks]
        tables = [t for t in tables if t]
        if rng is not None:
            rng.shuffle(tables)
        schedule.append([t for _ in range(games_per_round) for t in tables])
        for t in tables:
            covered |= {frozenset(p) for p in combinations(t, 2)}
        if rounds == "auto" and covered >= all_pairs:
            break
        rotation = [rotation[0], rotation[-1]] + rotation[1:-1]
        r += 1
    return schedule


@dataclass
class GameResult:
    game_id: str
    players: list[str]
    winner: str | None
    end_reason: str | None
    scores: dict
    turns_played: int


class Tournament:
    def __init__(self, cfg: dict, db: DB):
        self.cfg = cfg
        self.db = db
        self.limits = Limits.from_config(cfg)
        tcfg = cfg["tournament"]
        self.rules = {"initial_meld_minimum": int(tcfg.get("initial_meld_minimum", 30))}
        self.limits_dict = self.limits.as_dict()
        self.mode = cfg["runner"].get("mode", "per-turn")
        self.warmup_time_limit_seconds = float(cfg["runner"].get("warmup_time_limit_seconds", 60.0))
        self.entrypoint = tuple(cfg["submission"].get("entrypoint", ["bash", "run.sh"]))
        self.scratch_root = cfg["paths"].get("scratch_dir", "data/scratch")
        self.penalty = int(tcfg.get("invalid_move_penalty_tiles", 1))
        self.max_turns = int(tcfg.get("max_turns", 2000))
        self.shuffle_seating = bool(tcfg.get("shuffle_seating", True))
        self.bot_difficulty = tcfg.get("bot_difficulty", "random-legal")
        self.fill_with_bot = tcfg.get("fill_empty_seats_with", "bot") == "bot"
        self.max_workers = int(cfg["runner"].get("max_concurrent_games", 1))

    def _with_bots(self, table: list[str], sources: dict, rng: random.Random):
        """Pad a table to >= 2 seats with baseline bots; returns (table, sources)."""
        table = list(table)
        sources = dict(sources)
        if self.fill_with_bot:
            i = 0
            while len(table) < 2:
                name = f"bot-{i}"
                table.append(name)
                sources[name] = ("bot", make_bot(self.bot_difficulty, rng.randrange(2**31)))
                i += 1
        return table, sources

    def play_game(self, game_id: str, player_ids: list[str], sources: dict, *,
                  round_no: int, table_no: int, seed: int, verbose: bool = False,
                  practice: bool = False, tournament_id: int | None = None) -> GameResult:
        if practice:
            round_no = 0  # practice games live outside the round numbering
        order = list(player_ids)
        if self.shuffle_seating:
            # Shuffle seating order per game (seeded): the player list order is
            # both the seating and the turn order, and Game always starts at
            # index 0 — so this randomizes the starting player too. Who meets
            # whom (the round-robin schedule) is unaffected.
            random.Random(seed).shuffle(order)
        game = Game(order, GameConfig(seed=seed, initial_meld_min=self.rules["initial_meld_minimum"]))
        runners = {
            p: make_runner(p, sources[p], mode=self.mode, limits=self.limits,
                           rules=self.rules, limits_dict=self.limits_dict,
                           scratch_root=self.scratch_root, entrypoint=self.entrypoint,
                           warmup_time_limit_seconds=self.warmup_time_limit_seconds)
            for p in game.players
        }
        for p, r in runners.items():
            r.begin_game(game_id=game_id, players=game.players_view(), seed=seed)
        self.db.create_game(game_id, round_no, table_no, list(game.players), json.dumps(self.cfg),
                            is_practice=practice, tournament_id=tournament_id)
        # In persistent mode, optionally freeze every player except the one
        # whose turn it is, so no one can compute during opponents' turns.
        suspend = self.mode == "persistent" and bool(
            self.cfg["runner"].get("suspend_between_turns", True)
        )
        if suspend:
            for r in runners.values():
                r.suspend()
        while not game.over and game.turn_no < self.max_turns:
            p = game.current_player
            if suspend:
                runners[p].resume()
            out = runners[p].take_turn(game, game_id)
            if suspend:
                runners[p].suspend()
            if out.status == STATUS_OK:
                try:
                    game.play(p, out.board, out.hand)
                except IllegalMoveError as exc:  # belt-and-braces; classify already checked
                    out.status = "invalid"
                    out.reason = str(exc)
                    game.forfeit(p, self.penalty)
            elif out.status == STATUS_DRAW:
                game.draw(p)
            else:
                game.forfeit(p, self.penalty)
            self.db.insert_turn(game_id, game.turn_no, p, out.status, out.reason,
                                json.dumps(out.input_doc), out.raw_stdout, out.elapsed_ms)
            if verbose:
                print(f"  turn {game.turn_no:>4} {p:<12} {out.status:<8} "
                      f"{out.elapsed_ms:7.1f} ms  {out.reason}")
        if not game.over:
            game.end_by_lowest_hand()
        scores = score_game(game)
        self.db.finish_game(game_id, game.winner, game.end_reason)
        self.db.add_scores(game_id, round_no, scores)
        if suspend:
            for r in runners.values():
                r.resume()
        for p, r in runners.items():
            r.end_game(game_id=game_id, winner=game.winner, scores=scores)
        if verbose:
            print(f"  game over: winner={game.winner} ({game.end_reason}); scores={scores}")
        return GameResult(game_id, list(game.players), game.winner, game.end_reason, scores, game.turn_no)

    def run_practice_game(self, player_name: str, submission_dir: str,
                          verbose: bool = False) -> GameResult:
        """One game: the student's submission + bots filling the table. Recorded
        with is_practice=1 (round 0), so it shows in the games list/replay but
        never counts on the leaderboard."""
        tcfg = self.cfg["tournament"]
        table_size = int(tcfg.get("table_size", 4))
        rng = random.Random(self.cfg.get("seed"))
        table = [player_name]
        sources = {player_name: ("submission", submission_dir)}
        i = 0
        while len(table) < table_size:
            name = f"bot-{i}"
            table.append(name)
            sources[name] = ("bot", make_bot(self.bot_difficulty, rng.randrange(2**31)))
            i += 1
        game_id = f"practice-{player_name}-{secrets.token_hex(3)}"
        return self.play_game(game_id, table, sources, round_no=0, table_no=0,
                              seed=rng.randrange(2**31), verbose=verbose, practice=True)

    def _run_jobs(self, jobs, round_no: int, verbose: bool,
                  tournament_id: int | None = None) -> list[GameResult]:
        def run(j):
            gid, tbl, src, ti, sd = j
            return self.play_game(gid, tbl, src, round_no=round_no, table_no=ti, seed=sd,
                                  verbose=verbose, tournament_id=tournament_id)
        if self.max_workers > 1:
            with ThreadPoolExecutor(max_workers=self.max_workers) as ex:
                return list(ex.map(run, jobs))
        return [run(j) for j in jobs]

    def _build_jobs(self, schedule, sources, rng, id_prefix: str):
        jobs = []
        gi = 0
        for tables in schedule:
            for ti, table in enumerate(tables):
                gi += 1
                table, table_sources = self._with_bots(table, sources, rng)
                jobs.append((f"{id_prefix}{gi}", table, table_sources, ti, rng.randrange(2**31)))
        return jobs

    def run_round(self, round_no: int, student_sources: dict[str, str], verbose: bool = False) -> list[GameResult]:
        """student_sources: player name -> submission directory."""
        tcfg = self.cfg["tournament"]
        players = sorted(student_sources)
        if not players:
            raise ValueError("no players")
        table_size = int(tcfg.get("table_size", 4))
        rounds = tcfg.get("rounds", 1)
        gpr = int(tcfg.get("games_per_round", 1))
        rng = random.Random(self.cfg.get("seed"))
        if len(players) == 1:
            schedule = [[list(players)]]  # lone student: one table, a bot fills the empty seat
        else:
            schedule = schedule_round_robin(players, table_size, rounds, gpr, rng=rng)
        sources = {p: ("submission", path) for p, path in student_sources.items()}
        jobs = self._build_jobs(schedule, sources, rng, f"r{round_no}-g")
        return self._run_jobs(jobs, round_no, verbose)

    def run_tournament(self, tournament_id: int, student_sources: dict[str, str], *,
                       games_per_round: int | None = None, table_size: int | None = None,
                       seed: int | None = None, verbose: bool = False) -> list[GameResult]:
        """One-off full round-robin event (rounds="auto": everyone plays everyone).

        Games are tagged with tournament_id and use the t<id>-g<n> id
        namespace; they are NOT practice games, so they count toward the main
        standings. Unset games_per_round/table_size/seed fall back to
        tournament.one_off in the config, then to the regular tournament
        settings; a null seed becomes a fresh random seed, recorded on the event.
        """
        tcfg = self.cfg["tournament"]
        oo = tcfg.get("one_off") or {}
        gpr = int(games_per_round if games_per_round is not None
                  else oo.get("games_per_round", tcfg.get("games_per_round", 1)))
        ts = int(table_size if table_size is not None
                 else oo.get("table_size", tcfg.get("table_size", 4)))
        if seed is None:
            seed = oo.get("seed")
        if seed is None:
            seed = random.SystemRandom().randrange(2**31)
        players = sorted(student_sources)
        if not players:
            raise ValueError("no players")
        rng = random.Random(seed)
        if len(players) == 1:
            schedule = [[list(players)]]
        else:
            schedule = schedule_round_robin(players, ts, "auto", gpr, rng=rng)
        sources = {p: ("submission", path) for p, path in student_sources.items()}
        jobs = self._build_jobs(schedule, sources, rng, f"t{tournament_id}-g")
        round_no = self.db.next_round_no()
        self.db.set_tournament(tournament_id, games_total=len(jobs), seed=seed,
                              players=",".join(sorted(student_sources)))
        return self._run_jobs(jobs, round_no, verbose, tournament_id=tournament_id)
