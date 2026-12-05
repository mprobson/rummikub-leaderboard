"""End-to-end web tests via FastAPI's TestClient against a temp config/db."""
import io
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from rummikub.config import load_config
from web.app import create_app

ROOT = Path(__file__).resolve().parent.parent
ADMIN_TOKEN = "test-admin-token"


def make_web_cfg(tmp: Path) -> dict:
    cfg = load_config(str(ROOT / "config.yaml"))
    cfg["paths"]["database"] = str(tmp / "web.db")
    cfg["paths"]["submissions_dir"] = str(tmp / "subs")
    cfg["paths"]["scratch_dir"] = str(tmp / "scratch")
    cfg["limits"]["time_limit_seconds"] = 3.0
    cfg["tournament"]["max_turns"] = 25  # keep the round fast
    cfg["runner"]["max_concurrent_games"] = 1
    cfg["runner"]["warmup_time_limit_seconds"] = 0  # keep the round fast
    cfg["submission"]["smoke_test_time_limit_seconds"] = 5.0
    cfg["web"]["admin_token"] = ADMIN_TOKEN
    return cfg


class TestWeb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = make_web_cfg(Path(self.tmp.name))
        self.app = create_app(self.cfg)
        self.client = TestClient(self.app)
        self.db = self.app.state.db
        self.sid = self.db.add_student("alice", "tok123")

    def login(self, name="alice", token="tok123"):
        return self.client.post("/login", data={"name": name, "token": token},
                                follow_redirects=False)

    def admin_login(self):
        return self.client.post("/admin/login", data={"token": ADMIN_TOKEN},
                                follow_redirects=False)

    # --- auth ---------------------------------------------------------------
    def test_login_ok_and_bad_token(self):
        r = self.login()
        self.assertEqual(r.status_code, 303)
        self.assertIn("session", r.cookies)
        self.client.cookies.clear()
        r = self.login(token="wrong")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("session", r.cookies)
        self.assertIn("bad token", r.text.lower())

    def test_submit_requires_login(self):
        r = self.client.get("/submit", follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("/login", r.headers["location"])

    # --- pages ---------------------------------------------------------------
    def test_leaderboard_page_empty(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Leaderboard", r.text)

    def test_submit_py_then_listed(self):
        self.login()
        code = (ROOT / "examples" / "python" / "player.py").read_bytes()
        r = self.client.post("/submit", files={"file": ("player.py", code, "text/x-python")},
                             follow_redirects=False)
        self.assertEqual(r.status_code, 200)
        self.assertIn("now active", r.text)
        active = self.db.active_submission(self.sid)
        self.assertIsNotNone(active)
        sub_dir = Path(self.cfg["paths"]["submissions_dir"]) / str(self.sid) / str(active["id"])
        self.assertTrue((sub_dir / "run.sh").exists())
        r = self.client.get("/submissions")
        self.assertIn("player.py", r.text)

    def test_submit_zip_without_runsh_rejected(self):
        self.login()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("main.c", "int main(){}")
        r = self.client.post("/submit", files={"file": ("sub.zip", buf.getvalue(), "application/zip")})
        self.assertEqual(r.status_code, 200)
        self.assertIn("run.sh", r.text)

    # --- admin ---------------------------------------------------------------
    def test_admin_requires_token(self):
        r = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn("/admin/login", r.headers["location"])
        r = self.client.get("/admin", headers={"x-admin-token": "nope"}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        r = self.client.get("/admin", headers={"x-admin-token": ADMIN_TOKEN})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Run a round", r.text)

    def test_admin_add_student_shows_token_once(self):
        self.client.get("/admin", headers={"x-admin-token": ADMIN_TOKEN})
        r = self.client.post("/admin/students", data={"name": "bob", "email": "b@x.edu"},
                             headers={"x-admin-token": ADMIN_TOKEN}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        r = self.client.get(r.headers["location"], headers={"x-admin-token": ADMIN_TOKEN})
        self.assertIn("bob", r.text)
        self.assertRegex(r.text, r"Token \(show once\).*", )
        self.assertIsNotNone(self.db.authenticate("bob", self._extract_token(r.text)))

    def _extract_token(self, html: str) -> str:
        import re
        m = re.search(r"<code>([A-Za-z0-9_\-]{20,})</code>", html)
        self.assertIsNotNone(m)
        return m.group(1)

    # --- full loop: submit, run round in background, leaderboard, replay ------
    def test_round_end_to_end(self):
        self.login()
        code = (ROOT / "examples" / "python" / "player.py").read_bytes()
        self.client.post("/submit", files={"file": ("player.py", code, "text/x-python")})

        r = self.client.post("/admin/rounds/run", headers={"x-admin-token": ADMIN_TOKEN},
                             follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        deadline = time.time() + 90
        job = None
        while time.time() < deadline:
            jobs = list(self.app.state.jobs.values())
            self.assertEqual(len(jobs), 1)
            job = jobs[0]
            if job["status"] != "running":
                break
            time.sleep(0.3)
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["games"], 1)  # lone student + bot fill

        r = self.client.get("/api/leaderboard")
        self.assertEqual(r.status_code, 200)
        names = [s["student_id"] for s in r.json()["standings"]]
        self.assertIn("alice", names)

        r = self.client.get("/")
        self.assertIn("alice", r.text)

        games = self.db.games()
        self.assertEqual(len(games), 1)
        r = self.client.get(f"/games/{games[0]['id']}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Turns", r.text)
        self.assertIn("alice", r.text)


if __name__ == "__main__":
    unittest.main()
