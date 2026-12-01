"""Instructor CLI: manage students and submissions, run rounds, inspect results.

    python -m rummikub.cli add-student alice
    python -m rummikub.cli submit alice <token> path/to/submission.zip|player.py
    python -m rummikub.cli run-round [--round N] [-v]
    python -m rummikub.cli standings
    python -m rummikub.cli games [alice]
    python -m rummikub.cli show-game r1-g1
    python -m rummikub.cli demo            # bot vs the example starter, in the configured runner mode
"""
from __future__ import annotations

import argparse
import io
import json
import secrets
import sys
import zipfile
from pathlib import Path

from .bots import greedy_bot
from .config import load_config
from .db import DB
from .tournament import Tournament

REPO_ROOT = Path(__file__).resolve().parent.parent


def _db(cfg) -> DB:
    return DB(cfg["paths"]["database"])


def cmd_add_student(args):
    cfg = load_config(args.config)
    db = _db(cfg)
    token = secrets.token_urlsafe(24)
    sid = db.add_student(args.name, token, email=args.email)
    print(f"added student #{sid} {args.name!r}")
    print(f"token (shown once): {token}")


def cmd_list_students(args):
    cfg = load_config(args.config)
    db = _db(cfg)
    rows = db.list_students()
    if not rows:
        print("no students yet")
    for r in rows:
        print(f"#{r['id']:<3} {r['name']:<20} active submission: {r['active_submission'] or '-'}")


def cmd_submit(args):
    cfg = load_config(args.config)
    db = _db(cfg)
    student = db.authenticate(args.name, args.token)
    if not student:
        sys.exit("auth failed: unknown name or bad token")
    path = Path(args.file)
    if not path.exists():
        sys.exit(f"no such file: {path}")
    data = path.read_bytes()
    sub_id = db.add_submission(student["id"], path.name, data)
    dest = Path(cfg["paths"]["submissions_dir"]) / str(student["id"]) / str(sub_id)
    dest.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".py":
        (dest / "player.py").write_bytes(data)
        (dest / "run.sh").write_text(
            '#!/usr/bin/env bash\nexec python3 "$(cd "$(dirname "$0")" && pwd)/player.py"\n'
        )
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(dest)
        if not (dest / "run.sh").exists():
            sys.exit("error: zip must contain run.sh at its root")
    print(f"submission #{sub_id} ({path.name}) stored and active for {args.name}")


def cmd_run_round(args):
    cfg = load_config(args.config)
    db = _db(cfg)
    rows = db.students_with_active_submissions()
    if not rows:
        sys.exit("no active submissions — add students and submit code first (or try `demo`)")
    subs_dir = Path(cfg["paths"]["submissions_dir"])
    sources = {r["name"]: str(subs_dir / str(r["student_id"]) / str(r["submission_id"])) for r in rows}
    print(f"players: {', '.join(sorted(sources))}  (runner mode: {cfg['runner']['mode']})")
    t = Tournament(cfg, db)
    results = t.run_round(args.round, sources, verbose=args.verbose)
    print(f"\nround {args.round} complete: {len(results)} game(s)")
    for res in results:
        print(f"  {res.game_id}: players={res.players} winner={res.winner} scores={res.scores}")


def cmd_standings(args):
    cfg = load_config(args.config)
    db = _db(cfg)
    rows = db.standings()
    if not rows:
        print("no scores yet — run a round first")
        return
    print(f"{'player':<20} {'total':>8} {'games':>6}")
    for r in rows:
        print(f"{r['student_id']:<20} {r['total']:>8} {r['games']:>6}")


def cmd_games(args):
    cfg = load_config(args.config)
    db = _db(cfg)
    for g in db.games(args.student):
        print(f"{g['id']:<10} round {g['round']} table {g['table_no']} players={g['players']} "
              f"winner={g['winner']} ({g['end_reason']})")


def cmd_show_game(args):
    cfg = load_config(args.config)
    db = _db(cfg)
    g = db.get_game(args.game_id)
    if not g:
        sys.exit(f"no such game: {args.game_id}")
    print(f"game {g['id']}  round {g['round']}  players={g['players']}")
    print(f"winner={g['winner']}  end={g['end_reason']}")
    for s in db.scores_for_game(args.game_id):
        print(f"  score {s['student_id']}: {s['points']}")
    for t in db.turns(args.game_id):
        out = (t["output_json"] or "")[:80]
        print(f"  turn {t['turn_no']:>4} {t['player_id']:<12} {t['status']:<8} "
              f"{(t['elapsed_ms'] or 0):7.1f} ms  {t['reason'] or ''}  {out}")


def cmd_demo(args):
    """One game: the example starter submission vs the greedy bot, in the
    configured runner mode — a quick way to try both modes."""
    cfg = load_config(args.config)
    db = _db(cfg)
    example = REPO_ROOT / "examples" / ("persistent-python" if cfg["runner"]["mode"] == "persistent" else "python")
    t = Tournament(cfg, db)
    sources = {"example": ("submission", str(example)), "greedy-bot": ("bot", greedy_bot())}
    import uuid
    game_id = f"demo-{cfg['runner']['mode']}-{uuid.uuid4().hex[:6]}"
    print(f"demo game {game_id}: example starter ({example.name}) vs greedy bot; runner mode = {cfg['runner']['mode']}")
    res = t.play_game(game_id, ["example", "greedy-bot"], sources,
                      round_no=0, table_no=0, seed=args.seed, verbose=True)
    print(f"\nwinner={res.winner} scores={res.scores} turns={res.turns_played}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="rummikub", description="Rummikub tournament CLI")
    ap.add_argument("--config", default="config.yaml", help="path to config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add-student", help="add a student; prints a login token once")
    p.add_argument("name")
    p.add_argument("--email")
    p.set_defaults(fn=cmd_add_student)

    p = sub.add_parser("list-students")
    p.set_defaults(fn=cmd_list_students)

    p = sub.add_parser("submit", help="store a submission (.zip with run.sh, or a single .py)")
    p.add_argument("name")
    p.add_argument("token")
    p.add_argument("file")
    p.set_defaults(fn=cmd_submit)

    p = sub.add_parser("run-round", help="run a tournament round with all active submissions")
    p.add_argument("--round", type=int, default=1)
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(fn=cmd_run_round)

    p = sub.add_parser("standings", help="print the leaderboard")
    p.set_defaults(fn=cmd_standings)

    p = sub.add_parser("games", help="list games (optionally filtered by student)")
    p.add_argument("student", nargs="?")
    p.set_defaults(fn=cmd_games)

    p = sub.add_parser("show-game", help="show a game's turns")
    p.add_argument("game_id")
    p.set_defaults(fn=cmd_show_game)

    p = sub.add_parser("demo", help="example submission vs greedy bot, in the configured runner mode")
    p.add_argument("--seed", type=int, default=42)
    p.set_defaults(fn=cmd_demo)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
