"""Submission storage: zip layout rules, macOS wrapper-folder unwrap, safety."""
import io
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from rummikub.config import load_config
from rummikub.db import DB
from rummikub.submissions import store_submission

ROOT = Path(__file__).resolve().parent.parent


def make_zip(entries: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in entries.items():
            z.writestr(name, content if isinstance(content, bytes) else content.encode())
    return buf.getvalue()


class TestSubmissions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = load_config(str(ROOT / "config.yaml"))
        self.cfg["paths"]["database"] = str(Path(self.tmp.name) / "t.db")
        self.cfg["paths"]["submissions_dir"] = str(Path(self.tmp.name) / "subs")
        self.cfg["paths"]["repos_dir"] = str(Path(self.tmp.name) / "repos")
        self.cfg["paths"]["scratch_dir"] = str(Path(self.tmp.name) / "scratch")
        self.cfg["submission"]["smoke_test"] = False  # layout tests don't run code
        self.db = DB(self.cfg["paths"]["database"])
        self.addCleanup(self.db.close)
        self.sid = self.db.add_student("alice", "tok")

    def dest(self, sub_id: int) -> Path:
        return Path(self.cfg["paths"]["submissions_dir"]) / str(self.sid) / str(sub_id)

    def test_zip_with_run_sh_at_root(self):
        data = make_zip({"run.sh": "#!/bin/bash\n", "player.py": "print(1)"})
        sub = store_submission(self.cfg, self.db, self.sid, "a.zip", data)
        self.assertTrue((self.dest(sub) / "run.sh").exists())
        self.assertTrue((self.dest(sub) / "player.py").exists())

    def test_single_wrapper_folder_is_unwrapped(self):
        # macOS Finder zips a folder as cpp/run.sh, __MACOSX/._run.sh, ...
        data = make_zip({
            "cpp/": "",
            "cpp/run.sh": "#!/bin/bash\n",
            "cpp/player.cpp": "int main(){}",
            "cpp/vendor/nlohmann/json.hpp": "// json",
            "__MACOSX/._cpp": "junk",
            "__MACOSX/cpp/._run.sh": "junk",
        })
        sub = store_submission(self.cfg, self.db, self.sid, "cpp.zip", data)
        d = self.dest(sub)
        self.assertTrue((d / "run.sh").exists())
        self.assertTrue((d / "player.cpp").exists())
        self.assertTrue((d / "vendor" / "nlohmann" / "json.hpp").exists())
        self.assertFalse((d / "cpp").exists())
        self.assertFalse((d / "__MACOSX").exists())

    def test_multiple_top_level_entries_without_root_run_sh_rejected(self):
        data = make_zip({"a/run.sh": "x", "b/run.sh": "x"})
        with self.assertRaisesRegex(ValueError, "run.sh at its root"):
            store_submission(self.cfg, self.db, self.sid, "bad.zip", data)

    def test_no_run_sh_rejected(self):
        data = make_zip({"player.py": "print(1)"})
        with self.assertRaisesRegex(ValueError, "run.sh at its root"):
            store_submission(self.cfg, self.db, self.sid, "bad.zip", data)

    def test_path_traversal_rejected(self):
        data = make_zip({"run.sh": "x", "../evil.sh": "x"})
        with self.assertRaisesRegex(ValueError, "unsafe path"):
            store_submission(self.cfg, self.db, self.sid, "evil.zip", data)

    def test_not_a_zip(self):
        with self.assertRaisesRegex(ValueError, "not a valid zip"):
            store_submission(self.cfg, self.db, self.sid, "bad.zip", b"hello")

    def test_py_autowrap(self):
        sub = store_submission(self.cfg, self.db, self.sid, "player.py", b"print('{}')")
        d = self.dest(sub)
        self.assertEqual((d / "player.py").read_bytes(), b"print('{}')")
        self.assertIn("player.py", (d / "run.sh").read_text())

    def test_bad_extension(self):
        with self.assertRaisesRegex(ValueError, ".zip"):
            store_submission(self.cfg, self.db, self.sid, "x.txt", b"hi")


DRAW_RUN_SH = '#!/bin/sh\nprintf \'{"draw":true}\\n\'\n'
PERSISTENT_PLAYER = (
    "import sys, json\n"
    "for line in sys.stdin:\n"
    "    m = json.loads(line)\n"
    "    if m['type'] == 'init':\n"
    "        print(json.dumps({'type': 'ready'}), flush=True)\n"
    "    elif m['type'] == 'turn':\n"
    "        print(json.dumps({'type': 'draw'}), flush=True)\n"
)


class TestSmokeTest(unittest.TestCase):
    """With submission.smoke_test on, uploads are probe-run once and rejected
    with a clear error if they crash, hang, or emit invalid output."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = load_config(str(ROOT / "config.yaml"))
        self.cfg["paths"]["database"] = str(Path(self.tmp.name) / "t.db")
        self.cfg["paths"]["submissions_dir"] = str(Path(self.tmp.name) / "subs")
        self.cfg["paths"]["repos_dir"] = str(Path(self.tmp.name) / "repos")
        self.cfg["paths"]["scratch_dir"] = str(Path(self.tmp.name) / "scratch")
        self.cfg["submission"]["smoke_test"] = True
        self.cfg["submission"]["smoke_test_time_limit_seconds"] = 3.0
        self.db = DB(self.cfg["paths"]["database"])
        self.addCleanup(self.db.close)
        self.sid = self.db.add_student("alice", "tok")

    def test_good_zip_accepted(self):
        data = make_zip({"run.sh": DRAW_RUN_SH})
        sub = store_submission(self.cfg, self.db, self.sid, "ok.zip", data)
        self.assertTrue(sub)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_git_commit_recorded(self):
        data = make_zip({"run.sh": DRAW_RUN_SH})
        sub = store_submission(self.cfg, self.db, self.sid, "ok.zip", data,
                               source="cli", note="my note")
        row = self.db.submission_by_id(sub)
        self.assertIsNotNone(row["git_commit"])
        self.assertEqual(row["source"], "cli")
        self.assertEqual(row["note"], "my note")
        from rummikub import gitstore
        self.assertEqual(len(gitstore.history(self.cfg, "alice")), 1)

    def test_good_py_autowrap_accepted(self):
        code = b'import sys, json\nprint(json.dumps({"draw": True}))\n'
        sub = store_submission(self.cfg, self.db, self.sid, "player.py", code)
        self.assertTrue(sub)

    def test_garbage_output_rejected(self):
        data = make_zip({"run.sh": "#!/bin/sh\necho hello\n"})
        with self.assertRaisesRegex(ValueError, "smoke test failed"):
            store_submission(self.cfg, self.db, self.sid, "bad.zip", data)
        self.assertIsNone(self.db.active_submission(self.sid))  # nothing stored

    def test_syntax_error_py_rejected(self):
        with self.assertRaisesRegex(ValueError, "smoke test failed"):
            store_submission(self.cfg, self.db, self.sid, "player.py", b"def broken(:\n")

    def test_hanging_run_sh_rejected_as_timeout(self):
        data = make_zip({"run.sh": "#!/bin/sh\nsleep 30\n"})
        with self.assertRaisesRegex(ValueError, "timed out"):
            store_submission(self.cfg, self.db, self.sid, "slow.zip", data)

    def test_persistent_mode_smoke(self):
        self.cfg["runner"]["mode"] = "persistent"
        data = make_zip({"run.sh": "#!/bin/sh\nexec python3 player.py\n",
                         "player.py": PERSISTENT_PLAYER})
        sub = store_submission(self.cfg, self.db, self.sid, "p.zip", data)
        self.assertTrue(sub)

    def test_persistent_mode_garbage_rejected(self):
        self.cfg["runner"]["mode"] = "persistent"
        data = make_zip({"run.sh": "#!/bin/sh\necho garbage\n"})
        with self.assertRaisesRegex(ValueError, "smoke test failed"):
            store_submission(self.cfg, self.db, self.sid, "p.zip", data)


if __name__ == "__main__":
    unittest.main()
