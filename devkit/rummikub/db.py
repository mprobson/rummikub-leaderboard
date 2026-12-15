"""SQLite storage: students, submissions, games, turns, scores."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS students(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  email TEXT,
  token_hash TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS submissions(
  id INTEGER PRIMARY KEY,
  student_id INTEGER NOT NULL REFERENCES students(id),
  filename TEXT NOT NULL,
  code BLOB,
  created_at REAL NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1,
  git_commit TEXT,
  source TEXT NOT NULL DEFAULT 'web',
  note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS games(
  id TEXT PRIMARY KEY,
  round INTEGER NOT NULL,
  table_no INTEGER NOT NULL,
  players TEXT NOT NULL,
  started_at REAL NOT NULL,
  finished_at REAL,
  winner TEXT,
  end_reason TEXT,
  config_snapshot TEXT,
  is_practice INTEGER NOT NULL DEFAULT 0,
  tournament_id INTEGER REFERENCES tournaments(id)
);
CREATE TABLE IF NOT EXISTS tournaments(
  id INTEGER PRIMARY KEY,
  label TEXT NOT NULL,
  created_at REAL NOT NULL,
  games_per_round INTEGER NOT NULL,
  table_size INTEGER NOT NULL,
  seed INTEGER,
  status TEXT NOT NULL DEFAULT 'running',
  games_total INTEGER,
  error TEXT,
  finished_at REAL,
  players TEXT
);
CREATE TABLE IF NOT EXISTS turns(
  id INTEGER PRIMARY KEY,
  game_id TEXT NOT NULL REFERENCES games(id),
  turn_no INTEGER NOT NULL,
  player_id TEXT NOT NULL,
  status TEXT NOT NULL,
  reason TEXT,
  input_json TEXT,
  output_json TEXT,
  elapsed_ms REAL
);
CREATE TABLE IF NOT EXISTS scores(
  student_id TEXT NOT NULL,
  round INTEGER NOT NULL,
  game_id TEXT NOT NULL,
  points INTEGER NOT NULL,
  PRIMARY KEY(student_id, game_id)
);
CREATE INDEX IF NOT EXISTS idx_turns_game ON turns(game_id);
CREATE INDEX IF NOT EXISTS idx_scores_student ON scores(student_id);
"""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class DB:
    def __init__(self, path: str):
        dirpath = os.path.dirname(path)
        if dirpath:
            os.makedirs(dirpath, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        # migrate older databases that predate the is_practice / tournament_id columns
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(games)")}
        if "is_practice" not in cols:
            self.conn.execute("ALTER TABLE games ADD COLUMN is_practice INTEGER NOT NULL DEFAULT 0")
        if "tournament_id" not in cols:
            self.conn.execute("ALTER TABLE games ADD COLUMN tournament_id INTEGER")
        tcols = {r[1] for r in self.conn.execute("PRAGMA table_info(tournaments)")}
        if "players" not in tcols:
            self.conn.execute("ALTER TABLE tournaments ADD COLUMN players TEXT")
        self.conn.commit()
        # migrate older databases that predate the git-history columns
        sub_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(submissions)")}
        for col, decl in (("git_commit", "TEXT"), ("source", "TEXT NOT NULL DEFAULT 'web'"),
                          ("note", "TEXT NOT NULL DEFAULT ''")):
            if col not in sub_cols:
                self.conn.execute(f"ALTER TABLE submissions ADD COLUMN {col} {decl}")
        self.conn.commit()
        self._lock = threading.Lock()

    def close(self):
        with self._lock:
            self.conn.close()

    # --- students / auth -------------------------------------------------
    def add_student(self, name: str, token: str, email: str | None = None) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO students(name, email, token_hash, created_at) VALUES (?,?,?,?)",
                (name, email, hash_token(token), time.time()),
            )
            self.conn.commit()
            return cur.lastrowid

    def authenticate(self, name: str, token: str):
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM students WHERE name=? AND token_hash=?",
                (name, hash_token(token)),
            ).fetchone()

    def list_students(self):
        with self._lock:
            return self.conn.execute(
                """SELECT s.id, s.name, s.email,
                          (SELECT filename FROM submissions sub
                            WHERE sub.student_id=s.id AND sub.is_active=1) AS active_submission
                   FROM students s ORDER BY s.id"""
            ).fetchall()

    # --- submissions ------------------------------------------------------
    def add_submission(self, student_id: int, filename: str, code: bytes, *,
                       source: str = "web", note: str = "", git_commit: str | None = None) -> int:
        with self._lock:
            self.conn.execute(
                "UPDATE submissions SET is_active=0 WHERE student_id=?", (student_id,)
            )
            cur = self.conn.execute(
                "INSERT INTO submissions(student_id, filename, code, created_at, is_active,"
                " git_commit, source, note) VALUES (?,?,?,?,1,?,?,?)",
                (student_id, filename, code, time.time(), git_commit, source, note[:200]),
            )
            self.conn.commit()
            return cur.lastrowid

    def set_git_commit(self, sub_id: int, sha: str):
        with self._lock:
            self.conn.execute("UPDATE submissions SET git_commit=? WHERE id=?", (sha, sub_id))
            self.conn.commit()

    def student_name(self, student_id: int) -> str | None:
        with self._lock:
            row = self.conn.execute("SELECT name FROM students WHERE id=?", (student_id,)).fetchone()
            return row["name"] if row else None

    def list_submissions(self, student_id: int):
        with self._lock:
            return self.conn.execute(
                "SELECT id, filename, created_at, is_active, git_commit, source, note"
                " FROM submissions WHERE student_id=? ORDER BY id DESC", (student_id,)
            ).fetchall()

    def submission_by_id(self, sub_id: int):
        with self._lock:
            return self.conn.execute("SELECT * FROM submissions WHERE id=?", (sub_id,)).fetchone()

    def active_submission(self, student_id: int):
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM submissions WHERE student_id=? AND is_active=1",
                (student_id,),
            ).fetchone()

    def students_with_active_submissions(self):
        with self._lock:
            return self.conn.execute(
                """SELECT s.name, s.id AS student_id, sub.id AS submission_id, sub.filename
                   FROM students s JOIN submissions sub
                     ON sub.student_id=s.id AND sub.is_active=1 ORDER BY s.name"""
            ).fetchall()

    # --- tournaments (one-off events) --------------------------------------
    def create_tournament(self, label: str, games_per_round: int, table_size: int,
                          seed: int | None = None) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO tournaments(label, created_at, games_per_round, table_size, seed, status)"
                " VALUES (?,?,?,?,?, 'running')",
                (label, time.time(), int(games_per_round), int(table_size), seed),
            )
            self.conn.commit()
            return cur.lastrowid

    def set_tournament(self, tid: int, **fields):
        with self._lock:
            cols = ", ".join(f"{k}=?" for k in fields)
            self.conn.execute(f"UPDATE tournaments SET {cols} WHERE id=?",
                              (*fields.values(), tid))
            self.conn.commit()

    def get_tournament(self, tid: int):
        with self._lock:
            return self.conn.execute("SELECT * FROM tournaments WHERE id=?", (tid,)).fetchone()

    def list_tournaments(self, limit: int = 50):
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM tournaments ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def tournament_standings(self, tid: int):
        """Standings within one one-off event only (same winner-takes-pot
        points as the main leaderboard, which counts these games too).
        Every student who appears in any of the event's games is listed,
        even with 0 points/games/wins (game not finished or not played yet)."""
        with self._lock:
            # full roster comes from the event row (set when the event starts);
            # fall back to deriving it from created games for older events
            ev = self.conn.execute(
                "SELECT players FROM tournaments WHERE id=?", (tid,)).fetchone()
            players: list[str] = []
            seen: set[str] = set()
            if ev and ev["players"]:
                players = [p for p in ev["players"].split(",") if p]
                seen = set(players)
            else:
                for g in self.conn.execute(
                        "SELECT players FROM games WHERE tournament_id=?", (tid,)):
                    for p in g["players"].split(","):
                        if p not in seen:
                            seen.add(p)
                            players.append(p)
            student_names = {r["name"] for r in
                             self.conn.execute("SELECT name FROM students").fetchall()}
            players = [p for p in players if p in student_names]  # drop bots
            rows = self.conn.execute(
                """SELECT s.student_id, SUM(s.points) AS total, COUNT(*) AS games,
                          SUM(CASE WHEN g.winner = s.student_id THEN 1 ELSE 0 END) AS wins
                   FROM scores s
                   JOIN games g ON g.id = s.game_id AND g.tournament_id = ?
                   JOIN students st ON st.name = s.student_id
                   GROUP BY s.student_id""",
                (tid,),
            ).fetchall()
            by_student = {r["student_id"]: dict(r) for r in rows}
            out = [by_student.get(p) or {"student_id": p, "total": 0, "games": 0, "wins": 0}
                   for p in players]
            for r in rows:  # any scored student not seen in games (defensive)
                if r["student_id"] not in seen:
                    out.append(dict(r))
            out.sort(key=lambda r: (-r["total"], r["student_id"]))
            return out

    # --- games / turns / scores -------------------------------------------
    def create_game(self, game_id: str, round_no: int, table_no: int, players: list,
                    config_snapshot: str, is_practice: bool = False,
                    tournament_id: int | None = None):
        with self._lock:
            self.conn.execute(
                "INSERT INTO games(id, round, table_no, players, started_at, config_snapshot,"
                " is_practice, tournament_id) VALUES (?,?,?,?,?,?,?,?)",
                (game_id, round_no, table_no, ",".join(players), time.time(), config_snapshot,
                 int(is_practice), tournament_id),
            )
            self.conn.commit()

    def insert_turn(self, game_id: str, turn_no: int, player_id: str, status: str,
                    reason: str | None, input_json: str | None, output_json: str | None,
                    elapsed_ms: float | None):
        with self._lock:
            self.conn.execute(
                "INSERT INTO turns(game_id, turn_no, player_id, status, reason, input_json, output_json, elapsed_ms)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (game_id, turn_no, player_id, status, reason, input_json, output_json, elapsed_ms),
            )
            self.conn.commit()

    def finish_game(self, game_id: str, winner: str | None, end_reason: str | None):
        with self._lock:
            self.conn.execute(
                "UPDATE games SET finished_at=?, winner=?, end_reason=? WHERE id=?",
                (time.time(), winner, end_reason, game_id),
            )
            self.conn.commit()

    def add_scores(self, game_id: str, round_no: int, scores: dict):
        with self._lock:
            for student, points in scores.items():
                self.conn.execute(
                    "INSERT OR REPLACE INTO scores(student_id, round, game_id, points) VALUES (?,?,?,?)",
                    (student, round_no, game_id, points),
                )
            self.conn.commit()

    def standings(self):
        """Leaderboard standings for real students only: practice games never
        count, and bots that fill empty seats are not students."""
        with self._lock:
            return self.conn.execute(
                """SELECT s.student_id, SUM(s.points) AS total, COUNT(*) AS games,
                          SUM(CASE WHEN s.points>0 THEN s.points ELSE 0 END) AS won_points
                   FROM scores s
                   JOIN games g ON g.id = s.game_id AND g.is_practice = 0
                   JOIN students st ON st.name = s.student_id
                   GROUP BY s.student_id ORDER BY total DESC, s.student_id"""
            ).fetchall()

    def next_round_no(self) -> int:
        with self._lock:
            row = self.conn.execute("SELECT COALESCE(MAX(round), 0) + 1 AS n FROM games").fetchone()
            return row["n"]

    def games(self, student_id: str | None = None, tournament_id: int | None = None):
        with self._lock:
            q = "SELECT * FROM games"
            conds, params = [], []
            if student_id:
                conds.append("players LIKE ?")
                params.append(f"%{student_id}%")
            if tournament_id is not None:
                conds.append("tournament_id=?")
                params.append(tournament_id)
            if conds:
                q += " WHERE " + " AND ".join(conds)
            q += " ORDER BY started_at DESC, rowid DESC"  # newest first
            return self.conn.execute(q, params).fetchall()

    def unfinished_practice_games(self):
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM games WHERE is_practice=1 AND finished_at IS NULL"
                " ORDER BY started_at"
            ).fetchall()

    def get_game(self, game_id: str):
        with self._lock:
            return self.conn.execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()

    def turns(self, game_id: str):
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM turns WHERE game_id=? ORDER BY turn_no", (game_id,)
            ).fetchall()

    def scores_for_game(self, game_id: str):
        with self._lock:
            return self.conn.execute(
                "SELECT student_id, points FROM scores WHERE game_id=?", (game_id,)
            ).fetchall()
