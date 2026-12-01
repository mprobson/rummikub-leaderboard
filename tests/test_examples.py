"""End-to-end tests: run each starter player in examples/ against a real turn
input and verify its output is protocol-valid and engine-legal."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from rummikub.engine import Game, GameConfig, check_move
from rummikub.protocol import STATUS_DRAW, STATUS_OK, build_turn_input, parse_player_output

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def sample_input(seed):
    g = Game(["alice", "bob"], GameConfig(seed=seed))
    text = build_turn_input(
        game_id="test",
        turn=g.turn_no,
        player_id="alice",
        you_melded=False,
        board=g.board,
        hand=g.hands["alice"],
        players=g.players_view(),
        rules={"initial_meld_minimum": g.config.initial_meld_min},
        limits={"time_limit_seconds": 1.0, "max_cores": 2},
    )
    return text, g


def run_example(lang_dir: Path, stdin_text: str, cache_dir: str, timeout=120):
    env = dict(os.environ)
    env["TMPDIR"] = cache_dir  # the engine-provided writable scratch dir
    return subprocess.run(
        ["bash", "run.sh"],
        input=stdin_text.encode(),
        capture_output=True,
        cwd=lang_dir,
        env=env,
        timeout=timeout,
    )


class TestExamples(unittest.TestCase):
    def check_language(self, lang, compiler=None, seeds=(1, 2, 3)):
        if compiler and not shutil.which(compiler):
            self.skipTest(f"{compiler} not available on this machine")
        lang_dir = EXAMPLES / lang
        with tempfile.TemporaryDirectory() as cache:
            for seed in seeds:
                text, g = sample_input(seed)
                proc = run_example(lang_dir, text, cache)
                self.assertEqual(
                    proc.returncode, 0, f"{lang} seed {seed} stderr: {proc.stderr.decode()}"
                )
                status, board, hand = parse_player_output(proc.stdout.decode())
                if status == STATUS_DRAW:
                    continue
                ok, reason, _ = check_move(
                    g.board, g.hands["alice"], board, hand, has_melded=False
                )
                self.assertTrue(ok, f"{lang} seed {seed}: illegal move: {reason}")

    def test_python_example(self):
        self.check_language("python")

    def test_c_example(self):
        self.check_language("c", compiler="cc", seeds=(1, 2))

    def test_cpp_example(self):
        self.check_language("cpp", compiler="c++", seeds=(1, 2))


class TestDemoInput(unittest.TestCase):
    """The shipped examples/demo-input.json must make every starter play a legal move."""

    def test_demo_input_produces_legal_move_in_every_example(self):
        demo_text = (EXAMPLES / "demo-input.json").read_text()
        demo = json.loads(demo_text)
        for lang, compiler in (("python", None), ("c", "cc"), ("cpp", "c++"),
                               ("persistent-python", None)):
            if compiler and not shutil.which(compiler):
                continue
            with self.subTest(lang=lang):
                with tempfile.TemporaryDirectory() as cache:
                    if lang == "persistent-python":
                        # persistent protocol: wrap the input as an NDJSON exchange
                        stdin = (json.dumps({"type": "init", "player_id": "me", "game_id": "demo",
                                             "players": [], "rules": demo["rules"],
                                             "limits": demo["limits"]}) + "\n"
                                 + json.dumps({"type": "turn", **demo}) + "\n"
                                 + json.dumps({"type": "game_over", "game_id": "demo",
                                                "winner": "me", "scores": {}}) + "\n")
                        proc = run_example(EXAMPLES / lang, stdin, cache)
                        lines = [l for l in proc.stdout.decode().splitlines() if l.strip()]
                        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
                        from rummikub.protocol import MSG_MOVE, parse_reply
                        kind, payload = parse_reply(lines[1])  # lines[0] is ready
                        self.assertEqual(kind, MSG_MOVE)
                        board, hand = payload
                    else:
                        proc = run_example(EXAMPLES / lang, demo_text, cache)
                        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
                        status, board, hand = parse_player_output(proc.stdout.decode())
                        self.assertEqual(status, STATUS_OK,
                                         f"{lang} did not play: {proc.stdout[:200]}")
                    ok, reason, _ = check_move(demo["board"], demo["hand"], board, hand,
                                               has_melded=demo["you_melded"])
                    self.assertTrue(ok, f"{lang}: {reason}")


if __name__ == "__main__":
    unittest.main()
