import sqlite3
import tempfile
import unittest
from pathlib import Path

from rummikub.db import DB, hash_token


class TestDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = DB(str(Path(self.tmp.name) / "t.db"))
        self.addCleanup(self.db.close)
        # game players used below must be registered students (bots are not)
        self.db.add_student("a", "ta")
        self.db.add_student("b", "tb")

    def test_student_auth(self):
        sid = self.db.add_student("alice", "secret-token", email="a@x.edu")
        self.assertIsNotNone(self.db.authenticate("alice", "secret-token"))
        self.assertIsNone(self.db.authenticate("alice", "wrong"))
        self.assertIsNone(self.db.authenticate("bob", "secret-token"))
        row = self.db.authenticate("alice", "secret-token")
        self.assertEqual(row["token_hash"], hash_token("secret-token"))
        self.assertNotIn("secret-token", row["token_hash"])

    def test_submission_activation(self):
        sid = self.db.add_student("alice", "tok")
        first = self.db.add_submission(sid, "v1.py", b"print(1)")
        second = self.db.add_submission(sid, "v2.py", b"print(2)")
        active = self.db.active_submission(sid)
        self.assertEqual(active["id"], second)
        self.assertEqual(active["code"], b"print(2)")
        rows = self.db.students_with_active_submissions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["filename"], "v2.py")

    def test_game_turn_score_roundtrip(self):
        self.db.create_game("g1", 1, 0, ["a", "b"], "{}")
        self.db.insert_turn("g1", 0, "a", "ok", "ok", "{}", '{"draw": true}', 12.5)
        self.db.insert_turn("g1", 1, "b", "draw", None, "{}", '{"draw": true}', 3.0)
        self.db.finish_game("g1", "a", "emptied hand")
        self.db.add_scores("g1", 1, {"a": 20, "b": -20})
        game = self.db.get_game("g1")
        self.assertEqual(game["winner"], "a")
        self.assertEqual(game["players"], "a,b")
        turns = self.db.turns("g1")
        self.assertEqual([t["status"] for t in turns], ["ok", "draw"])
        self.assertAlmostEqual(turns[0]["elapsed_ms"], 12.5)
        standings = self.db.standings()
        self.assertEqual(standings[0]["student_id"], "a")
        self.assertEqual(standings[0]["total"], 20)
        self.assertEqual(self.db.scores_for_game("g1")[0]["points"], 20)
        self.assertEqual(len(self.db.games("a")), 1)
        self.assertEqual(len(self.db.games()), 1)

    def test_games_newest_first(self):
        self.db.create_game("g1", 1, 0, ["a", "b"], "{}")
        self.db.create_game("g2", 1, 1, ["a", "b"], "{}")
        self.db.create_game("g3", 2, 0, ["a", "b"], "{}", tournament_id=1)
        ids = [g["id"] for g in self.db.games()]
        self.assertEqual(ids, ["g3", "g2", "g1"])  # reverse chronological
        self.assertEqual([g["id"] for g in self.db.games(tournament_id=1)], ["g3"])

    def test_practice_games_excluded_from_standings(self):
        self.db.create_game("g1", 1, 0, ["a", "b"], "{}")
        self.db.finish_game("g1", "a", "emptied hand")
        self.db.add_scores("g1", 1, {"a": 20, "b": -20})
        self.db.create_game("practice-a-x", 0, 0, ["a", "bot-0"], "{}", is_practice=True)
        self.db.finish_game("practice-a-x", "a", "emptied hand")
        self.db.add_scores("practice-a-x", 0, {"a": 50})
        standings = {r["student_id"]: r["total"] for r in self.db.standings()}
        self.assertEqual(standings.get("a"), 20)  # practice points not counted
        self.assertNotIn("bot-0", standings)  # only played practice games
        self.assertEqual(self.db.get_game("practice-a-x")["is_practice"], 1)
        # unfinished practice games are discoverable (rate limiting)
        self.db.create_game("practice-a-y", 0, 0, ["a", "bot-0"], "{}", is_practice=True)
        running = self.db.unfinished_practice_games()
        self.assertEqual([g["id"] for g in running], ["practice-a-y"])

    def test_bots_excluded_from_standings(self):
        self.db.create_game("g1", 1, 0, ["a", "bot-0"], "{}")
        self.db.finish_game("g1", "bot-0", "emptied hand")
        self.db.add_scores("g1", 1, {"a": -30, "bot-0": 30})
        standings = {r["student_id"]: r["total"] for r in self.db.standings()}
        self.assertEqual(standings, {"a": -30})  # bot-0 has a score row but is not a student

    def test_migrates_is_practice_column(self):
        path = str(Path(self.tmp.name) / "old.db")
        conn = sqlite3.connect(path)
        conn.executescript(
            "CREATE TABLE games(id TEXT PRIMARY KEY, round INTEGER NOT NULL,"
            " table_no INTEGER NOT NULL, players TEXT NOT NULL, started_at REAL NOT NULL,"
            " finished_at REAL, winner TEXT, end_reason TEXT, config_snapshot TEXT);"
        )
        conn.commit()
        conn.close()
        db = DB(path)  # must add the column without failing
        self.addCleanup(db.close)
        db.create_game("g", 1, 0, ["a", "b"], "{}", is_practice=True)
        self.assertEqual(db.get_game("g")["is_practice"], 1)


if __name__ == "__main__":
    unittest.main()
