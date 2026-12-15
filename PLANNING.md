# Rummikub Leaderboard — Planning Document

**Status:** DRAFT v0.1 — for review and iteration. Nothing here is implemented yet.
**Owner:** instructor + assistant. Edit freely; every section marked "TBD" is an open question.

---

## 1. Goals

1. Give junior/senior undergraduates a command-line interface to implement **one Rummikub player**.
2. The interface receives, per turn, the **current board state** and the **player's hand**, and returns the next play(s).
3. A **backend** runs full games/tournaments between submitted players (plus baseline bots as needed).
4. A **web frontend** where students can see the **leaderboard/scores**, **submit code**, and inspect **game logs/replays**.
5. **Configurable resource limits** per turn: a wall-clock **time limit** (start at 1.0 s) and a **core limit** (start at 8), because the class is about parallel algorithms and systems.
6. All limits enforced **server-side**; no move is trusted without validation.

## 2. Non-goals for v1

- No real-time interactive play in the browser; tournaments are run by the instructor as "rounds".
- v1 default spawns the student program **once per turn** (simplest to sandbox and time-limit); a persistent-process mode is analyzed in §4b and available as a config option (`runner.mode`) from M2.
- No anti-collusion measures beyond sandboxing (course context is trusted; noted in README).

## 3. Architecture overview

```
Student browser ──► Web app (FastAPI + SQLite)
                        │  leaderboard, submit code, game replay, admin
                        ▼
                  submissions/  (uploaded code, versioned)
                        │
Instructor: POST /admin/rounds/run
                        ▼
              Tournament runner ── spawns one sandboxed process per turn
                        │         (time limit + core limit enforced here)
                        ▼
              Game engine (pure rules/validation) ──► data/leaderboard.db
```

| Component | Responsibility |
|---|---|
| `rummikub/engine.py` | Pure game logic: deck, board/set validation, legality of a move, win detection. No I/O. |
| `rummikub/protocol.py` | The stdin/stdout JSON contract with student programs + examples. |
| `rummikub/runner.py` + `sandbox.py` | Spawn the student's `run.sh` per turn with time/core/memory/output limits; capture result. |
| `rummikub/tournament.py` | Seating, rounds, games, scoring, persistence. |
| `rummikub/bots.py` | Baseline players (fill empty seats, test the engine). |
| `web/app.py` | FastAPI app: pages + JSON API + admin. |
| `config.yaml` | All tunables: time limit, cores, games per round, scoring, etc. |

## 4. Player interface (the contract students code against)

**Invocation:** once per turn, the engine runs the student's entrypoint with a single
JSON document on **stdin** and reads a single JSON document from **stdout**.
Submissions are **language-agnostic**: a submission is a zip containing a shell script
`run.sh` at its root (any language — Python, C, Rust, … — as long as `run.sh` wires it
up). For convenience, a single uploaded `.py` file is auto-wrapped in a generated
`run.sh` (`python3 player.py`). The entrypoint is invoked as `bash run.sh` (avoids
exec-bit loss in zips) with the submission directory as cwd and `HOME`/`TMPDIR`
pointed at a fresh per-turn scratch directory.

**stdin** (example):

```json
{
  "game_id": "r1-g3",
  "turn": 14,
  "you": "alice",
  "you_melded": false,
  "hand": ["5R", "6R", "7R", "JOKER", "11K"],
  "board": [
    ["3B", "4B", "5B"],
    ["1R", "1Y", "1K"]
  ],
  "players": [
    {"id": "alice", "tiles_left": 5},
    {"id": "bot-easy", "tiles_left": 9}
  ],
  "rules": {"initial_meld_minimum": 30},
  "limits": {"time_limit_seconds": 1.0, "max_cores": 8}
}
```

Tile encoding: `"<1-13><R|B|Y|K>"` (red/blue/yellow/black) and `"JOKER"`.
Board = list of sets; each set is a list of tiles.

**stdout — either a full new state (recommended contract):**

```json
{
  "board": [
    ["3B", "4B", "5B", "6B"],
    ["1R", "1Y", "1K"],
    ["5R", "6R", "7R"]
  ],
  "hand": ["JOKER", "11K"]
}
```

…or a draw: `{"draw": true}`.

**Why full-board output instead of incremental plays:** it is simpler to specify
("return any board reachable from the current one"), and trivial to validate rigorously:

1. New board must be entirely valid (every set is a legal run of 3–13 or group of 3–4).
2. Tiles are conserved: multiset(old board + old hand) == multiset(new board + new hand).
3. At least one hand tile must have been played (otherwise it counts as a draw).
4. A player who has not yet made an initial meld must play ≥ 30 points from their hand in that meld.

Alternative considered: incremental `plays: [...]` list. More human-like, but harder
to validate and easier to get subtly wrong — can revisit in v2.

**Failure handling (configurable):** timeout, crash, invalid JSON, or illegal move ⇒
turn forfeited and a penalty draw (`invalid_move_penalty_tiles`, default 1). Every
outcome is logged per turn for the replay view.

## 4b. Execution model: per-turn spawn vs. persistent process (analysis)

**Default (v1): per-turn spawn** — one process per turn, one JSON document in/out,
then exit. Strict fairness by construction (no compute outside your own turn),
trivial sandboxing and timeout (kill the process group), easy logging/replay.

**Alternative: persistent process** — the runner starts `run.sh` once per game and
speaks a long-lived, newline-delimited JSON (NDJSON) protocol:
`init` → `ready`, then per turn `turn` → `move`/`draw`, finally `game_over` → exit.

- **Framing:** one compact JSON object per line (JSON escapes newlines inside
  strings, so single-line JSON is always safe); length-prefixed frames are the
  more robust variant if we ever want binary payloads.
- **Deadline:** the engine reads one line with a timeout (select/poll or asyncio).
  On timeout it kills the process group, forfeits the turn, and respawns a fresh
  process next turn — a timeout costs the player their accumulated state.
- **Limits:** one cgroup per player *per game* (`cpu.max`, `memory.max`,
  `pids.max`) instead of per-turn; this also enables a whole-game CPU budget, not
  just a per-turn one — nice for a parallel-systems class.
- **Fairness caveat:** a persistent process can compute during *opponents'* turns,
  bounded only by the core cap. **Control implemented:**
  `runner.suspend_between_turns: true` (default) freezes every player except the
  one whose turn it is — cgroup freezer (`cgroup.freeze`, catches even `setsid`
  escapees) on Linux, `SIGSTOP` on the process group elsewhere (incl. macOS).
  Per-turn mode needs no such control: no process exists between turns.
- **Costs:** the runner needs async I/O and continuous stderr draining (a chatty
  child deadlocks on a full pipe), students must flush after every message (the
  classic bug — per-turn mode gets this free from process exit), and there are
  more failure modes (hang mid-game, partial lines, early exit, zombies).
  **Win:** interpreter/compile startup is paid once per game instead of once per
  turn — significant for Python students under a 1 s limit.

**Decision (resolved):** both modes are implemented in M2 behind
`runner.mode: "per-turn" | "persistent"` (per-turn remains the default).
Persistent mode uses NDJSON envelopes (`init`/`ready`, `turn`/`move`|`draw`,
`game_over`); a timeout kills and respawns the process (state lost). The protocol
layer isolates framing, so the change is contained to `runner.py`/`sandbox.py`.

## 5. Limits and sandboxing (the "systems" part)

All limits live in `config.yaml` so they can be tweaked between rounds:

```yaml
limits:
  time_limit_seconds: 1.0      # wall clock per turn — start here, tweak freely
  max_cores: 8                 # hard cap on CPU cores usable by the submission
  max_memory_mb: 512
  max_output_bytes: 65536      # stdout+stderr cap
  max_processes: 64            # fork-bomb guard
```

**Enforcement design:**

- **Time limit:** spawn with `start_new_session=True`; on timeout, `os.killpg()` the
  whole process group (kills threads/children too). Partial output is discarded.
  Measured with a monotonic clock; actual elapsed time is logged per turn.
- **Core limit:** platform-dependent (see open question — this depends on the host OS):
  - **Linux with cgroups v2 (preferred for production):** create a per-invocation
    cgroup with `cpu.max = <max_cores> * 100000`, run the process in it, destroy after.
  - **Fallback:** CPU affinity (`taskset -c` / `os.sched_setaffinity`) — softer but portable on Linux.
  - **macOS (development only, per instructor decision):** no cgroups and no affinity
    APIs, so no hard core cap — we rely on the wall-clock kill and document the gap.
    Production runs on the Linux server, where the caps are hard.
- **Other:** memory cap (cgroup `memory.max` on Linux; `ulimit -v` fallback), output
  cap, process-count guard, no network access (seccomp/namespace on Linux; macOS:
  documented limitation), read-only filesystem except a small tmp scratch dir, run as
  an unprivileged user.

## 6. Tournament engine and scoring

```yaml
tournament:
  format: "round-robin"           # every student faces every other student
  table_size: 4                   # preferred seats per table (Rummikub allows 2-4)
  games_per_round: 1              # games each player plays per round
  rounds: "auto"                  # auto = enough rounds for every pair to meet;
                                  # or set an explicit number — easy to tweak
  fill_empty_seats_with: "bot"    # bot | bye (only if a table can't be filled)
  bot_difficulty: "random-legal"  # random-legal | greedy
  scoring: "winner_takes_pot"     # standard Rummikub scoring
  invalid_move_penalty_tiles: 1
  initial_meld_minimum: 30
  max_turns: 2000
runner:
  mode: "per-turn"                # per-turn | persistent (see §4b)
  max_concurrent_games: 4         # games run in parallel on the server
  suspend_between_turns: true     # persistent: freeze non-current players between turns
```

- **Scoring (winner_takes_pot):** when a player empties their hand, they gain the sum
  of all opponents' remaining tile values (joker = 30); each opponent loses their own
  remaining value. Standings = cumulative points across all games in all rounds.
- **Seating (round-robin):** a circle-method scheduler arranges tables of up to
  `table_size` seats so that over a round every pair of students shares a table at
  least once when feasible; `games_per_round: auto` derives the game count from the
  roster (an explicit number also works). Tables that can't be filled with students
  get a bot per `fill_empty_seats_with`.
- **Persistence:** every game and every turn (input, output, status, elapsed ms) is
  stored in SQLite so the web UI can replay any game.

## 7. Web application

**Stack:** FastAPI + SQLite + Jinja2 server-rendered templates + a little vanilla JS.
No frontend build step — easy to run on a course server.

| Route | Purpose |
|---|---|
| `GET /` | Leaderboard: standings, per-round breakdown, links to games |
| `GET /submit`, `POST /submit` | Upload code (file or paste) — stored versioned, one active |
| `GET /submissions` | Student's own submissions + validation status |
| `GET /games`, `GET /games/{id}` | List and turn-by-turn replay of games (board states, plays, timeouts/violations, timings) |
| `GET /api/leaderboard` | JSON leaderboard (for embedding elsewhere) |
| `GET /admin`, `POST /admin/rounds/run`, `POST /admin/students` | Instructor: run a round, manage roster (token-protected) |

**Auth:** instructor-issued tokens. Each student is given a secret token (generated
via the admin endpoint); they log in once with name + token and receive a session
cookie. Tokens are stored hashed. Admin routes are protected by a separate admin
token from `config.yaml`.

## 8. Data model (SQLite, `data/leaderboard.db`)

```sql
students(id, name, email UNIQUE, token_hash, created_at)
submissions(id, student_id, filename, code TEXT, created_at, is_active)
games(id, round, table_no, started_at, finished_at, winner_id, config_snapshot)
turns(id, game_id, turn_no, player_id, input_json, output_json,
      status,            -- ok | draw | timeout | invalid | error
      elapsed_ms)
scores(student_id, round, game_id, points)
```

## 9. Proposed repo layout

```
rummikub-leaderboard/
├── PLANNING.md            ← this document
├── config.yaml            ← all tunables (time limit, cores, rounds, scoring)
├── README.md              ← how to run
├── pyproject.toml + uv.lock  ← reproducible env via `uv sync`
├── examples/             ← starter players (per-turn Python/C/C++, persistent Python)
├── rummikub/
│   ├── tiles.py           ← tile encoding, deck, values
│   ├── engine.py          ← rules + move legality (pure, unit-tested)
│   ├── protocol.py        ← JSON contract, both modes (per-turn + NDJSON envelopes)
│   ├── config.py          ← config.yaml loading + defaults + env overrides
│   ├── sandbox.py         ← timeout kill, output caps, cgroups v2 core/memory caps
│   ├── runner.py          ← per-turn AND persistent execution of one player
│   ├── tournament.py      ← round-robin scheduler, game loop, scoring
│   ├── bots.py            ← baseline players (random-legal, greedy)
│   ├── db.py              ← SQLite layer
│   └── cli.py             ← instructor CLI: add-student/submit/run-round/standings/demo
├── web/
│   ├── app.py             ← FastAPI: login, submit, leaderboard, replay, admin
│   ├── templates/         ← leaderboard.html, submit.html, game.html, admin.html, ...
│   └── static/            ← style.css
├── deploy/                ← systemd unit + nginx snippet + deploy README
├── docs/
│   ├── PROTOCOL.md        ← student-facing spec
│   └── STUDENTS.md        ← student quick start
├── submissions/           ← extracted zips: <student>/<submission-id>/run.sh (gitignored)
├── data/                  ← leaderboard.db (gitignored)
├── docs/
│   └── PROTOCOL.md        ← student-facing spec of the interface
└── tests/
    ├── test_engine.py
    ├── test_protocol.py
    └── test_runner.py    ← incl. "does the 1 s timeout actually kill?" tests
```

## 10. Security and fairness notes

- Student code is **untrusted**: sandboxed per turn as above; never run on the web
  process itself.
- The web app only exposes a student's own submissions/logs to that student (auth TBD).
- Config snapshot stored per game so results are reproducible and auditable.
- Known v1 gaps: on the macOS dev host there is no hard core cap and network isolation
  is best-effort; production on the Linux server gets cgroups-enforced caps.

## 11. Decisions log (resolved with the instructor)

1. **Language/format:** any language — zip with a `run.sh` entrypoint; a single
   uploaded `.py` is auto-wrapped. Resolved.
2. **Hosting:** Linux server in production (cgroups v2 gives *hard* core caps);
   macOS is for development only and gets best-effort limits (wall-clock kill only).
   Resolved.
3. **Auth:** instructor-issued tokens; name + token login, session cookie, hashed
   storage. Resolved.
4. **Tournament:** round-robin — everyone plays everyone; preferred table size 4,
   `games_per_round: auto` derived from the roster, unfilled seats get a baseline bot,
   winner-takes-pot scoring. Resolved — all still one-line changes in `config.yaml`.
5. **Student languages:** mostly C/C++ expected. Wire format stays JSON (a subset
   of YAML); `examples/` ships working starter players in Python, C (vendored cJSON),
   and C++ (vendored nlohmann/json), exercised end-to-end by tests. The per-turn
   input includes `you_melded` so players can enforce the 30-point initial-meld
   rule even though each turn is a fresh process. Resolved.
6. **Practice games:** students can self-serve one practice game vs bots from the
   submissions page (`POST /practice`, also `cli practice <name>`). Recorded with
   `games.is_practice=1` (round 0), excluded from standings, one unfinished per
   student. Uploads are smoke-tested (probe run, 30 s) and each game starts with
   a warm-up invocation (60 s, not charged to turns) so one-time compiles don't
   eat the per-turn limit. Resolved.
7. **Seating/start order:** `tournament.shuffle_seating: true` (default) shuffles
   the within-table player order per game with the game seed — since the player
   list is both seating and turn order and games start at index 0, this
   randomizes the starting player too. The round-robin schedule (who meets
   whom) stays deterministic; set top-level `seed:` to an int for full
   reproducibility. Resolved.
8. **Submission history / git push:** proposed in §14 — per-student bare git
   repos as the history of record, web/CLI uploads mirrored in as commits
   (phase 1), `git push` to `main` over HTTPS with the existing name+token
   via nginx `auth_request` + git-http-backend and a validating pre-receive
   hook (phase 2); SSH keys deferred to phase 3. Phase 1 implemented; phases
   2–3 deferred.
9. **Local development / dev kit:** students test locally without submitting.
   `rummikub/devkit.py` provides `turn` (one stdin doc → verdict), `selftest`
   (N random valid board states, exit non-zero on any bad case), and `play`
   (full games vs a random mix of bot difficulties, no cap on `--games`).
   Shipped to students as the self-contained `devkit/` folder (copied into
   the separate student-facing repo; its `pyproject.toml` installs the engine
   from the main repo's git URL — main repo is now pip-installable). Limits
   are best-effort locally: 1 s wall-clock kill everywhere, core cap via
   cgroups on Linux only. Bot code is not obscured (repo is public anyway).
   Resolved.
10. **One-off tournaments:** admin page form (`POST /admin/tournaments/run`)
   starts a full round-robin event in the background and redirects to the
   live public results page `/tournaments/<id>`; `/tournaments` lists all
   events. `cli tournament` mirrors it. Defaults come from
   `tournament.one_off` in config.yaml (games_per_round 3, table 4, random
   seed recorded on the event); the form/CLI override per run. Event games
   are tagged (`games.tournament_id`, ids `t<id>-g<n>`) and count toward the
   main standings (not practice). Resolved.
11. **Scheduling:** tables are always filled with students — when the roster
   doesn't divide by `table_size`, each round is all full-table combinations
   (5 students @ 4 → ABCD, ABCE, ABDE, ACDE, BCDE); even rosters use circle
   rotation with full tables; `rounds="auto"` = every pair meets at least
   once. Bots only fill practice games or a lone student's table (padded to 2).
   Regular rounds vs one-off tournaments differ only in repetition: each
   table is repeated `games_per_round` times per round (`one_off.games_per_round`
   for tournaments). `runner.max_concurrent_games` default is 1 — launch one
   game at a time so parallel games can't interfere with each other's timing.
   Resolved.

Tunables you plan to tweak later: `time_limit_seconds` (start 1.0), `max_cores`
(start 8), and the games-per-round / rounds counts.

## 12. Suggested build order

1. **M1 — Engine + protocol + tests**: rules and legality fully unit-tested; `PROTOCOL.md` written for students.
2. **M2 — Runner with limits (both modes) + bots + CLI tournament**: prove the 1 s
   timeout and core cap actually bite (tests included); `python -m rummikub.cli demo`
   is the playable smoke test.
3. **M3 — Web app (done)**: token login, submit (zip/.py/paste), leaderboard,
   game replay, admin round runner (background jobs); `docs/STUDENTS.md` quick
   start; `deploy/` for the Linux server. Tests via FastAPI TestClient.
4. **M4 — Admin round runner + student docs + sample bot**, then a full dry-run tournament.

## 13. Release & changelog process (maintainer note)

`CHANGELOG.md` follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/)
and versions follow semver; **each git tag `vX.Y.Z` corresponds to one changelog
section with the same date as the tag**.

When making any change:

1. Work on a feature branch; keep history linear — **rebase the branch onto
   `main`, then merge with `--ff-only`** (never merge commits).
2. In the same branch, add entries to the `[Unreleased]` section of
   `CHANGELOG.md` under the right group (`Added` / `Changed` / `Fixed` /
   `Removed` / `Security`), written for the reader (what changed and why it
   matters), not as raw commit subjects.
3. When cutting a release: move everything under `[Unreleased]` into a new
   `[X.Y.Z] - YYYY-MM-DD` section (leave `[Unreleased]` empty), pick the
   version per semver (patch = fixes/docs, minor = backwards-compatible
   features, major = breaking changes to the student protocol), create the
   tag `vX.Y.Z` on the merge commit, and push branch + tags.
4. Docs-only changes still get a changelog line (under `Added` or `Changed`);
   config default changes go under `Changed` and must be reflected in
   `config.yaml` comments and the student docs (`STUDENTS.md`/`PROTOCOL.md`)
   in the same commit.
5. If the change touches `rummikub/` or `examples/python`, also run
   `uv run python tools/sync_devkit.py` in the same commit to refresh the
   vendored copies in `devkit/` (the student-facing folder must stay
   self-contained for plain `python3 devkit.py`; enforced by
   `tests/test_devkit_sync.py`).

## 14. Proposal: submission history via per-student git repos (phases 1 + 2)

**Status: PROPOSED — not implemented. Phase 3 (SSH keys) deferred until the
HTTPS-token push path is verified.**

### Goal

Track each student's submission progress over time in a real, inspectable git
repo, viewable from the admin interface, and let students submit via
`git push` in addition to the web upload.

### Design

**Storage.** One bare repo per student at `paths.repos_dir/<name>.git`
(new config key, default `repos/`, gitignored). The bare repo *is* the
history of record; the existing `submissions/<student_id>/<sub_id>/`
extracted trees and the SQLite `submissions` table remain the source of truth
for the *active* submission. New `submissions` columns (with migration, as
for `is_practice`): `git_commit TEXT`, `source TEXT` (`web` | `cli` | `push`),
`note TEXT`.

**Phase 1 — mirror + history/diff UI (no new auth, no new network surface):**

- On every accepted submission (web/CLI), after the existing
  validate + smoke-test pipeline in `store_submission`, commit the extracted
  tree into the student's bare repo using plumbing (`git hash-object` /
  `write-tree` / `commit-tree` / `update-ref refs/heads/main`) from a temp
  index — no working clone needed. Commit message: `submission #N (<source>,
  <filename>)` plus an optional student-supplied note (new optional field on
  the submit form / CLI flag). A per-repo lock serializes concurrent uploads.
- New module `rummikub/gitstore.py`: `commit_submission()`, `history()`,
  `diff()` — thin, read-only `git --git-dir=... log/diff` wrappers.
- Web UI: students see their own history on `/submissions` (list of versions:
  id, time, source, note, active flag) and a diff view between any two versions
  (unified diff of text files with per-file size caps; binary/large files
  listed but not diffed — `vendor/nlohmann/json.hpp` is 2 MB). Admin gets the
  same per student on the admin page. Privacy: students can only ever see
  their own repo — enforced by existing session auth.
- CLI: `cli history <name>`, `cli diff <name> <idA> <idB>` for the instructor.

**Phase 2 — `git push` intake over HTTPS using existing tokens:**

- nginx serves git smart-HTTP via `git-http-backend` (fcgiwrap) for
  `/git/<name>.git`, with `auth_request` to a new FastAPI endpoint
  `GET /git-auth` that validates `Authorization: Basic base64(name:token)`
  against the students table (`db.authenticate`) and requires
  `repo == student name` (alice's token only opens `alice.git`). No new
  credentials; students push with their existing name+token:
  `git remote add course https://<host>/git/<name>.git && git push course main`.
- **Push semantics (decided): only `refs/heads/main` activates.** A
  `pre-receive` hook validates the push and *rejects it on failure* (the
  student sees the reason in their git client): ref is main, size caps, then
  the pushed tree (via `git archive` to a temp dir) must contain `run.sh` at
  its root — same single-top-level-folder unwrap rule as zip uploads — and
  passes the same sandboxed smoke test. On accept, a `post-receive` hook
  extracts the tree to `submissions/<student_id>/<new_id>/` and inserts the
  `submissions` row (`source='push'`, `git_commit=<sha>`, `note=<commit
  message>`), marking it active. Other branches may be pushed for
  experiments but never activate.
- Hook safety: hooks run as the service user but only ever execute student
  code through the existing sandboxed smoke test (cgroup + killpg + caps);
  all other hook work is git plumbing + DB writes (SQLite file locking makes
  cross-process writes safe at class scale).

**Safety policies (in place from day one, even though the class is small):**
per-repo `receive.maxInputSize` and `http.postBuffer` caps (reject huge
pushes), per-student submission count cap, per-file size/type caps in
validation, smoke test always sandboxed, auth maps token→own repo only,
repos dir owned by the service user, all history read-only over HTTP.

### Trade-offs considered

- **A. DB-only history + difflib viewer**: lowest complexity but no push and no
  real git tooling for the instructor — rejected as the end state, though its
  diff viewer is reused for the UI.
- **B. push-only**: skips phase 1, but web upload is the lower-friction channel
  for students who don't want git; keeping both means one validation pipeline
  with two front doors.
- **D. self-hosted Gitea/GitLab + webhook**: full PR/review UX, but a second
  service to run, secure, and bridge to our auth — overkill for a tournament.
- **SSH keys (phase 3)**: standard for git, but key distribution is busywork;
  defer until HTTPS-token push is verified, then add forced-command
  `git-receive-pack '<name>.git'` entries in `authorized_keys`.

### Implementation order

1. `gitstore.py` + DB migration + `store_submission` hook-in (phase 1 core).
2. Web history/diff pages + submit-form note field + CLI `history`/`diff`.
3. nginx/git-http-backend config + `/git-auth` + pre/post-receive hooks
   (phase 2), smoke-tested with a fixture repo.
4. `deploy/` updates, `STUDENTS.md` push instructions, tests (unit for
   gitstore; end-to-end push via `git` CLI against a local `git-http-backend`
   or a test double), CHANGELOG entries per §13.

### Open questions

- Note field on web upload: free text, capped at ~200 chars.
- Diff view: side-by-side vs unified — start unified (simpler, no JS).
- Keep every version forever (class scale: yes).

## 15. Future work: admin documentation (NOT started — plan only)

**Goal:** a `docs/ADMIN.md` (linked from README) so whoever runs the server
(instructor or TA) can configure, set up, and operate it without reading code.

Proposed contents:

1. **Install & deploy** — prerequisites (Python >= 3.11, uv, git, Linux for
   hard cgroup limits), `uv sync --locked`, systemd + nginx + certbot via
   `deploy/README.md`, the `/etc/rummikub-leaderboard.env` admin token, writable
   `data/`, `submissions/`, `repos/` dirs.
2. **config.yaml reference** — every key with default and meaning: `limits`
   (time limit, cores, memory, processes), `runner` (per-turn vs persistent,
   warm-up, suspend-between-turns, concurrency), `submission` (entrypoint, smoke
   test, zip rules), `tournament` (table size, rounds/games_per_round, seating
   shuffle, penalty semantics, `max_turns`, and the `one_off` subsection),
   `web`, `paths`. When to change what; what is safe mid-course vs not.
3. **Day-to-day admin workflows** — add students / issue tokens; submissions
   (upload rules, smoke test, history + diffs, `tools/backfill_history.py`);
   practice games; running **rounds** vs one-off **tournaments** (when to use
   which; the admin form vs `cli tournament`; seeds and replay; where results
   appear: `/tournaments`, `/games`, leaderboard); interpreting a replay
   (turn statuses ok/draw/invalid/timeout/error, elapsed ms, penalty = 1 tile).
4. **Security & fairness notes** — admin token handling, session cookies,
   upload validation/traversal, sandbox limits and what is best-effort on macOS,
   per-game scratch + warm-up rationale.
5. **Troubleshooting** — startup warnings (git missing, repos/ not writable),
   where logs live, common failure modes (timeout vs invalid vs error and what
   each costs), DB locations, backups of `data/leaderboard.db` + `repos/`.
6. **Maintenance** — release/changelog process (§13), `tools/sync_devkit.py`,
   running the test suite, upgrading (`git pull --ff-only`, `uv sync --locked`,
   restart service, DB auto-migrations).
