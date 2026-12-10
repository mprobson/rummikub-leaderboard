#!/usr/bin/env python3
"""Entry point so `python devkit.py <command>` works without installing.

The installed console script is `rummikub-dev` (same thing).
"""
from rummikub.devkit import main

if __name__ == "__main__":
    raise SystemExit(main())
