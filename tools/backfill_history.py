#!/usr/bin/env python3
"""One-time backfill of git history for old submissions.

Submissions stored before the git-history feature was deployed (or while git
was unavailable) have git_commit = NULL, so the history/diff UI shows nothing
for them. Their extracted code still lives under submissions/<student_id>/<id>/,
so this tool walks the submissions table in id order, commits each staged dir
to the student's bare repo (repos/<name>.git) preserving the original upload
timestamp, and records the sha in submissions.git_commit.

Idempotent: rows that already have a git_commit are skipped. Run from the repo
root on the server:

    uv run python tools/backfill_history.py            # apply
    uv run python tools/backfill_history.py --dry-run  # preview only
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# always import rummikub from THIS repo, not a possibly-stale installed copy
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rummikub import gitstore
from rummikub.config import load_config
from rummikub.db import DB


def run_backfill(cfg: dict, dry_run: bool = False) -> dict:
    db = DB(cfg["paths"]["database"])
    subs_root = Path(cfg["paths"]["submissions_dir"])
    rows = db.conn.execute(
        "SELECT id, student_id, filename, created_at, source, git_commit"
        " FROM submissions ORDER BY id"
    ).fetchall()
    stats = {"committed": 0, "already_had_history": 0, "missing_dir": 0, "failed": 0}
    for r in rows:
        if r["git_commit"]:
            stats["already_had_history"] += 1
            continue
        name = db.student_name(r["student_id"])
        src = subs_root / str(r["student_id"]) / str(r["id"])
        if not src.is_dir():
            stats["missing_dir"] += 1
            print(f"submission #{r['id']} ({name}, {r['filename']}): "
                  f"no staged dir at {src} — skipping")
            continue
        sha = gitstore.commit_tree(
            cfg, name, str(src),
            f"submission ({r['source']}, {r['filename']})",
            when=r["created_at"])
        if not sha:
            stats["failed"] += 1
            print(f"submission #{r['id']} ({name}, {r['filename']}): git commit FAILED")
            continue
        if not dry_run:
            db.set_git_commit(r["id"], sha)
        stats["committed"] += 1
        print(f"submission #{r['id']} ({name}, {r['filename']}) -> {sha[:12]}"
              + (" (dry-run)" if dry_run else ""))
    db.close()
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--dry-run", action="store_true",
                    help="commit to the repos but do not update the DB")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    stats = run_backfill(cfg, dry_run=args.dry_run)
    suffix = " (dry-run, DB unchanged)" if args.dry_run else ""
    print(f"backfill: {stats['committed']} committed, "
          f"{stats['already_had_history']} already had history, "
          f"{stats['missing_dir']} missing staged dirs, {stats['failed']} failed{suffix}")
    return 1 if stats["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
