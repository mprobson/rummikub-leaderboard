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


if __name__ == "__main__":
    unittest.main()
