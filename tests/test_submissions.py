"""Submission storage: zip layout rules, macOS wrapper-folder unwrap, safety."""
import io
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


if __name__ == "__main__":
    unittest.main()
