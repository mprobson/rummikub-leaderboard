import contextlib
import io
import json
import os
import re
import unittest
from pathlib import Path

from rummikub import devkit
from rummikub.sandbox import Limits

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = str(ROOT / "examples" / "python")
GARBAGE = str(ROOT / "tests" / "fixtures" / "garbage")
RULES = {"initial_meld_minimum": 30}
LIMITS = Limits.from_config({})  # defaults: 1.0s/turn


def write_cfg(tmp: Path, max_turns: int = 2000) -> str:
    cfg = tmp / "config.yaml"
    cfg.write_text(f"tournament:\n  max_turns: {max_turns}\n")
    return str(cfg)


class GenerateProbeGamesTest(unittest.TestCase):
    def test_generates_n_distinct_nonfinal_states_with_you_to_move(self):
        games = devkit.generate_probe_games(8, seed=42, rules=RULES,
                                            limits_dict=LIMITS.as_dict())
        self.assertEqual(len(games), 8)
        for g in games:
            self.assertFalse(g.over)
            self.assertEqual(g.current_player, "you")
            self.assertIn("you", g.players)
        # states are actually distinct (different hands/boards across probes)
        states = {(tuple(sorted(g.hands["you"])), tuple(map(tuple, g.board)))
                  for g in games}
        self.assertGreater(len(states), 1)

    def test_probes_cover_pre_and_post_meld(self):
        games = devkit.generate_probe_games(30, seed=3, rules=RULES,
                                            limits_dict=LIMITS.as_dict())
        melded = [("you" in g.melded) for g in games]
        self.assertIn(True, melded)
        self.assertIn(False, melded)


class SelftestCommandTest(unittest.TestCase):
    def test_example_player_passes(self):
        rc = devkit.main(["selftest", EXAMPLE, "-n", "4", "--seed", "1"])
        self.assertEqual(rc, 0)

    def test_garbage_player_fails(self):
        rc = devkit.main(["selftest", GARBAGE, "-n", "2", "--seed", "1"])
        self.assertEqual(rc, 1)


class TurnCommandTest(unittest.TestCase):
    def test_turn_reads_stdin_doc(self):
        doc = (ROOT / "examples" / "demo-input.json").read_text()
        old_stdin = devkit.sys.stdin
        devkit.sys.stdin = io.StringIO(doc)
        try:
            rc = devkit.main(["turn", EXAMPLE])
        finally:
            devkit.sys.stdin = old_stdin
        # demo-input.json + example player => a valid reply (ok or draw)
        self.assertEqual(rc, 0)


class PlayCommandTest(unittest.TestCase):
    def test_play_two_games(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cfg = write_cfg(Path(tmp), max_turns=30)  # keep the test fast
            rc = devkit.main(["--config", cfg, "play", EXAMPLE, "-g", "2", "--seed", "5"])
        self.assertEqual(rc, 0)


class RandomSeedDefaultTest(unittest.TestCase):
    def test_omitted_seed_is_generated_and_printed_for_replay(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = devkit.main(["selftest", EXAMPLE, "-n", "2"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        m = re.search(r"seed=(\d+)", out)
        self.assertIsNotNone(m)
        self.assertIn(f"--seed {m.group(1)}", out)

    def test_explicit_seed_is_used_verbatim(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = devkit.main(["selftest", EXAMPLE, "-n", "2", "--seed", "123"])
        self.assertEqual(rc, 0)
        self.assertIn("seed=123", buf.getvalue())


class HelpTest(unittest.TestCase):
    def test_help_lists_subcommands_and_examples(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
            devkit.main(["--help"])
        self.assertEqual(cm.exception.code, 0)
        out = buf.getvalue()
        for cmd in ("turn", "selftest", "play"):
            self.assertIn(cmd, out)
        self.assertIn("examples:", out)

    def test_play_help_documents_player_seed_bots_verbose(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
            devkit.main(["play", "--help"])
        self.assertEqual(cm.exception.code, 0)
        out = buf.getvalue()
        for needle in ("player", "--seed", "--bots", "-v", "--verbose"):
            self.assertIn(needle, out)


class BotsOptionTest(unittest.TestCase):
    def test_explicit_bot_mix_is_cycled_to_fill_table(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cfg = write_cfg(Path(tmp), max_turns=30)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = devkit.main(["--config", cfg, "play", EXAMPLE, "-g", "1",
                                  "--seed", "3", "--bots", "greedy,random-legal"])
        self.assertEqual(rc, 0)
        self.assertIn("bots=['greedy', 'random-legal', 'greedy']", buf.getvalue())

    def test_invalid_bot_name_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                devkit.main(["play", EXAMPLE, "--bots", "chess"])
        self.assertEqual(cm.exception.code, 2)


class PlayerDirHandlingTest(unittest.TestCase):
    def test_missing_runsh_exits_2_with_clear_error(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                rc = devkit.main(["selftest", tmp, "-n", "1"])
        self.assertEqual(rc, 2)
        self.assertIn("run.sh", buf.getvalue())
        self.assertIn("myplayer", buf.getvalue())

    def test_default_player_prefers_myplayer(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "myplayer"))
            open(os.path.join(tmp, "myplayer", "run.sh"), "w").close()
            old = os.getcwd()
            os.chdir(tmp)
            try:
                self.assertEqual(devkit._default_player(), "myplayer")
            finally:
                os.chdir(old)
            os.remove(os.path.join(tmp, "myplayer", "run.sh"))
            old = os.getcwd()
            os.chdir(tmp)
            try:
                self.assertEqual(devkit._default_player(), ".")
            finally:
                os.chdir(old)

    def test_turn_empty_stdin_exits_2(self):
        old_stdin = devkit.sys.stdin
        devkit.sys.stdin = io.StringIO("")
        try:
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                rc = devkit.main(["turn", EXAMPLE])
        finally:
            devkit.sys.stdin = old_stdin
        self.assertEqual(rc, 2)
        self.assertIn("empty stdin", buf.getvalue())

    def test_turn_bad_json_stdin_exits_2(self):
        old_stdin = devkit.sys.stdin
        devkit.sys.stdin = io.StringIO("not json {")
        try:
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                rc = devkit.main(["turn", EXAMPLE])
        finally:
            devkit.sys.stdin = old_stdin
        self.assertEqual(rc, 2)
        self.assertIn("not valid JSON", buf.getvalue())


class MissingConfigTest(unittest.TestCase):
    def test_load_config_tolerates_missing_file(self):
        cfg = devkit.load_config("/nonexistent/config.yaml")
        self.assertEqual(cfg["limits"]["time_limit_seconds"], 1.0)
        self.assertEqual(cfg["tournament"]["initial_meld_minimum"], 30)


if __name__ == "__main__":
    unittest.main()
