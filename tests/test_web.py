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
    cfg["paths"]["repos_dir"] = str(tmp / "repos")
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

    # --- practice games ------------------------------------------------------
    def test_practice_game_end_to_end(self):
        self.login()
        code = (ROOT / "examples" / "python" / "player.py").read_bytes()
        self.client.post("/submit", files={"file": ("player.py", code, "text/x-python")})

        r = self.client.post("/practice", follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertEqual(r.headers["location"], "/games")

        deadline = time.time() + 90
        job = None
        while time.time() < deadline:
            jobs = [j for j in self.app.state.jobs.values() if j.get("round") == "practice"]
            if jobs and jobs[0]["status"] != "running":
                job = jobs[0]
                break
            time.sleep(0.3)
        self.assertIsNotNone(job, "practice job never finished")
        self.assertEqual(job["status"], "done", job)

        games = self.db.games()
        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]["is_practice"], 1)
        self.assertEqual(games[0]["round"], 0)
        self.assertIn("alice", games[0]["players"].split(","))

        # practice games are excluded from the leaderboard
        r = self.client.get("/api/leaderboard")
        self.assertEqual(r.json()["standings"], [])

        # but visible in the games list (with badge) and replayable
        r = self.client.get("/games")
        self.assertIn("practice", r.text)
        r = self.client.get(f"/games/{games[0]['id']}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("alice", r.text)

    def test_practice_requires_active_submission(self):
        self.login()
        r = self.client.post("/practice", follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertEqual(r.headers["location"], "/submit")
        self.assertEqual(self.db.games(), [])

    def test_practice_rate_limited_one_at_a_time(self):
        self.login()
        code = (ROOT / "examples" / "python" / "player.py").read_bytes()
        self.client.post("/submit", files={"file": ("player.py", code, "text/x-python")})
        # simulate a still-running practice game for alice
        self.db.create_game("practice-alice-abc", 0, 0, ["alice", "bot-0"], "{}", is_practice=True)
        r = self.client.post("/practice")
        self.assertEqual(r.status_code, 200)
        self.assertIn("already have a practice game running", r.text)
        self.assertEqual(len(self.db.games()), 1)  # no second game created

    # --- submission history (git) --------------------------------------------
    @unittest.skipUnless(__import__("shutil").which("git"), "git not installed")
    def test_submission_history_and_diff(self):
        self.login()
        code1 = (ROOT / "examples" / "python" / "player.py").read_bytes()
        self.client.post("/submit", data={"code": code1.decode(), "filename": "player.py",
                                          "note": "v1 starter"})
        code2 = code1 + b"\n# v2: still draws\n"
        self.client.post("/submit", data={"code": code2.decode(), "filename": "player.py",
                                          "note": "v2 comment"})
        r = self.client.get("/submissions")
        self.assertIn("v2 comment", r.text)
        self.assertIn("v1 starter", r.text)
        self.assertIn("vs previous", r.text)
        rows = self.db.list_submissions(self.sid)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["git_commit"] for r in rows))
        new, old = rows[0], rows[1]

        r = self.client.get(f"/submissions/diff?from={old['id']}&to={new['id']}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("v2: still draws", r.text)

        # privacy: another student cannot diff alice's submissions
        self.db.add_student("bob", "tok2")
        self.client.cookies.clear()
        self.login("bob", "tok2")
        r = self.client.get(f"/submissions/diff?from={old['id']}&to={new['id']}",
                            follow_redirects=False)
        self.assertEqual(r.status_code, 403)

        # admin can view history + diff for any student
        r = self.client.get("/admin/history/alice", headers={"x-admin-token": ADMIN_TOKEN})
        self.assertEqual(r.status_code, 200)
        self.assertIn("v1 starter", r.text)
        r = self.client.get(f"/admin/diff/alice?from={old['id']}&to={new['id']}",
                            headers={"x-admin-token": ADMIN_TOKEN})
        self.assertEqual(r.status_code, 200)
        self.assertIn("v2: still draws", r.text)


if __name__ == "__main__":
    unittest.main()
