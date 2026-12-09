import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from rummikub.engine import Game, GameConfig, check_move
from rummikub.protocol import (
    STATUS_DRAW,
    STATUS_ERROR,
    STATUS_INVALID,
    STATUS_OK,
    STATUS_TIMEOUT,
)
from rummikub.runner import SubmissionRunner
from rummikub.sandbox import Limits

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
FIXTURES = ROOT / "tests" / "fixtures"
RULES = {"initial_meld_minimum": 30}


def make_limits(**kw):
    base = dict(time_limit_seconds=5.0, max_cores=8, max_memory_mb=512,
                max_output_bytes=65536, max_processes=64)
    base.update(kw)
    return Limits(**base)


class RunnerBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = Game(["alice", "bob"], GameConfig(seed=3))

    def make_runner(self, mode, path, warmup=0.0, **lim_kw):
        return SubmissionRunner("alice", str(path), mode=mode, limits=make_limits(**lim_kw),
                                rules=RULES, scratch_root=self.tmp.name,
                                warmup_time_limit_seconds=warmup)


class TestPerTurnMode(RunnerBase):
    def test_example_python_ok_or_draw_and_legal(self):
        r = self.make_runner("per-turn", EXAMPLES / "python")
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        out = r.take_turn(self.game, "g1")
        self.assertIn(out.status, (STATUS_OK, STATUS_DRAW))
        if out.status == STATUS_OK:
            ok, reason, _ = check_move(self.game.board, self.game.hands["alice"],
                                       out.board, out.hand, has_melded=False)
            self.assertTrue(ok, reason)
        r.end_game(game_id="g1", winner=None, scores={})

    def test_garbage_output_is_error(self):
        r = self.make_runner("per-turn", FIXTURES / "garbage")
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        out = r.take_turn(self.game, "g1")
        self.assertEqual(out.status, STATUS_ERROR)
        r.end_game(game_id="g1", winner=None, scores={})

    def test_illegal_move_is_invalid(self):
        r = self.make_runner("per-turn", FIXTURES / "illegal_move")
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        out = r.take_turn(self.game, "g1")
        self.assertEqual(out.status, STATUS_INVALID)
        self.assertTrue(out.reason)
        r.end_game(game_id="g1", winner=None, scores={})

    def test_sleeper_times_out(self):
        r = self.make_runner("per-turn", FIXTURES / "sleeper", time_limit_seconds=0.3)
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        out = r.take_turn(self.game, "g1")
        self.assertEqual(out.status, STATUS_TIMEOUT)
        self.assertLess(out.elapsed_ms, 5000)
        r.end_game(game_id="g1", winner=None, scores={})

    def test_noop_move_counts_as_draw_not_ok(self):
        r = self.make_runner("per-turn", FIXTURES / "noop")
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        hand_before = len(self.game.hands["alice"])
        out = r.take_turn(self.game, "g1")
        self.assertEqual(out.status, STATUS_DRAW)  # not STATUS_OK: a no-op is a draw
        self.assertIn("pass", out.reason)
        # and the tournament applies a real draw: hand grows by one stock tile
        self.game.draw("alice")
        self.assertEqual(len(self.game.hands["alice"]), hand_before + 1)
        r.end_game(game_id="g1", winner=None, scores={})


class TestWarmup(RunnerBase):
    """A submission whose first invocation per game pays a one-time build must
    not burn the per-turn limit: the pre-game warm-up absorbs it."""

    def test_warmup_absorbs_one_time_build(self):
        r = self.make_runner("per-turn", FIXTURES / "slowbuild",
                             time_limit_seconds=1.0, warmup=5.0)
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        self.assertIsNotNone(r.warmup_result)
        self.assertFalse(r.warmup_result.timed_out)
        out = r.take_turn(self.game, "g1")
        self.assertEqual(out.status, STATUS_DRAW)
        self.assertLess(out.elapsed_ms, 1000)  # cache hit: no rebuild on turn 1
        r.end_game(game_id="g1", winner=None, scores={})

    def test_without_warmup_build_times_out_every_turn(self):
        r = self.make_runner("per-turn", FIXTURES / "slowbuild",
                             time_limit_seconds=1.0, warmup=0.0)
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        self.assertIsNone(r.warmup_result)
        for _ in range(2):
            out = r.take_turn(self.game, "g1")
            self.assertEqual(out.status, STATUS_TIMEOUT)  # killed mid-build, no cache
        r.end_game(game_id="g1", winner=None, scores={})


class TestPersistentMode(RunnerBase):
    def test_example_persistent_handshake_and_turns(self):
        r = self.make_runner("persistent", EXAMPLES / "persistent-python")
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        self.assertIsNotNone(r._proc)  # init -> ready handshake succeeded
        proc = r._proc
        for _ in range(3):
            out = r.take_turn(self.game, "g1")
            self.assertIn(out.status, (STATUS_OK, STATUS_DRAW))
            if out.status == STATUS_OK:
                ok, reason, _ = check_move(self.game.board, self.game.hands["alice"],
                                           out.board, out.hand, has_melded=False)
                self.assertTrue(ok, reason)
            self.assertIs(r._proc, proc)  # same process persists across turns
        r.end_game(game_id="g1", winner="alice", scores={"alice": 1})
        self.assertIsNone(r._proc)
        self.assertFalse(proc.alive)

    def test_persistent_timeout_kills_and_respawns(self):
        r = self.make_runner("persistent", FIXTURES / "persistent_sleeper", time_limit_seconds=0.3)
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        self.assertIsNotNone(r._proc)
        out1 = r.take_turn(self.game, "g1")
        self.assertEqual(out1.status, STATUS_TIMEOUT)
        self.assertIsNone(r._proc)  # killed after timeout
        out2 = r.take_turn(self.game, "g1")  # respawned, answers init, sleeps on turn again
        self.assertEqual(out2.status, STATUS_TIMEOUT)
        r.end_game(game_id="g1", winner=None, scores={})

    def test_persistent_garbage_is_error(self):
        r = self.make_runner("persistent", FIXTURES / "persistent_garbage")
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        self.assertIsNone(r._proc)  # no valid ready reply
        out = r.take_turn(self.game, "g1")
        self.assertEqual(out.status, STATUS_ERROR)
        r.end_game(game_id="g1", winner=None, scores={})


def proc_state(pid: int) -> str:
    """ps state of a pid; 'T' means stopped (works on macOS and Linux)."""
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                         capture_output=True, text=True)
    return out.stdout.strip()


class TestSuspendResume(RunnerBase):
    def test_suspend_actually_stops_persistent_process(self):
        r = self.make_runner("persistent", FIXTURES / "persistent_spinner",
                             time_limit_seconds=0.3)
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        self.assertIsNotNone(r._proc)
        pid = r._proc.proc.pid
        r.suspend()
        time.sleep(0.3)
        self.assertIn("T", proc_state(pid))  # stopped
        r.resume()
        time.sleep(0.3)
        self.assertNotIn("T", proc_state(pid))  # running again
        # a turn makes the spinner burn CPU; the runner must still kill it at the limit
        out = r.take_turn(self.game, "g1")
        self.assertEqual(out.status, STATUS_TIMEOUT)
        self.assertLess(out.elapsed_ms, 5000)
        r.end_game(game_id="g1", winner=None, scores={})

    def test_suspend_is_noop_in_per_turn_mode(self):
        r = self.make_runner("per-turn", EXAMPLES / "python")
        r.begin_game(game_id="g1", players=self.game.players_view(), seed=3)
        r.suspend()  # must not raise or affect anything
        r.resume()
        r.end_game(game_id="g1", winner=None, scores={})


if __name__ == "__main__":
    unittest.main()
