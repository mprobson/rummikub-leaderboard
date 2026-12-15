"""Load config.yaml (all tunables) with environment overrides."""
from __future__ import annotations

import os

DEFAULTS = {
    "limits": {
        "time_limit_seconds": 1.0,
        "max_cores": 8,
        "max_memory_mb": 512,
        "max_output_bytes": 65536,
        "max_processes": 64,
    },
    "submission": {"entrypoint": ["bash", "run.sh"], "auto_wrap_single_python_file": True},
    "runner": {"mode": "per-turn", "max_concurrent_games": 1, "suspend_between_turns": True},
    "tournament": {
        "format": "round-robin",
        "table_size": 4,
        "games_per_round": 1,
        "rounds": 1,
        "fill_empty_seats_with": "bot",
        "bot_difficulty": "random-legal",
        "scoring": "winner_takes_pot",
        "invalid_move_penalty_tiles": 1,
        "initial_meld_minimum": 30,
        "max_turns": 2000,
        # defaults for admin one-off tournaments (full round-robin events);
        # the admin form / `cli tournament` can override per run
        "one_off": {"games_per_round": 3, "table_size": 4, "seed": None},
    },
    "web": {"host": "0.0.0.0", "port": 8000, "admin_token": "change-me"},
    "paths": {"submissions_dir": "submissions", "database": "data/leaderboard.db", "scratch_dir": "data/scratch"},
}


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str = "config.yaml") -> dict:
    """Load config.yaml over the defaults; a missing file means pure defaults
    (used by the student dev kit, which ships no config.yaml)."""
    import copy
    file_cfg = {}
    if path and os.path.exists(path):
        # imported lazily so the student dev kit (plain python3, no deps)
        # works with no config.yaml and no PyYAML installed
        try:
            import yaml
        except ModuleNotFoundError as e:
            raise RuntimeError(
                f"{path} exists but PyYAML is not installed (pip install pyyaml)") from e
        with open(path) as f:
            file_cfg = yaml.safe_load(f) or {}
    cfg = _merge(copy.deepcopy(DEFAULTS), file_cfg)
    admin_token = os.environ.get("ADMIN_TOKEN")
    if admin_token:
        cfg["web"]["admin_token"] = admin_token
    mode = cfg["runner"].get("mode", "per-turn")
    if mode not in ("per-turn", "persistent"):
        raise ValueError(f"runner.mode must be 'per-turn' or 'persistent', got {mode!r}")
    return cfg
