"""Student dev kit — test a player locally, without the server.

Commands (player_dir defaults to the current directory and must contain
run.sh, same as a submission):

  turn      read ONE turn doc (JSON on stdin), run run.sh once, print verdict
  selftest  generate N random valid game states, run the player on each one
  play      play G full games locally against a mix of bot difficulties

Run from the main repo as:  uv run python -m rummikub.devkit <command> ...
The student devkit repo exposes the same commands as the `rummikub-dev` script.

All commands use the standard limits (1s per turn, best effort: wall-clock kill
works everywhere; the core cap is enforced via cgroups on Linux only). If a
config.yaml exists it is used, otherwise the defaults apply.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import tempfile
import time

from .bots import make_bot, random_legal_bot
from .config import load_config
from .db import DB
from .engine import Game, GameConfig, IllegalMoveError
from .protocol import STATUS_DRAW, STATUS_ERROR, STATUS_INVALID, STATUS_OK, STATUS_TIMEOUT
from .runner import SubmissionRunner, turn_doc_for
from .sandbox import Limits
from .tournament import Tournament

BOT_DIFFICULTIES = ["random-legal", "greedy"]


def _resolve_seed(seed: int | None) -> int:
    """An explicit --seed is used as-is (reproducible); omitting it picks a
    time-based seed, which is printed so the run can be replayed."""
    if seed is not None:
        return seed
    return time.time_ns() % (2**31)


def _bots_spec(spec: str) -> list[str]:
    """argparse type for --bots: comma-separated difficulties, e.g.
    'greedy,random-legal,greedy' (cycled to fill the bot seats)."""
    parts = [p.strip() for p in spec.split(",") if p.strip()]
    if not parts:
        raise argparse.ArgumentTypeError("empty --bots list")
    bad = [p for p in parts if p not in BOT_DIFFICULTIES]
    if bad:
        raise argparse.ArgumentTypeError(
            f"unknown bot difficulty {bad}; choose from: {', '.join(BOT_DIFFICULTIES)}")
    return parts


def _rules_from_cfg(cfg: dict) -> dict:
    return {"initial_meld_minimum": int(cfg["tournament"].get("initial_meld_minimum", 30))}


def _entrypoint_from_cfg(cfg: dict) -> tuple:
    return tuple(cfg["submission"].get("entrypoint", ["bash", "run.sh"]))


def _default_player() -> str:
    """Bare commands (no player arg) should just work from the devkit folder:
    use myplayer/ if it is there, else the current directory."""
    return "myplayer" if os.path.exists(os.path.join("myplayer", "run.sh")) else "."


def _check_player_dir(cfg: dict, player: str) -> str | None:
    """Return an error message if the player dir has no entrypoint script."""
    script = _entrypoint_from_cfg(cfg)[-1]
    if not os.path.exists(os.path.join(player, script)):
        return (f"no {script!r} in {player!r} — pass your player directory, e.g. "
                f"'python3 devkit.py selftest myplayer'")
    return None


def generate_probe_games(n: int, seed: int, rules: dict, limits_dict: dict) -> list[Game]:
    """Generate n distinct, non-final game states where it is "you"'s turn.

    Each probe starts from a fresh seeded game and plays 0-24 turns with a
    random-legal bot on both sides (so some probes are pre-initial-meld, some
    post), then advances until it is "you"'s turn again.
    """
    probes: list[Game] = []
    i = 0
    while len(probes) < n:
        rng = random.Random(seed * 100003 + i)
        i += 1
        game = Game(["you", "bot"],
                    GameConfig(seed=rng.randrange(2**31),
                               initial_meld_min=rules["initial_meld_minimum"]))
        bot = random_legal_bot(rng)
        for _ in range(rng.randrange(0, 25)):
            if game.over:
                break
            _play_bot_turn(game, bot, rules, limits_dict)
        while not game.over and game.current_player != "you":
            _play_bot_turn(game, bot, rules, limits_dict)
        if game.over:
            continue
        probes.append(game)
    return probes


def _play_bot_turn(game: Game, bot, rules: dict, limits_dict: dict):
    p = game.current_player
    doc = turn_doc_for(game, "probe", p, rules, limits_dict)
    reply = bot(doc)
    if reply.get("draw"):
        game.draw(p)
    else:
        try:
            game.play(p, reply["board"], reply["hand"])
        except IllegalMoveError:
            game.draw(p)  # bots only propose legal moves; treat as draw defensively


def _game_from_doc(doc: dict, rules: dict) -> Game:
    """Reconstruct just enough Game state from a turn doc to validate a reply."""
    game = Game(["you", "bot"],
                GameConfig(seed=0, initial_meld_min=rules["initial_meld_minimum"]))
    game.board = [list(s) for s in doc.get("board") or []]
    game.hands = {"you": list(doc.get("hand") or []), "bot": []}
    if doc.get("you_melded"):
        game.melded.add("you")
    game.turn_no = int(doc.get("turn") or 0)
    return game


def _print_outcome(label: str, out) -> None:
    line = f"{label}: status={out.status} elapsed={out.elapsed_ms:.1f}ms"
    if out.reason:
        line += f" reason={out.reason!r}"
    print(line)
    if out.board is not None:
        print(f"  move: {json.dumps({'board': out.board, 'hand': out.hand}, sort_keys=True)}")


def cmd_turn(args) -> int:
    cfg = load_config(args.config)
    rules = _rules_from_cfg(cfg)
    limits = Limits.from_config(cfg)
    text = sys.stdin.read()
    if not text.strip():
        print("turn: empty stdin — feed a turn doc, e.g. "
              "'python3 devkit.py turn myplayer < demo-input.json'", file=sys.stderr)
        return 2
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        print(f"turn: stdin is not valid JSON ({exc}) — feed a turn doc, e.g. "
              "'python3 devkit.py turn myplayer < demo-input.json'", file=sys.stderr)
        return 2
    game = _game_from_doc(doc, rules)
    scratch_root = tempfile.mkdtemp(prefix="rummikub-devkit-")
    runner = SubmissionRunner("you", args.player, mode="per-turn", limits=limits,
                              rules=rules, scratch_root=scratch_root,
                              entrypoint=_entrypoint_from_cfg(cfg))
    runner.begin_game(game_id="turn", players=game.players_view(), seed=0)
    try:
        out = runner.take_turn(game, "turn")
    finally:
        runner.end_game(game_id="turn", winner=None, scores={})
    _print_outcome("turn", out)
    return 0 if out.status in (STATUS_OK, STATUS_DRAW) else 1


def cmd_selftest(args) -> int:
    cfg = load_config(args.config)
    rules = _rules_from_cfg(cfg)
    limits = Limits.from_config(cfg)
    seed = _resolve_seed(args.seed)
    games = generate_probe_games(args.cases, seed, rules, limits.as_dict())
    print(f"selftest: {len(games)} generated states, seed={seed} "
          f"(re-run with --seed {seed} to reproduce), "
          f"time limit {limits.time_limit_seconds}s/turn, player={args.player}")
    scratch_root = tempfile.mkdtemp(prefix="rummikub-devkit-")
    runner = SubmissionRunner("you", args.player, mode="per-turn", limits=limits,
                              rules=rules, scratch_root=scratch_root,
                              entrypoint=_entrypoint_from_cfg(cfg))
    # one shared scratch across all probes: a compiled player pays its build
    # once (warm-up), not once per probe
    runner.begin_game(game_id="selftest", players=["you", "bot"], seed=seed)
    counts = {STATUS_OK: 0, STATUS_DRAW: 0, STATUS_INVALID: 0,
              STATUS_TIMEOUT: 0, STATUS_ERROR: 0}
    try:
        for i, game in enumerate(games):
            out = runner.take_turn(game, "selftest")
            counts[out.status] = counts.get(out.status, 0) + 1
            _print_outcome(f"case {i + 1:>3}/{len(games)}", out)
    finally:
        runner.end_game(game_id="selftest", winner=None, scores={})
    print("summary: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
          + f"  (seed={seed}, replay with --seed {seed})")
    bad = counts[STATUS_INVALID] + counts[STATUS_TIMEOUT] + counts[STATUS_ERROR]
    if bad:
        print(f"FAIL: {bad} of {len(games)} cases invalid/timeout/error")
        return 1
    print(f"PASS: all {len(games)} cases ok or draw")
    return 0


def cmd_play(args) -> int:
    cfg = load_config(args.config)
    rules = _rules_from_cfg(cfg)
    tmp = tempfile.mkdtemp(prefix="rummikub-play-")
    cfg["paths"]["database"] = os.path.join(tmp, "play.db")
    cfg["paths"]["scratch_dir"] = os.path.join(tmp, "scratch")
    cfg["runner"]["max_concurrent_games"] = 1
    db = DB(cfg["paths"]["database"])
    tournament = Tournament(cfg, db)
    table_size = int(cfg["tournament"].get("table_size", 4))
    seed = _resolve_seed(args.seed)
    rng = random.Random(seed)
    bot_desc = f"bots={args.bots}" if args.bots else "random mix of difficulties"
    print(f"play: {args.games} local game(s) vs {table_size - 1} bots "
          f"({bot_desc}), seed={seed} (re-run with --seed {seed} to reproduce), "
          f"player={args.player}, "
          f"time limit {tournament.limits.time_limit_seconds}s/turn")
    results = []
    for i in range(args.games):
        if args.bots is None:
            diffs = [rng.choice(BOT_DIFFICULTIES) for _ in range(table_size - 1)]
        else:
            diffs = [args.bots[j % len(args.bots)] for j in range(table_size - 1)]
        table = ["you"] + [f"bot-{j}" for j in range(table_size - 1)]
        sources = {"you": ("submission", args.player)}
        for j, d in enumerate(diffs):
            sources[f"bot-{j}"] = ("bot", make_bot(d, rng.randrange(2**31)))
        res = tournament.play_game(f"local-{i + 1}", table, sources,
                                   round_no=0, table_no=0,
                                   seed=rng.randrange(2**31),
                                   verbose=args.verbose, practice=True)
        results.append(res)
        print(f"game {i + 1:>3}/{args.games}: winner={res.winner} "
              f"turns={res.turns_played} reason={res.end_reason} bots={diffs}")
    wins = sum(1 for r in results if r.winner == "you")
    avg_turns = sum(r.turns_played for r in results) / max(1, len(results))
    print(f"summary: you won {wins}/{len(results)} "
          f"({wins / max(1, len(results)):.0%}), avg turns {avg_turns:.0f}  "
          f"(seed={seed}, replay with --seed {seed})")
    return 0


EXAMPLES = """examples:
  python3 devkit.py turn myplayer < turn.json
  python3 devkit.py selftest myplayer -n 20
  python3 devkit.py selftest myplayer --seed 1737052800   # replay a seed
  python3 devkit.py play myplayer -g 10 -v
  python3 devkit.py play myplayer -g 5 --bots greedy,random-legal,greedy
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="rummikub-dev",
        description="Develop and test your Rummikub player locally (no server needed).",
        epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml",
                    help="config file to use; a missing file means the standard defaults "
                         "(default: config.yaml)")
    sub = ap.add_subparsers(dest="command", required=True, metavar="command")

    def add_player(p):
        p.add_argument("player", nargs="?", default=None,
                       help="player directory containing run.sh "
                            "(default: myplayer/ if present, else current directory)")

    p_turn = sub.add_parser(
        "turn", help="run ONE turn doc from stdin and print the verdict",
        epilog="example: python3 devkit.py turn myplayer < turn.json",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    add_player(p_turn)
    p_turn.set_defaults(fn=cmd_turn)

    p_self = sub.add_parser(
        "selftest", help="run the player on N random valid game states",
        epilog="example: python3 devkit.py selftest myplayer -n 20 --seed 42",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    add_player(p_self)
    p_self.add_argument("-n", "--cases", type=int, default=20,
                        help="number of generated states to play (default: 20)")
    p_self.add_argument("--seed", type=int, default=None,
                        help="seed for reproducibility; if omitted a random seed is "
                             "chosen and printed so you can replay it")
    p_self.set_defaults(fn=cmd_selftest)

    p_play = sub.add_parser(
        "play", help="play full games locally against bots",
        epilog="example: python3 devkit.py play myplayer -g 10 --bots greedy -v",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    add_player(p_play)
    p_play.add_argument("-g", "--games", type=int, default=1,
                        help="number of games to play; no cap (default: 1)")
    p_play.add_argument("--seed", type=int, default=None,
                        help="seed for reproducibility; if omitted a random seed is "
                             "chosen and printed so you can replay it")
    p_play.add_argument("--bots", type=_bots_spec, default=None, metavar="LIST",
                        help="comma-separated bot difficulties for the bot seats, cycled "
                             "to fill the table, e.g. --bots greedy,random-legal "
                             f"(choices: {', '.join(BOT_DIFFICULTIES)}; "
                             "default: a random mix each game)")
    p_play.add_argument("-v", "--verbose", action="store_true",
                        help="print every turn of every game, not just the summary")
    p_play.set_defaults(fn=cmd_play)

    args = ap.parse_args(argv)
    if args.player is None:
        args.player = _default_player()
    cfg = load_config(args.config)
    err = _check_player_dir(cfg, args.player)
    if err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
