# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **Scheduling fills tables with students, never bots** (bots remain only for
  practice games or a lone student's table). When the roster doesn't divide
  evenly by `table_size`, each round is now every full-table combination —
  5 students at table size 4 play ABCD, ABCE, ABDE, ACDE, BCDE — instead of
  circle-method chunks with a bot-padded leftover table. Even rosters still use
  circle rotation with full tables. `rounds="auto"` still guarantees every pair
  meets; `games_per_round` repeats each table per round (the one-off
  tournament repeats each set `one_off.games_per_round` times). Default
  `runner.max_concurrent_games` is now 1 (one game at a time, so parallel
  games can't interfere with each other's timing). Table order within a
  round is now shuffled by the seed (the config `seed` for rounds, the
  recorded event seed for tournaments), so the first game is not always the
  first-listed players; the same seed reproduces the same order.
  `games_per_round` now repeats the whole round interleaved (full pass, then
  the pass again — ABDE, CBAD, DBAE, DABC, ABDE, ... rather than ABDE, ABDE,
  CBAD, ...) so players' game counts stay balanced as a round progresses.

### Fixed

- Game lists (`/`, `/games`) were ordered oldest-first, so the leaderboard's
  recent-games panel showed the 25 *oldest* games in chronological order.
  `DB.games()` now returns newest first (`started_at DESC, rowid DESC`).

### Added

- Visual winner flair on the finished tournament page (`/tournaments/<id>`):
  the winner's standings row is bolded and shows a medal next to their name.
  The live page now auto-refreshes every 1 s while a tournament runs.
- Tournament event standings (`/tournaments/<id>`) gained a **Wins** column
  (last, after Games) and now list every player in the event even before
  their games finish — the roster is stored on the event row at start, so
  e.g. the student sitting out game 1 still appears. Players with no finished
  games show `—` instead of 0 (clearer that they haven't played, not that they
  scored zero). The `/tournaments` list only names a winner once the event
  is done.
- Tournament pages: "Started" now renders a human-readable timestamp
  (`YYYY-MM-DD HH:MM:SS`) instead of a raw epoch; the "Winner-takes-pot
  within this event" caption was removed from `/tournaments/<id>`. Students
  without an active submission are excluded from events (the roster comes
  from `students_with_active_submissions`) — now covered by a test.
- `PLANNING.md` §15: plan for a future `docs/ADMIN.md` (install/deploy,
  config.yaml reference, admin workflows incl. rounds vs one-off tournaments,
  security/fairness, troubleshooting, maintenance). Not implemented yet.

- **One-off tournaments** (admin + CLI): `POST /admin/tournaments/run` (admin
  page form; blanks use the new `tournament.one_off` config defaults —
  `games_per_round: 3`, `table_size: 4`, `seed: null`) starts a full
  round-robin event (everyone plays everyone) in a background job and
  redirects to its **live results page** `/tournaments/<id>` (auto-refreshes
  while running; shows progress, per-game results with replays, and the event
  standings). Public `/tournaments` lists all past events with their winner.
  `cli tournament [--label L] [-g N] [--table-size N] [--seed S] [-v]` does
  the same from the shell. Events live in a new `tournaments` table; their
  games are tagged via `games.tournament_id` (id namespace `t<id>-g<n>`, badge
  in `/games`, filterable with `?tournament=N`) and are **not** practice
  games, so they count toward the main leaderboard standings. A null seed
  becomes a fresh random seed recorded on the event for replay. DB
  auto-migrates old databases (new table + column). Student-facing docs:
  `docs/STUDENTS.md` §4 mentions the Tournaments page; `config.yaml` documents
  the `one_off` section inline.

### Changed

- Dev kit UX: the `player` argument now defaults to `myplayer/` when present
  (so bare `python3 devkit.py selftest` works from the devkit folder), and a
  missing `run.sh` in the player dir exits 2 with a clear message instead of
  failing every turn with "not valid JSON". `turn` detects empty/invalid
  stdin and says so. `demo-input.json` now ships in `devkit/` (synced from
  `examples/`) so `python3 devkit.py turn myplayer < demo-input.json` works
  out of the box in the student repo.

### Added

- `tools/backfill_history.py`: one-time backfill that commits old submissions
  (stored before the git-history feature, `git_commit = NULL`) from their
  staged dirs under `submissions/<sid>/<id>/` into `repos/<name>.git` with the
  original upload timestamps, then records the sha — idempotent, `--dry-run`
  supported. `gitstore.commit_tree` gained a `when=` parameter for this;
  `DB.set_git_commit` added. Run on the server: `uv run python tools/backfill_history.py`.

### Fixed

- `gitstore.commit_tree`: a *relative* `src_dir` was used as both subprocess
  cwd and `--work-tree`, so the work-tree resolved twice and `git add` staged
  nothing — every backfilled commit got an **empty tree** (same class of bug
  as the earlier relative-`repos_dir` fix). `src_dir` is now made absolute,
  `git add`'s return code is checked, and a commit whose tree is the empty
  tree while the source dir is non-empty is refused. Regression test uses
  relative config paths. `tools/backfill_history.py` also puts the repo root
  first on `sys.path` so it never imports a stale installed `rummikub`.
- Submission git-history failures were silently swallowed
  (`except Exception: sha = None`), so a server with a broken git setup ends
  up with submissions but no `git_commit` and an empty history UI. Now logged
  as a warning with traceback per failed upload, plus a startup warning in
  the web app when `git` is missing from PATH or `repos/` is not creatable.
  `deploy/README.md` step 4 now creates `repos/` and documents the git /
  `safe.directory` requirements and the backfill command.

## [0.10.0] - 2026-12-10

### Added

- Student **dev kit** for local development without submitting:
  `rummikub/devkit.py` (`python -m rummikub.devkit` / `rummikub-dev`) with
  three commands — `turn` (run one turn doc from stdin and print the
  verdict), `selftest -n N` (generate N random valid board states and play
  each, exit non-zero on any invalid/timeout/error), and `play -g N`
  (full local games against a random mix of `random-legal`/`greedy` bots,
  no cap on N). Uses the standard 1 s/turn limit (wall-clock kill everywhere,
  core cap via cgroups on Linux) and the same pre-game warm-up, so compiled
  players pay their build once per run. Packaged as a self-contained
  `devkit/` folder (own `pyproject.toml` pulling the engine from the main
  repo's git URL, `myplayer/` starter, README) to copy into the student-facing
  repo; the main repo is now pip-installable (`[build-system]`, wheel ships
  only the `rummikub` package). `load_config()` tolerates a missing
  config.yaml (defaults) so the dev kit needs no config. Documented in
  `docs/STUDENTS.md` §2; tests in `tests/test_devkit.py`.
- Dev kit `--seed` now defaults to a random time-based seed when omitted,
  printed in the header and summary (`seed=... (re-run with --seed ... to
  reproduce)`) so students can replay any run exactly; an explicit `--seed`
  is still used verbatim.
- Dev kit is now **zero-install**: the engine is vendored into
  `devkit/rummikub/` (refreshed by `tools/sync_devkit.py`, enforced by
  `tests/test_devkit_sync.py`) so students run plain
  `python3 devkit.py selftest myplayer -n 20` with no uv/pip and no
  third-party packages. `config.py` imports PyYAML lazily (only when a
  `config.yaml` actually exists), making the vendored engine pure-stdlib;
  `devkit/pyproject.toml` no longer depends on the main repo's git URL.
- Dev kit UX polish: `play` gained `--bots LIST` (e.g. `--bots
  greedy,random-legal,greedy`, cycled to fill the table; default stays a
  random mix per game); `--help` on the top level and each subcommand now
  lists the subcommands/options with examples and explains the player-dir
  argument, `--seed` replay, `--bots`, and `-v` (print every turn).
  `devkit/README.md` has an options table and moved the uv/config.yaml
  details into an advanced `<details>` drop-down at the end.
- Documented the release & changelog process in `PLANNING.md` (§13): every
  change updates `[Unreleased]` in this file on its feature branch; releases
  are cut by moving `[Unreleased]` into a new dated version section and
  tagging `vX.Y.Z` (rebase + `--ff-only`, linear history).

### Changed

- Forfeit semantics made exactly equivalent to a draw when
  `invalid_move_penalty_tiles: 1` (the default): the stock-exhaustion check
  now happens per penalty tile, matching `draw()`. A timeout/invalid/error
  turn costs precisely one drawn tile — the penalty is *not* added on top of
  a normal draw (it never was; the forfeit replaces the draw). `config.yaml`
  and the student docs now state this explicitly.
- A no-op move (returning the board and hand unchanged) is now classified as a
  **draw** instead of an OK pass, matching `PROTOCOL.md`/`RULES.md`. This also
  closes the only unbounded-game loophole, so `tournament.max_turns` remains
  purely a safety cap.
- `PLANNING.md` §14: proposal for submission history via per-student git repos
  (phase 1: mirror uploads + history/diff UI; phase 2: `git push` to `main`
  over HTTPS with existing tokens; phase 3: SSH keys).
- **Submission history via per-student git repos (phase 1 of PLANNING.md §14):**
  every accepted submission is committed to a bare repo at
  `repos/<name>.git` (new `paths.repos_dir`, gitignored) via git plumbing.
  `submissions` gains `git_commit` / `source` / `note` columns (auto-migrated).
  Students see all versions + a "vs previous" unified diff on **My
  submissions** (with an optional note field on submit); the admin gets a
  per-student history page (`/admin/history/<name>` + diffs). New CLI:
  `history <name>`, `diff <name> <idA> <idB>`, `submit --note`. Git history is
  best-effort — a missing `git` binary never blocks a valid submission.

### Fixed

- `gitstore`: with the default *relative* `repos_dir`, `git add` ran from the
  staging cwd so the relative `GIT_INDEX_FILE` resolved to the wrong path and
  every mirrored commit got an **empty tree** (web diffs rendered blank).
  Repo/index paths are now absolute; regression test covers a relative
  `repos_dir`.
- Leaderboard standings now exclude bots (they fill empty seats and get score
  rows, but are not students) — `standings()` joins the students table.

## [0.9.1] - 2026-12-07

### Added

- `CHANGELOG.md` (this file), following Keep a Changelog 1.1.0.

## [0.9.0] - 2026-12-05

### Added

- `docs/RULES.md`: student-facing rules explainer — how melding works (valid
  runs/groups, joker rules, tile conservation with free board rearrangement,
  the ≥ 30-point initial meld) and how scoring works (winner-takes-pot,
  end-of-game conditions, penalty tiles), with worked examples verified
  against the engine. Linked from `STUDENTS.md`, `PROTOCOL.md`, and
  `CLASS-INTRO.md`.

## [0.8.0] - 2026-12-05

### Added

- Randomized table seating and starting player: each game now shuffles the
  within-table player order using the game seed (the player list is both
  seating and turn order, and games start at index 0). The round-robin
  schedule (who meets whom) is unchanged. Disable with
  `tournament.shuffle_seating: false`.
- New top-level `seed` config option: `null` (default) for fresh randomness
  every run, or an integer for fully reproducible schedules, shuffles, and
  decks.

## [0.7.0] - 2026-12-05

### Added

- Student self-serve **practice games**: a "Run practice game vs bots" button
  on the submissions page (`POST /practice`) runs one game in the background
  against bots filling the table. Practice games are recorded with
  `games.is_practice=1` (round 0), shown in the games list with a badge and
  full replay, but excluded from the leaderboard. Limited to one unfinished
  practice game per student. New CLI command: `python -m rummikub.cli practice
  <name> <token>`.
- `games.is_practice` column with automatic migration for existing databases.

### Changed

- `cli demo` games are now marked as practice games, so they no longer
  appear on the leaderboard.

## [0.6.0] - 2026-12-05

### Added

- **Pre-game warm-up**: each player gets one sandboxed warm-up invocation at
  game start (`runner.warmup_time_limit_seconds`, default 60 s, not charged
  to any turn), so one-time compiles into the per-game `$TMPDIR` don't eat
  the per-turn time limit. Set to 0 to disable.
- **Upload smoke test** (`submission.smoke_test`, default on, 30 s budget):
  submissions are probe-run once at upload (per-turn probe document, or the
  persistent init→ready→turn handshake) and rejected with a clear error if
  they crash, hang, or emit invalid output. Broken submissions are no longer
  stored.

### Fixed

- Compiled submissions (e.g. the C++ starter) no longer time out on every
  turn under the 1 s limit: previously the compile was killed mid-build before
  the cached binary was written, so each turn recompiled and timed out.

## [0.5.1] - 2026-12-05

### Fixed

- Submitted zips with a single top-level wrapper folder (what macOS Finder
  produces when compressing a folder, e.g. `cpp/run.sh`) are now unwrapped
  automatically instead of being rejected with "zip must contain run.sh at
  its root". `__MACOSX/`, AppleDouble `._*`, and `.DS_Store` entries are
  skipped on extraction, and absolute paths / `..` traversal are rejected
  explicitly.

## [0.5.0] - 2026-12-03

### Added

- BSD 2-Clause `LICENSE` (copyright Michael Robson) and a Licenses section in
  the README.
- Minimal starter players: the `examples/` starters (Python, persistent
  Python, C, C++) are now bare I/O skeletons that always draw — just
  stdin/stdout JSON handling, no strategy.

### Changed

- `tournament.invalid_move_penalty_tiles` default changed from 3 to 1.
- `limits.max_cores` default changed from 2 to 8 to match the deployment
  environment.

## [0.4.0] - 2026-12-01

### Added

- Web application (`web/`): token login (name + instructor-issued token,
  HMAC-signed session cookie), code submission (zip / single `.py` /
  pasted code), leaderboard (`/` and `/api/leaderboard`), game list and
  turn-by-turn replay, and an admin dashboard (add students, run rounds in
  the background, job status) protected by the admin token.
- Student docs: `docs/STUDENTS.md` quick start + FAQ, `docs/CLASS-INTRO.md`
  15-minute in-class intro script.
- `deploy/`: systemd unit (with `Delegate=yes` for cgroups v2), nginx site
  snippet, and a deployment README (Linux server, certbot, verification).

## [0.3.0] - 2026-12-01

### Added

- Sandboxed runner (`rummikub/runner.py`, `rummikub/sandbox.py`) with both
  execution modes behind `runner.mode`: `per-turn` (spawn per turn, one JSON
  document in/out) and `persistent` (one NDJSON process per game:
  init→ready, turn→move/draw, game_over; a timeout kills and respawns, losing
  in-memory state).
- Resource limits enforced per invocation: wall-clock kill of the whole
  process group, stdout/stderr caps, fork-bomb guard, and on Linux with
  cgroups v2 hard `cpu.max` / `memory.max` / `pids.max` caps (`limits.*` in
  `config.yaml`). On macOS the core/memory caps degrade to best-effort.
- Between-turn scheduling control for persistent mode
  (`runner.suspend_between_turns`): non-current players are frozen via the
  cgroup freezer on Linux (catches `setsid` escapees) or SIGSTOP of the
  process group elsewhere.
- Baseline bots (`rummikub/bots.py`): `random-legal` and `greedy` (plays the
  move minimizing remaining hand value); used to fill empty seats and in
  practice/demo games.
- Tournament engine (`rummikub/tournament.py`): circle-method round-robin
  schedule with bye dummy (every pair meets), tables of up to `table_size`,
  winner-takes-pot scoring, per-turn logging to SQLite, configurable rounds.
- Instructor CLI (`rummikub/cli.py`): `add-student`, `submit`, `run-round`,
  `standings`, `games`, `show-game`, `demo`.
- SQLite storage layer (`rummikub/db.py`): students, submissions, games,
  turns, scores.

## [0.2.0] - 2026-12-01

### Added

- Game engine (`rummikub/engine.py`): deck, runs/groups validation with wild
  jokers, full-board move legality (valid sets, tile conservation, ≥ 30-point
  initial meld, at-least-one-hand-tile), win/stock/turn-limit endings,
  winner-takes-pot scoring. Pure logic, fully unit-tested.
- Player protocol (`rummikub/protocol.py`, `docs/PROTOCOL.md`): per-turn JSON
  document on stdin, one JSON move on stdout (`{"board": ..., "hand": ...}`
  or `{"draw": true}`), plus the persistent-mode NDJSON envelope. Turn input
  includes `you_melded` so per-turn processes can enforce the initial-meld
  rule.
- Starter players in `examples/` (Python, persistent Python, C with vendored
  cJSON, C++ with vendored nlohmann/json) and `examples/demo-input.json`.
- Reproducible environment via `uv` (`pyproject.toml` + `uv.lock`).
- Test suite (`tests/`): engine, protocol, runner/sandbox, bots, tournament,
  db, config, web end-to-end.

## [0.1.0] - 2026-12-01

### Added

- `PLANNING.md`: architecture, interface contract, sandboxing design,
  tournament/scoring design, web app plan, decisions log.
- Initial `config.yaml` with all tunables (time limit, core/memory/output/
  process caps, runner mode, tournament format and scoring).
