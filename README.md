# Rummikub Leaderboard

Course tournament system for 263 CSC: students implement one Rummikub player
as a command-line program (a zip with a `run.sh` entrypoint, or a single `.py`
file), the backend runs round-robin games under configurable per-turn time and
core limits, and a web app shows the leaderboard, accepts submissions, and
replays games.

- [PLANNING.md](PLANNING.md) — architecture and decisions log
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — student-facing interface spec
- [docs/STUDENTS.md](docs/STUDENTS.md) — student quick start
- [deploy/](deploy/) — systemd unit + nginx snippet for the Linux server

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

## Running the web app

```bash
uv run uvicorn web.app:app --host 0.0.0.0 --port 8000
```

Students log in with name + instructor-issued token, submit code, and watch the
leaderboard and game replays. The instructor runs rounds from the Admin page,
plus one-off full round-robin **tournaments** (public results under
`/tournaments`, games count toward the leaderboard; also `cli tournament`).
See [deploy/README.md](deploy/README.md) for production deployment. For CLI-only
use (no web), `uv run python -m rummikub.cli --help` (add-student, submit,
run-round, standings, games, show-game, demo).

## Configuration

Every tunable — per-turn `time_limit_seconds` (default 1.0), `max_cores`
(default 8), tournament format and counts, scoring, web settings — lives in
[`config.yaml`](config.yaml).

## Layout

```
├── PLANNING.md          architecture + decisions log + release/changelog process (§13)
├── CHANGELOG.md         release history (Keep a Changelog format; update [Unreleased] with every change)
├── config.yaml          all tunables
├── pyproject.toml       uv project (canonical dependency source)
├── uv.lock              pinned dependencies
├── rummikub/            engine, protocol, runner, tournament, db
├── web/                 FastAPI app, templates, static
├── docs/                PROTOCOL.md (student spec), RULES.md, STUDENTS.md
├── devkit/              self-contained local dev kit for students (copy into the student repo)
├── tests/               unittest suite (pytest-compatible)
├── submissions/         uploaded student code (gitignored)
└── data/                leaderboard.db (gitignored)
```

## Licenses

This project's own code is under the **BSD 2-Clause License** — see
[LICENSE](LICENSE). Copyright (c) 2026 Michael Robson.

Third-party components:

- `examples/c/vendor/cJSON` — MIT (Dave Gamble and cJSON contributors)
- `examples/cpp/vendor/nlohmann/json` — MIT (Niels Lohmann)
- Runtime dependencies (installed via `uv sync`) are all permissive
  (MIT / BSD-2 / BSD-3 / Apache-2.0); each package's license ships in its
  `dist-info` under `.venv/`.

Student submissions remain the property of their authors.
