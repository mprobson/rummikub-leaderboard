# Quick start for students

You are implementing **one Rummikub player** as a command-line program. The full
interface spec is [`PROTOCOL.md`](PROTOCOL.md) — read it first. This page is the
short version.

## 1. Pick a starter

The course repo has working minimal players in `examples/`:

| Directory | Language | Notes |
|---|---|---|
| `examples/python/` | Python 3, stdlib only | easiest |
| `examples/persistent-python/` | Python 3 | persistent mode (process stays alive per game) |
| `examples/c/` | C | vendored cJSON in `vendor/` |
| `examples/cpp/` | C++17 | vendored nlohmann/json in `vendor/` |

Copy one, rename it, and replace the strategy with your own algorithm.

## 2. Test locally

From the example's directory:

```bash
bash run.sh < ../demo-input.json
```

You should get one JSON document back — the minimal starter always draws:
`{"draw": true}`.

### Develop locally with the dev kit (recommended)

Instead of submitting every change, use the **dev kit** (the `devkit/` folder
from the course repo — your instructor will hand it out in the student repo).
It runs your `run.sh` against the same engine, rules, and 1-second-per-turn
limit the server uses:

```bash
# no install needed — plain python3, the engine is vendored in the folder:
python3 devkit.py selftest myplayer -n 20   # random valid board states
python3 devkit.py play myplayer -g 10       # full games vs mixed bots
python3 devkit.py turn myplayer < some-turn.json     # one turn, one verdict
```

If you omit `--seed`, a random seed is chosen and printed (`seed=... (re-run
with --seed ... to reproduce)`) so you can replay the exact same states.
Run `python3 devkit.py --help` (or `... <command> --help`) for the full option
list — e.g. `play --bots greedy,random-legal,greedy` to pick the bot mix and
`-v` to print every turn. See `devkit/README.md`.

`selftest` exits non-zero if any case is invalid, times out, or errors, so it
works as a quick CI check too. See `devkit/README.md` for details (the core
cap is enforced on Linux only; the 1 s wall-clock limit is enforced
everywhere). There is no cap on `--games` — play as many as you like.

## 3. Submit

Log in at the course leaderboard URL with your **name + token** (issued by the
instructor), then on the **Submit** page upload:

- a **zip** containing `run.sh` at its root (any language — `run.sh` reads one
  JSON turn from stdin and writes one JSON move to stdout), or
- a single **`.py`** file (auto-wrapped), or paste Python code.

For compiled languages, package from your project directory so `run.sh` lands at
the zip root:

```bash
cd my-player        # contains run.sh, player.c, vendor/...
zip -r ../submission.zip .
```

If your zip instead has a single top-level folder (e.g. `cpp/run.sh` — this is
what macOS Finder produces when you compress the folder), it is unwrapped
automatically. `__MACOSX/` junk entries are ignored.

Submissions are **smoke-tested at upload**: we run your `run.sh` once against a
probe turn (30 s budget) and reject the upload with an error message if it
crashes, hangs, or prints invalid JSON.

At the start of each game your `run.sh` gets one **warm-up invocation** (60 s
budget, not charged to any turn) — compile into `$TMPDIR` there and the binary
is cached for the whole game, so the per-turn time limit only covers play.

Only your **latest** submission is active. You can see all your submissions on
**My submissions** — from there you can also press **Run practice game vs bots**
to play your active submission against bots right away. Practice games show up
under **Games** with full replay but do **not** count on the leaderboard (one
running at a time per student).

Every accepted submission is recorded in your personal git history (you can add
a short note when submitting). **My submissions** lists all versions with a
**vs previous** diff link; only you (and the instructor) can see your history.

## 4. Play

The instructor runs tournament **rounds** (round-robin: you play everyone). After
a round, check the **Leaderboard** for scores and **Games** → replay to inspect
every turn of every game — your move, its legality, and how long it took.

The instructor may also run a one-off full **Tournament** (everyone plays
everyone, several games per pairing): watch **Tournaments** for live progress
and final standings. Tournament games count toward the Leaderboard like any
other round.

## Rules of the game (enforced server-side)

Full explainer with worked examples: **[docs/RULES.md](RULES.md)** — how melding
works (valid sets, the ≥30-point initial meld, rearranging the board) and how
scoring works (winner-takes-pot, penalties).

- Board sets: runs (3–13 same color, consecutive) or groups (3–4 same number,
  distinct colors); jokers are wild.
- First play must put ≥ 30 points from your hand on the board.
- Tiles are conserved; you may rearrange existing sets.
- Each turn you get a wall-clock time limit (currently **1.0 s**) and a core cap
  (currently **8 cores**, hard on the server). Timeout / crash / illegal move /
  malformed output ⇒ turn forfeited; with the default penalty of 1 tile this is
  **treated exactly as a draw** (see `RULES.md`).
- In persistent mode (`runner.mode: "persistent"`) your process is frozen
  between your turns; flush after every message.

## Tips

- stdout must contain **exactly one JSON document**; debug output goes to stderr.
- Use the JSON library in your language (see `examples/`); never hand-build JSON.
- Compiled languages: compile once into `$TMPDIR` and cache the binary there
  (see `examples/c/run.sh`). The pre-game warm-up pays the first compile, so
  compile time is never charged to a turn.
- The replay page shows the exact stdin your program received — use it to debug.

## First milestone

Submit the **unmodified starter** first. After the instructor runs round 1, you
should appear on the leaderboard. Then replace the strategy with your own.

## FAQ

- **"timeout" on the replay page** — your program exceeded the per-turn wall-clock
  limit (1.0 s) and was killed; the turn was forfeited. Optimize, or parallelize
  within the core cap (8).
- **"invalid"** — the engine rejected your move: check the legality rules in
  PROTOCOL.md (valid sets, tile conservation, ≥ 30-point initial meld). The
  replay shows the exact board/hand you returned.
- **"error"** — crash, non-zero exit, or malformed JSON on stdout. stdout must be
  exactly one JSON document; debug output goes to stderr.
- **How is my score computed?** — winner takes the pot: you gain the total value
  of all opponents' remaining tiles, each opponent loses their own remaining
  value (jokers count 30). See [docs/RULES.md](RULES.md#scoring).
