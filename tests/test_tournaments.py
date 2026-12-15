"""One-off tournaments: DB events, run_tournament tagging, web pages, CLI."""
import contextlib
import io
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from rummikub import cli
from rummikub.config import load_config
from rummikub.db import DB
from rummikub.tournament import Tournament
from web.app import create_app

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = str(ROOT / "examples" / "python")
ADMIN_TOKEN = "test-admin-token"


def make_cfg(tmp: Path) -> dict:
    cfg = load_config(str(ROOT / "config.yaml"))
    cfg["paths"]["database"] = str(tmp / "test.db")
    cfg["paths"]["submissions_dir"] = str(tmp / "subs")
    cfg["paths"]["repos_dir"] = str(tmp / "repos")
    cfg["paths"]["scratch_dir"] = str(tmp / "scratch")
    cfg["limits"]["time_limit_seconds"] = 3.0
    cfg["tournament"]["max_turns"] = 25  # keep games fast
    cfg["tournament"]["one_off"] = {"games_per_round": 1, "table_size": 2, "seed": None}
    cfg["runner"]["max_concurrent_games"] = 1
    cfg["runner"]["warmup_time_limit_seconds"] = 0
    cfg["web"]["admin_token"] = ADMIN_TOKEN
    return cfg


def add_student_with_submission(db: DB, cfg: dict, name: str) -> int:
    """Insert a student + active submission row and stage the example player."""
    sid = db.add_student(name, "tok-" + name)
    sub_id = db.add_submission(sid, "player.py", b"code", git_commit=None)
    d = Path(cfg["paths"]["submissions_dir"]) / str(sid) / str(sub_id)
    shutil.copytree(EXAMPLE, d)
    return sid


class TournamentDBTest(unittest.TestCase):
    def test_schema_and_event_methods(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = make_cfg(tmp)
            db = DB(cfg["paths"]["database"])
            tid = db.create_tournament("Test event", 3, 4, seed=99)
            ev = db.get_tournament(tid)
            self.assertEqual(ev["status"], "running")
            self.assertEqual(ev["seed"], 99)
            db.set_tournament(tid, status="done", games_total=2, finished_at=time.time())
            ev = db.get_tournament(tid)
            self.assertEqual(ev["status"], "done")
            self.assertEqual([e["id"] for e in db.list_tournaments()], [tid])
            # games can be tagged with the event and filtered
            db.create_game("t1-g1", 1, 0, ["a", "b"], "{}", tournament_id=tid)
            db.create_game("r1-g1", 1, 0, ["a", "b"], "{}")
            self.assertEqual([g["id"] for g in db.games(tournament_id=tid)], ["t1-g1"])
            self.assertEqual(len(db.games()), 2)
            # event standings only see event games; both need student rows (join)
            db.add_student("a", "ta")
            db.add_student("b", "tb")
            db.add_scores("t1-g1", 1, {"a": 10})
            db.add_scores("r1-g1", 1, {"b": 5})
            st = db.tournament_standings(tid)
            # a has the event score; b is in the event's game so listed with 0
            self.assertEqual([(r["student_id"], r["total"]) for r in st],
                             [("a", 10), ("b", 0)])
            # main standings still see both games (both non-practice)
            totals = {r["student_id"]: r["total"] for r in db.standings()}
            self.assertEqual(totals, {"a": 10, "b": 5})

    def test_tournament_standings_lists_all_players_with_wins(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = make_cfg(tmp)
            db = DB(cfg["paths"]["database"])
            db.add_student("a", "ta")
            db.add_student("b", "tb")
            db.add_student("c", "tc")
            tid = db.create_tournament("ev", 1, 2, None)
            # one unfinished game (a,b), one finished game (a,c)
            db.create_game("t1-g1", 1, 0, ["a", "b"], "{}", tournament_id=tid)
            db.create_game("t1-g2", 1, 1, ["a", "c"], "{}", tournament_id=tid)
            db.finish_game("t1-g2", "a", "emptied hand")
            db.add_scores("t1-g2", 1, {"a": 12, "c": -12})
            st = db.tournament_standings(tid)
            # all three players listed, even b whose game hasn't finished
            self.assertEqual([r["student_id"] for r in st], ["a", "b", "c"])
            by = {r["student_id"]: r for r in st}
            self.assertEqual(by["a"]["wins"], 1)
            self.assertEqual(by["a"]["total"], 12)
            self.assertEqual(by["b"]["wins"], 0)
            self.assertEqual(by["b"]["total"], 0)
            self.assertEqual(by["b"]["games"], 0)
            self.assertEqual(by["c"]["total"], -12)

    def test_tournament_standings_uses_event_roster_before_any_game(self):
        # the event's player roster is stored at start, so everyone appears
        # even before their first game exists (e.g. the one sitting out
        # game 1) — not just the players of already-created games
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = make_cfg(tmp)
            db = DB(cfg["paths"]["database"])
            for n in ("a", "b", "c", "d", "e"):
                db.add_student(n, "t" + n)
            tid = db.create_tournament("ev", 1, 4, None)
            db.set_tournament(tid, players="a,b,c,d,e")  # what run_tournament sets
            db.create_game("t1-g1", 1, 0, ["a", "b", "c", "d"], "{}",
                           tournament_id=tid)  # e sits out game 1
            st = db.tournament_standings(tid)
            self.assertEqual([r["student_id"] for r in st],
                             ["a", "b", "c", "d", "e"])  # all five, zeros
            self.assertTrue(all(r["total"] == 0 and r["wins"] == 0 for r in st))


class RunTournamentTest(unittest.TestCase):
    def test_run_tournament_tags_games_and_records_seed(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = make_cfg(tmp)
            db = DB(cfg["paths"]["database"])
            add_student_with_submission(db, cfg, "alice")
            add_student_with_submission(db, cfg, "bob")
            sources = {r["name"]: str(Path(cfg["paths"]["submissions_dir"]) /
                                     str(r["student_id"]) / str(r["submission_id"]))
                       for r in db.students_with_active_submissions()}
            tid = db.create_tournament("E2E", 1, 2, None)
            results = Tournament(cfg, db).run_tournament(
                tid, sources, games_per_round=1, table_size=2, seed=None)
            self.assertEqual(len(results), 1)  # 2 players, table size 2, 1 gpr
            res = results[0]
            self.assertTrue(res.game_id.startswith(f"t{tid}-g"))
            game = db.get_game(res.game_id)
            self.assertEqual(game["tournament_id"], tid)
            self.assertEqual(game["is_practice"], 0)  # counts on the leaderboard
            ev = db.get_tournament(tid)
            self.assertEqual(ev["games_total"], 1)
            self.assertIsNotNone(ev["seed"])  # random seed recorded for replay
            # event + main standings both have the scores
            self.assertEqual(len(db.tournament_standings(tid)), 2)
            self.assertEqual(len(db.standings()), 2)


class WebTournamentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = make_cfg(Path(self.tmp.name))
        self.app = create_app(self.cfg)
        self.client = TestClient(self.app)
        self.db = self.app.state.db
        add_student_with_submission(self.db, self.cfg, "alice")
        add_student_with_submission(self.db, self.cfg, "bob")

    def test_admin_run_redirects_to_live_tournament_page(self):
        resp = self.client.post("/admin/tournaments/run",
                                data={"label": "Class final", "games_per_round": "1",
                                      "table_size": "2", "seed": "7"},
                                headers={"x-admin-token": ADMIN_TOKEN},
                                follow_redirects=False)
        self.assertEqual(resp.status_code, 303)
        self.assertRegex(resp.headers["location"], r"^/tournaments/\d+$")
        tid = int(resp.headers["location"].rsplit("/", 1)[1])
        # wait for the background event to finish
        deadline = time.time() + 60
        while time.time() < deadline:
            ev = self.db.get_tournament(tid)
            if ev["status"] != "running":
                break
            time.sleep(0.2)
        self.assertEqual(ev["status"], "done", ev["error"])
        self.assertEqual(ev["label"], "Class final")
        self.assertEqual(ev["seed"], 7)
        # public pages render
        r = self.client.get("/tournaments")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Class final", r.text)
        r = self.client.get(f"/tournaments/{tid}")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Event standings", r.text)
        # column order: Player, Points, Games, Wins (wins last)
        self.assertIn("<th>Player</th><th>Points</th><th>Games</th><th>Wins</th>", r.text)
        self.assertIn("t%d-g1" % tid, r.text)
        # Started is a human-readable timestamp, not a raw epoch
        import re
        self.assertRegex(r.text, r"Started \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
        self.assertNotIn("Winner-takes-pot within this event", r.text)
        # finished tournament bolds the winner's row and adds a medal
        self.assertIn("winner-row", r.text)
        self.assertIn("🏅", r.text)
        self.assertNotIn("winner-banner", r.text)
        r = self.client.get("/tournaments")
        self.assertNotIn("badge winner", r.text)  # list page stays plain
        # games list filter + badge
        r = self.client.get(f"/games?tournament={tid}")
        self.assertIn("t%d-g1" % tid, r.text)
        r = self.client.get("/games")
        self.assertIn("t%d" % tid, r.text)
        # admin page shows the event
        r = self.client.get("/admin", headers={"x-admin-token": ADMIN_TOKEN})
        self.assertIn("Class final", r.text)
        # unauthenticated admin POST is redirected to login
        r = self.client.post("/admin/tournaments/run", data={}, follow_redirects=False)
        self.assertEqual(r.status_code, 303)

    def test_tournaments_pages_are_public(self):
        self.assertEqual(self.client.get("/tournaments").status_code, 200)
        self.assertEqual(self.client.get("/tournaments/999").status_code, 404)

    def test_students_without_submissions_are_excluded(self):
        # a student with no active submission must not be in the event
        self.db.add_student("nosub", "tok-nosub")
        resp = self.client.post("/admin/tournaments/run",
                               data={"label": "x", "games_per_round": "1",
                                     "table_size": "2", "seed": "3"},
                               headers={"x-admin-token": ADMIN_TOKEN},
                               follow_redirects=False)
        self.assertEqual(resp.status_code, 303)
        tid = int(resp.headers["location"].rsplit("/", 1)[1])
        deadline = time.time() + 60
        while time.time() < deadline:
            ev = self.db.get_tournament(tid)
            if ev["status"] != "running":
                break
            time.sleep(0.2)
        self.assertEqual(ev["status"], "done", ev["error"])
        self.assertEqual(ev["players"], "alice,bob")  # not nosub
        self.assertNotIn("nosub", [r["student_id"] for r in self.db.tournament_standings(tid)])
        games = self.db.games(tournament_id=tid)
        self.assertTrue(all("nosub" not in g["players"] for g in games))


class CliTournamentTest(unittest.TestCase):
    def test_cli_tournament(self):
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            cfg = make_cfg(tmp)
            cfg_path = tmp / "config.yaml"
            cfg_path.write_text(
                "paths:\n"
                f"  database: {cfg['paths']['database']}\n"
                f"  submissions_dir: {cfg['paths']['submissions_dir']}\n"
                f"  repos_dir: {cfg['paths']['repos_dir']}\n"
                f"  scratch_dir: {cfg['paths']['scratch_dir']}\n"
                "limits:\n  time_limit_seconds: 3.0\n"
                "runner:\n  max_concurrent_games: 1\n  warmup_time_limit_seconds: 0\n"
                "tournament:\n  max_turns: 25\n  one_off:\n    games_per_round: 1\n"
                "    table_size: 2\n    seed: null\n"
                f"web:\n  admin_token: {ADMIN_TOKEN}\n")
            db = DB(cfg["paths"]["database"])
            add_student_with_submission(db, cfg, "alice")
            add_student_with_submission(db, cfg, "bob")
            db.close()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli.main(["--config", str(cfg_path), "tournament",
                          "--label", "CLI event", "-g", "1", "--table-size", "2",
                          "--seed", "11"])
            out = buf.getvalue()
            self.assertIn("tournament #1 (CLI event)", out)
            self.assertIn("event standings", out)
            db = DB(cfg["paths"]["database"])
            ev = db.get_tournament(1)
            self.assertEqual(ev["status"], "done")
            self.assertEqual(ev["seed"], 11)
            self.assertEqual(ev["games_total"], 1)
            self.assertEqual(len(db.tournament_standings(1)), 2)


if __name__ == "__main__":
    unittest.main()
