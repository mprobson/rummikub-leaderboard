# Rummikub Leaderboard

Course tournament system for 263 CSC: students implement one Rummikub player
as a command-line program (a zip with a `run.sh` entrypoint, or a single `.py`
file), the backend runs round-robin games under configurable per-turn time and
core limits, and a web app shows the leaderboard, accepts submissions, and
replays games.

- [PLANNING.md](PLANNING.md) — architecture and decisions log
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — student-facing interface spec

## Setup (reproducible via uv)

Requires [uv](https://docs.astral.sh/uv/). Dependencies are pinned in `uv.lock`.

```bash
uv sync        # creates .venv and installs the locked dependencies
uv run pytest  # run the test suite
```

The engine and protocol tests are stdlib-only, so they also run without any
environment:

```bash
python3 -m unittest discover -s tests -t .
```

To export a pip-compatible requirements file (e.g. for a course server):

```bash
uv export --format requirements-txt --no-hashes -o requirements.txt
```

## Configuration

Every tunable — per-turn `time_limit_seconds` (default 1.0), `max_cores`
(default 2), tournament format and counts, scoring, web settings — lives in
[`config.yaml`](config.yaml).

## Layout

```
├── PLANNING.md          architecture + decisions log
├── config.yaml          all tunables
├── pyproject.toml       uv project (canonical dependency source)
├── uv.lock              pinned dependencies
├── rummikub/            engine, protocol, runner, tournament, db
├── web/                 FastAPI app, templates, static
├── docs/PROTOCOL.md     student-facing protocol spec
├── tests/               unittest suite (pytest-compatible)
├── submissions/         uploaded student code (gitignored)
└── data/                leaderboard.db (gitignored)
```
