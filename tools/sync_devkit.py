#!/usr/bin/env python3
"""Refresh the vendored copies in devkit/ from the main repo.

The devkit/ folder is copied wholesale into the student-facing repo and must
be self-contained: students run plain `python3 devkit.py ...` with no installs
and no third-party packages. Run this after changing anything in rummikub/
or examples/python — tests/test_devkit_sync.py fails if devkit/ is stale.
"""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    src_pkg = ROOT / "rummikub"
    dst_pkg = ROOT / "devkit" / "rummikub"
    dst_pkg.mkdir(parents=True, exist_ok=True)
    for f in sorted(src_pkg.glob("*.py")):
        shutil.copy2(f, dst_pkg / f.name)
    for f in sorted(dst_pkg.glob("*.py")):  # drop stale vendored modules
        if not (src_pkg / f.name).exists():
            f.unlink()
    for name in ("run.sh", "player.py"):
        dst = ROOT / "devkit" / "myplayer" / name
        shutil.copy2(ROOT / "examples" / "python" / name, dst)
        if name == "run.sh":
            dst.chmod(0o755)  # keep it directly executable
    # a sample turn doc so `turn` works out of the box in the student repo
    shutil.copy2(ROOT / "examples" / "demo-input.json", ROOT / "devkit" / "demo-input.json")
    n = len(list(dst_pkg.glob("*.py")))
    print(f"synced {n} modules -> devkit/rummikub/ and refreshed devkit/myplayer/")


if __name__ == "__main__":
    main()
