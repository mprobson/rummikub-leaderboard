import random
import tempfile
import unittest
from itertools import combinations
from pathlib import Path

from rummikub.bots import greedy_bot, random_legal_bot
from rummikub.config import load_config
from rummikub.db import DB
from rummikub.tournament import Tournament, schedule_round_robin

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


def make_test_config(tmp: Path, mode="per-turn") -> dict:
    cfg = load_config(str(ROOT / "config.yaml"))
    cfg["paths"]["database"] = str(tmp / "test.db")
    cfg["paths"]["scratch_dir"] = str(tmp / "scratch")
    cfg["runner"]["mode"] = mode
    cfg["runner"]["max_concurrent_games"] = 1
    cfg["runner"]["warmup_time_limit_seconds"] = 0  # keep sleeper-fixture games fast
    cfg["limits"]["time_limit_seconds"] = 5.0
    cfg["tournament"]["max_turns"] = 80  # keep games short; stock exhaustion ends them anyway
    return cfg


class TestSchedule(unittest.TestCase):
    def test_all_pairs_covered_auto(self):
        for n in (2, 3, 4, 5, 6, 7, 8):
            players = [f"p{i}" for i in range(n)]
            sched = schedule_round_robin(players, table_size=4, rounds="auto")
            covered = set()
            for rnd in sched:
                for table in rnd:
                    for pair in combinations(table, 2):
                        covered.add(frozenset(pair))
            all_pairs = {frozenset(p) for p in combinations(players, 2)}
            self.assertEqual(covered, all_pairs, f"n={n}")

    def test_table_sizes_and_explicit_rounds(self):
        sched = schedule_round_robin([f"p{i}" for i in range(6)], 4, rounds=2)
        self.assertEqual(len(sched), 2)
        for rnd in sched:
            for table in rnd:
                self.assertTrue(2 <= len(table) <= 4)

    def test_uneven_roster_uses_all_full_combinations(self):
        # 5 students at table size 4: every table full, each sits out once
        players = ["A", "B", "C", "D", "E"]
        sched = schedule_round_robin(players, table_size=4, rounds="auto")
        self.assertEqual(len(sched), 1)  # one pass covers every pair
        tables = sorted(tuple(sorted(t)) for t in sched[0])
        self.assertEqual(tables, [
            ("A", "B", "C", "D"), ("A", "B", "C", "E"), ("A", "B", "D", "E"),
            ("A", "C", "D", "E"), ("B", "C", "D", "E"),
        ])
        for t in sched[0]:
            self.assertEqual(len(t), 4)  # no partial tables, no bots

    def test_even_roster_rotates_full_tables(self):
        sched = schedule_round_robin([f"p{i}" for i in range(8)], 4, rounds="auto")
        for rnd in sched:
            self.assertEqual(len(rnd), 2)  # two full tables per round
            for t in rnd:
                self.assertEqual(len(t), 4)

    def test_games_per_round_repeats_each_table(self):
        sched = schedule_round_robin(["A", "B", "C", "D", "E"], 4, rounds=1,
                                     games_per_round=3)
        self.assertEqual(len(sched), 1)
        self.assertEqual(len(sched[0]), 15)  # 5 combinations x 3

    def test_games_per_round_interleaves_full_passes(self):
        # gpr=2: a full pass over all combinations, THEN the pass again —
        # not each table twice in a row — so game counts stay balanced
        import random
        players = ["A", "B", "C", "D", "E"]
        sched = schedule_round_robin(players, 4, rounds=1, games_per_round=2,
                                     rng=random.Random(3))
        tables = sched[0]
        self.assertEqual(len(tables), 10)
        first_pass = [tuple(t) for t in tables[:5]]
        second_pass = [tuple(t) for t in tables[5:]]
        self.assertEqual(first_pass, second_pass)  # same order, repeated
        self.assertEqual({tuple(sorted(t)) for t in tables[:5]},
                         {tuple(sorted(c)) for c in combinations(players, 4)})
        self.assertNotEqual(tables[0], tables[1])  # not blocked repeats

    def test_seeded_rng_shuffles_table_order(self):
        import random
        players = ["A", "B", "C", "D", "E"]
        all_combos = {tuple(sorted(c)) for c in combinations(players, 4)}
        s1 = schedule_round_robin(players, 4, "auto", 1, rng=random.Random(42))
        s2 = schedule_round_robin(players, 4, "auto", 1, rng=random.Random(42))
        s3 = schedule_round_robin(players, 4, "auto", 1, rng=random.Random(7))
        # same seed -> identical order; different seed -> different order
        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)
        # still all 5 full combinations, just reordered; first table isn't fixed
        self.assertEqual({tuple(sorted(t)) for t in s1[0]}, all_combos)
        self.assertEqual(len(s1[0]), 5)
        self.assertNotEqual(s1[0][0], ["A", "B", "C", "D"])
        # unseeded stays deterministic (lexicographic combinations)
        s0 = schedule_round_robin(players, 4, "auto", 1)
        self.assertEqual(s0[0][0], ["A", "B", "C", "D"])


class TestTournament(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name)

    def make_tournament(self, mode="per-turn"):
        cfg = make_test_config(self.tmp_path, mode)
        db = DB(cfg["paths"]["database"])
        self.addCleanup(db.close)
        return Tournament(cfg, db), db

    def test_full_game_two_bots_zero_sum_and_logged(self):
        t, db = self.make_tournament()
        db.add_student("a", "ta")
        db.add_student("b", "tb")
        sources = {
            "a": ("bot", random_legal_bot(random.Random(1))),
            "b": ("bot", greedy_bot(random.Random(2))),
        }
        res = t.play_game("g1", ["a", "b"], sources, round_no=1, table_no=0, seed=7)
        self.assertIsNotNone(res.winner)
        if res.end_reason == "emptied hand":
            self.assertEqual(sum(res.scores.values()), 0)  # zero-sum when someone goes out
        else:
            self.assertLessEqual(sum(res.scores.values()), 0)  # stock/turn-limit ending
        game_row = db.get_game("g1")
        self.assertEqual(game_row["winner"], res.winner)
        self.assertIsNotNone(game_row["finished_at"])
        self.assertGreater(len(db.turns("g1")), 0)
        standings = {r["student_id"]: r["total"] for r in db.standings()}
        self.assertEqual(standings, res.scores)

    def test_game_submission_per_turn(self):
        t, db = self.make_tournament("per-turn")
        sources = {
            "ex": ("submission", str(ROOT / "examples" / "python")),
            "b": ("bot", greedy_bot(random.Random(2))),
        }
        res = t.play_game("g2", ["ex", "b"], sources, round_no=1, table_no=0, seed=11)
        self.assertIsNotNone(res.winner)
        statuses = {row["status"] for row in db.turns("g2")}
        self.assertLessEqual(statuses, {"ok", "draw", "invalid", "error", "timeout"})

    def _bot_sources(self, names):
        return {n: ("bot", random_legal_bot(random.Random(hash(n) & 0xFFFF)))
                for n in names}

    def test_seating_and_start_player_shuffled_per_game(self):
        t, db = self.make_tournament()
        names = ["a", "b", "c", "d"]
        sources = self._bot_sources(names)
        starters, seatings = set(), set()
        for seed in range(1, 25):
            res = t.play_game(f"shuf-{seed}", names, sources,
                              round_no=1, table_no=0, seed=seed)
            self.assertEqual(sorted(res.players), names)  # same people, new order
            seatings.add(tuple(res.players))
            starters.add(res.players[0])
            # the first turn of the game belongs to the (shuffled) first seat
            first_turn = db.turns(res.game_id)[0]
            self.assertEqual(first_turn["player_id"], res.players[0])
        self.assertGreater(len(seatings), 1)
        self.assertGreater(len(starters), 1)  # starting player actually varies

    def test_seating_shuffle_can_be_disabled(self):
        cfg = make_test_config(self.tmp_path)
        cfg["tournament"]["shuffle_seating"] = False
        db = DB(cfg["paths"]["database"])
        self.addCleanup(db.close)
        t = Tournament(cfg, db)
        names = ["a", "b", "c", "d"]
        sources = self._bot_sources(names)
        for seed in (1, 2, 3):
            res = t.play_game(f"fix-{seed}", names, sources,
                              round_no=1, table_no=0, seed=seed)
            self.assertEqual(res.players, names)  # order preserved, first seat starts
            self.assertEqual(db.turns(res.game_id)[0]["player_id"], "a")

    def test_game_submission_persistent(self):
        t, db = self.make_tournament("persistent")
        t.cfg["runner"]["suspend_between_turns"] = True  # default; exercise explicitly
        sources = {
            "ex": ("submission", str(ROOT / "examples" / "persistent-python")),
            "b": ("bot", greedy_bot(random.Random(2))),
        }
        res = t.play_game("g3", ["ex", "b"], sources, round_no=1, table_no=0, seed=13)
        self.assertIsNotNone(res.winner)

    def test_game_submission_persistent_no_suspend(self):
        t, db = self.make_tournament("persistent")
        t.cfg["runner"]["suspend_between_turns"] = False
        sources = {
            "ex": ("submission", str(ROOT / "examples" / "persistent-python")),
            "b": ("bot", greedy_bot(random.Random(2))),
        }
        res = t.play_game("g3b", ["ex", "b"], sources, round_no=1, table_no=0, seed=13)
        self.assertIsNotNone(res.winner)

    def test_illegal_submission_forfeits_every_turn(self):
        t, db = self.make_tournament("per-turn")
        sources = {
            "bad": ("submission", str(FIXTURES / "illegal_move")),
            "b": ("bot", greedy_bot(random.Random(3))),
        }
        res = t.play_game("g4", ["bad", "b"], sources, round_no=1, table_no=0, seed=17)
        self.assertIsNotNone(res.winner)
        bad_turns = [row for row in db.turns("g4") if row["player_id"] == "bad"]
        self.assertGreater(len(bad_turns), 0)
        self.assertTrue(all(row["status"] == "invalid" for row in bad_turns))

    def test_timeout_submission(self):
        t, db = self.make_tournament("per-turn")
        t.limits.time_limit_seconds = 0.3
        sources = {
            "slow": ("submission", str(FIXTURES / "sleeper")),
            "b": ("bot", greedy_bot(random.Random(4))),
        }
        res = t.play_game("g5", ["slow", "b"], sources, round_no=1, table_no=0, seed=19)
        self.assertIsNotNone(res.winner)
        slow_turns = [row for row in db.turns("g5") if row["player_id"] == "slow"]
        self.assertGreater(len(slow_turns), 0)
        self.assertTrue(all(row["status"] == "timeout" for row in slow_turns))

    def test_run_round_lone_student_gets_bot(self):
        t, db = self.make_tournament("per-turn")
        results = t.run_round(1, {"solo": str(ROOT / "examples" / "python")})
        self.assertEqual(len(results), 1)
        self.assertEqual(len(results[0].players), 2)  # student + bot fill
        self.assertIn("solo", results[0].scores)

    def test_run_round_five_students_no_bots(self):
        t, db = self.make_tournament("per-turn")
        sources = {f"s{i}": str(ROOT / "examples" / "python") for i in range(5)}
        results = t.run_round(1, sources)
        self.assertEqual(len(results), 5)  # C(5,4) full tables, one game each
        for res in results:
            self.assertEqual(len(res.players), 4)
            self.assertFalse(any(p.startswith("bot-") for p in res.players))


if __name__ == "__main__":
    unittest.main()
