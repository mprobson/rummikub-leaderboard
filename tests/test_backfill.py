import copy
import tempfile
import time
import unittest
from pathlib import Path

from rummikub import gitstore
from rummikub.config import DEFAULTS
from rummikub.db import DB
from tools.backfill_history import run_backfill


def make_cfg(tmp: Path) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    cfg["paths"]["database"] = str(tmp / "test.db")
    cfg["paths"]["submissions_dir"] = str(tmp / "submissions")
    cfg["paths"]["repos_dir"] = str(tmp / "repos")
    return cfg


class BackfillTest(unittest.TestCase):
    def test_backfill_commits_old_submissions_with_original_timestamps(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = make_cfg(tmp)
            db = DB(cfg["paths"]["database"])
            sid = db.add_student("alice", "tok")
            t0 = time.time() - 3600
            # two old submissions, git_commit NULL, staged dirs present
            for i, fname in enumerate(("v1.py", "v2.py")):
                sub_id = db.add_submission(sid, fname, b"code", source="web",
                                           note="", git_commit=None)
                d = Path(cfg["paths"]["submissions_dir"]) / str(sid) / str(sub_id)
                d.mkdir(parents=True)
                (d / "player.py").write_text(f"# {fname}\n")
                db.conn.execute("UPDATE submissions SET created_at=? WHERE id=?",
                                (t0 + i, sub_id))
                db.conn.commit()
            # one submission already has history -> skipped
            done_id = db.add_submission(sid, "v3.py", b"code", git_commit="deadbeef")
            db.close()

            stats = run_backfill(cfg)
            self.assertEqual(stats["committed"], 2)
            self.assertEqual(stats["already_had_history"], 1)
            self.assertEqual(stats["missing_dir"], 0)
            self.assertEqual(stats["failed"], 0)

            db = DB(cfg["paths"]["database"])
            rows = db.list_submissions(sid)
            self.assertTrue(all(r["git_commit"] for r in rows if r["id"] != done_id))
            hist = gitstore.history(cfg, "alice")
            self.assertEqual(len(hist), 2)
            # commits carry the original upload timestamps
            self.assertEqual(int(hist[-1]["time"]), int(t0))
            self.assertEqual(int(hist[0]["time"]), int(t0 + 1))
            # diff between the two backfilled commits works
            shas = [h["sha"] for h in hist]  # newest first
            d = gitstore.diff(cfg, "alice", shas[1], shas[0])
            self.assertIsNotNone(d)
            self.assertIn("v2.py", d["patch"])

            # idempotent: second run commits nothing new
            stats2 = run_backfill(cfg)
            self.assertEqual(stats2["committed"], 0)
            self.assertEqual(stats2["already_had_history"], 3)

    def test_backfill_with_relative_paths_commits_real_files(self):
        """Regression: relative submissions_dir/repos_dir made commit_tree's
        --work-tree resolve twice -> empty trees. Uses relative cfg paths."""
        import os
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = copy.deepcopy(DEFAULTS)
            cfg["paths"]["database"] = "test.db"          # relative
            cfg["paths"]["submissions_dir"] = "submissions"
            cfg["paths"]["repos_dir"] = "repos"
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                db = DB(cfg["paths"]["database"])
                sid = db.add_student("carol", "tok")
                sub_id = db.add_submission(sid, "v1.py", b"code", git_commit=None)
                d = Path("submissions") / str(sid) / str(sub_id)
                d.mkdir(parents=True)
                (d / "player.py").write_text("# hello\n")
                db.close()
                stats = run_backfill(cfg)
                self.assertEqual(stats["committed"], 1)
                import subprocess
                out = subprocess.run(
                    ["git", "--git-dir", os.path.abspath("repos/carol.git"),
                     "ls-tree", "-r", "--name-only", "main"],
                    capture_output=True, text=True)
                self.assertIn("player.py", out.stdout)
            finally:
                os.chdir(old_cwd)

    def test_backfill_skips_rows_without_staged_dirs(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = make_cfg(tmp)
            db = DB(cfg["paths"]["database"])
            sid = db.add_student("bob", "tok")
            db.add_submission(sid, "gone.py", b"code", git_commit=None)  # no dir
            db.close()
            stats = run_backfill(cfg)
            self.assertEqual(stats["missing_dir"], 1)
            self.assertEqual(stats["committed"], 0)


if __name__ == "__main__":
    unittest.main()
