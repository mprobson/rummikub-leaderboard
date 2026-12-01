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
echo '{"game_id":"test","turn":0,"you":"me","you_melded":false,"hand":["5R","6R","7R","1K"],"board":[],"players":[{"id":"me","tiles_left":4}],"rules":{"initial_meld_minimum":30},"limits":{"time_limit_seconds":1.0,"max_cores":2}}' | bash run.sh
```

You should get one JSON document back (a move or `{"draw": true}`).

## 3. Submit

Log in at the course leaderboard URL with your **name + token** (issued by the
instructor), then on the **Submit** page upload:

- a **zip** containing `run.sh` at its root (any language — `run.sh` reads one
  JSON turn from stdin and writes one JSON move to stdout), or
- a single **`.py`** file (auto-wrapped), or paste Python code.

Only your **latest** submission is active. You can see all your submissions on
**My submissions**.

## 4. Play

The instructor runs tournament **rounds** (round-robin: you play everyone). After
a round, check the **Leaderboard** for scores and **Games** → replay to inspect
every turn of every game — your move, its legality, and how long it took.

## Rules of the game (enforced server-side)

- Board sets: runs (3–13 same color, consecutive) or groups (3–4 same number,
  distinct colors); jokers are wild.
- First play must put ≥ 30 points from your hand on the board.
- Tiles are conserved; you may rearrange existing sets.
- Each turn you get a wall-clock time limit (currently **1.0 s**) and a core cap
  (currently **2 cores**, hard on the server). Timeout / crash / illegal move /
  malformed output ⇒ turn forfeited + penalty draw (currently 3 tiles).
- In persistent mode (`runner.mode: "persistent"`) your process is frozen
  between your turns; flush after every message.

## Tips

- stdout must contain **exactly one JSON document**; debug output goes to stderr.
- Use the JSON library in your language (see `examples/`); never hand-build JSON.
- Compiled languages: compile once into `$TMPDIR` and cache the binary there
  (see `examples/c/run.sh`) so compile time isn't charged to every turn.
- The replay page shows the exact stdin your program received — use it to debug.
