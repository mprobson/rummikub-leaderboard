"""Per-student git history repos: commit, history, diff, name safety."""
import shutil
import tempfile
import unittest
from pathlib import Path

from rummikub import gitstore
from rummikub.config import load_config

ROOT = Path(__file__).resolve().parent.parent


def make_cfg(tmp: str) -> dict:
    cfg = load_config(str(ROOT / "config.yaml"))
    cfg["paths"]["repos_dir"] = str(Path(tmp) / "repos")
    return cfg


@unittest.skipUnless(shutil.which("git"), "git not installed")
class TestGitstore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = make_cfg(self.tmp.name)

    def _tree(self, name: str, files: dict) -> str:
        d = Path(self.tmp.name) / name
        d.mkdir()
        for rel, content in files.items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        return str(d)

    def test_commit_history_diff(self):
        sha1 = gitstore.commit_tree(self.cfg, "alice", self._tree("v1", {
            "run.sh": "#!/bin/sh\necho a\n",
            "player.py": "print('v1')\n",
        }), "submission (web, a.zip)")
        self.assertTrue(sha1)
        sha2 = gitstore.commit_tree(self.cfg, "alice", self._tree("v2", {
            "run.sh": "#!/bin/sh\necho b\n",
            "player.py": "print('v2')\n",
            "extra/notes.txt": "hello\n",
        }), "submission (web, b.zip)")
        self.assertNotEqual(sha1, sha2)

        hist = gitstore.history(self.cfg, "alice")
        self.assertEqual([h["sha"] for h in hist], [sha2, sha1])  # newest first
        self.assertIn("b.zip", hist[0]["subject"])
        self.assertGreater(hist[0]["time"], 0)

        d = gitstore.diff(self.cfg, "alice", sha1, sha2)
        self.assertIn("diff --git", d["patch"])
        self.assertIn("echo b", d["patch"])
        self.assertIn("player.py", d["stat"])
        self.assertFalse(d["truncated"])

    def test_deletion_is_staged(self):
        sha1 = gitstore.commit_tree(self.cfg, "bob", self._tree("v1", {
            "run.sh": "x\n", "old.py": "gone\n"}), "first")
        sha2 = gitstore.commit_tree(self.cfg, "bob", self._tree("v2", {"run.sh": "x\n"}), "second")
        d = gitstore.diff(self.cfg, "bob", sha1, sha2)
        self.assertIn("old.py", d["patch"])
        self.assertIn("deleted file", d["patch"])

    def test_repos_are_per_student(self):
        gitstore.commit_tree(self.cfg, "alice", self._tree("a", {"run.sh": "a\n"}), "a")
        gitstore.commit_tree(self.cfg, "bob", self._tree("b", {"run.sh": "b\n"}), "b")
        self.assertEqual(len(gitstore.history(self.cfg, "alice")), 1)
        self.assertEqual(len(gitstore.history(self.cfg, "bob")), 1)

    def test_bad_name_rejected(self):
        with self.assertRaises(ValueError):
            gitstore.repo_path(self.cfg, "../evil")
        with self.assertRaises(ValueError):
            gitstore.repo_path(self.cfg, "")

    def test_missing_repo_history_empty(self):
        self.assertEqual(gitstore.history(self.cfg, "nobody"), [])

    def test_relative_repos_dir_still_stages_files(self):
        # regression: with a relative repos_dir and git add run from the
        # staging cwd, the index path must stay absolute or trees come out empty
        import os
        cwd = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            cfg = load_config(str(ROOT / "config.yaml"))
            cfg["paths"]["repos_dir"] = "repos"  # relative, like the real config
            sha = gitstore.commit_tree(cfg, "alice", self._tree("v1", {"run.sh": "x\n"}), "m")
            self.assertTrue(sha)
            import subprocess
            out = subprocess.run(["git", "--git-dir", "repos/alice.git", "ls-tree", "-r", "--name-only", "main"],
                                 capture_output=True, text=True)
            self.assertIn("run.sh", out.stdout)
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
