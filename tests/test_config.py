import os
import tempfile
import unittest
from pathlib import Path

from rummikub.config import load_config

ROOT = Path(__file__).resolve().parent.parent


class TestConfig(unittest.TestCase):
    def test_repo_config_loads_with_expected_tunables(self):
        cfg = load_config(str(ROOT / "config.yaml"))
        self.assertEqual(cfg["limits"]["time_limit_seconds"], 1.0)
        self.assertEqual(cfg["limits"]["max_cores"], 2)
        self.assertEqual(cfg["runner"]["mode"], "per-turn")
        self.assertEqual(cfg["tournament"]["format"], "round-robin")

    def test_admin_token_env_override(self):
        os.environ["ADMIN_TOKEN"] = "env-token-123"
        try:
            cfg = load_config(str(ROOT / "config.yaml"))
            self.assertEqual(cfg["web"]["admin_token"], "env-token-123")
        finally:
            del os.environ["ADMIN_TOKEN"]

    def test_invalid_runner_mode_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.yaml"
            p.write_text('runner:\n  mode: "bogus"\n')
            with self.assertRaises(ValueError):
                load_config(str(p))


if __name__ == "__main__":
    unittest.main()
