"""The devkit/ folder is copied wholesale into the student repo and must be
self-contained and in sync with the main repo. Run tools/sync_devkit.py after
changing rummikub/ or examples/python — these tests fail if devkit/ is stale.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class DevkitSyncTest(unittest.TestCase):
    def test_vendored_engine_matches_main_package(self):
        src = ROOT / "rummikub"
        dst = ROOT / "devkit" / "rummikub"
        for f in sorted(src.glob("*.py")):
            vendored = dst / f.name
            self.assertTrue(vendored.exists(),
                            f"missing vendored copy of {f.name}; run tools/sync_devkit.py")
            self.assertEqual(f.read_text(), vendored.read_text(),
                             f"stale vendored copy of {f.name}; run tools/sync_devkit.py")
        extra = {f.name for f in dst.glob("*.py")} - {f.name for f in src.glob("*.py")}
        self.assertEqual(extra, set(), f"stale vendored modules: {extra}")

    def test_myplayer_matches_example_python(self):
        for name in ("run.sh", "player.py"):
            self.assertEqual((ROOT / "examples" / "python" / name).read_bytes(),
                             (ROOT / "devkit" / "myplayer" / name).read_bytes(),
                             f"devkit/myplayer/{name} is stale; run tools/sync_devkit.py")

    def test_demo_input_matches_example(self):
        self.assertEqual((ROOT / "examples" / "demo-input.json").read_bytes(),
                         (ROOT / "devkit" / "demo-input.json").read_bytes(),
                         "devkit/demo-input.json is stale; run tools/sync_devkit.py")


if __name__ == "__main__":
    unittest.main()
