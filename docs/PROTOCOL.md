# Rummikub Player Protocol (student-facing spec)

Your task: implement **one Rummikub player** as a command-line program. Once per
turn, the tournament engine runs your program, sends it the current game state
as JSON on **stdin**, and reads your move as JSON from **stdout**.

The wire format is **JSON** (which is also valid YAML, if you prefer a YAML
parser locally). Always parse/emit JSON with a library — never by string
concatenation. Working starter code with vendored libraries is in
[`examples/`](../examples/).

## Starter code

[`examples/`](../examples/) contains complete minimal players you can copy as
your submission:

| Directory | Language | JSON library |
|---|---|---|
| `examples/python/` | Python 3, stdlib only | `json` |
| `examples/c/` | C | vendored [cJSON](https://github.com/DaveGamble/cJSON) (MIT) in `vendor/` |
| `examples/cpp/` | C++17 | vendored [nlohmann/json](https://github.com/nlohmann/json) (MIT) in `vendor/` |

Each directory is a valid submission as-is (zip it up, or upload the single
`player.py` for Python). Test one locally from its directory:

```bash
cd examples/cpp
echo '{"game_id":"test","turn":0,"you":"me","you_melded":false,"hand":["5R","6R","7R","1K"],"board":[],"players":[{"id":"me","tiles_left":4}],"rules":{"initial_meld_minimum":30},"limits":{"time_limit_seconds":1.0,"max_cores":8}}' | bash run.sh
```

## Submission format

- Upload a **zip file** containing a shell script **`run.sh`** at its root.
  `run.sh` may build/run anything (Python, C, C++, Rust, …) — it just has to
  read JSON from stdin and write JSON to stdout. Example `run.sh`:

  ```bash
  #!/usr/bin/env bash
  exec python3 player.py
  ```

- Convenience: uploading a **single `.py` file** is auto-wrapped in a generated
  `run.sh` (`python3 player.py`), so plain Python submissions need no zip.
- Your program runs with the submission directory as its working directory,
  with `HOME` and `TMPDIR` pointed at a writable per-game scratch directory.
- Uploads are **smoke-tested**: one probe run of `run.sh` with a 30 s budget;
  crash/hang/invalid output rejects the upload with an error. At each game
  start there is one extra warm-up invocation (60 s budget, not charged to any
  turn) so one-time builds don't eat the per-turn limit.

## Per-turn input (stdin, one JSON document)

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

- Tiles are strings: `"<1-13><R|B|Y|K>"` (e.g. `"7R"`) or `"JOKER"`.
- `board` is a list of sets; each set is a list of tiles. `hand` is **your** hand.
- `you_melded` tells you whether you have already made your initial meld this
  game. Each turn runs as a **fresh process with no memory**, so this flag is
  how you enforce the initial-meld rule across turns.
- `players` lists everyone's remaining tile count; `rules` and `limits` are the
  game configuration for this tournament.

## Your output (stdout, one JSON document)

Either play a move — the **complete new board plus your remaining hand**:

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

…or draw a tile from the stock:

```json
{"draw": true}
```

### What makes a move legal (the engine checks all of this)

1. Every set on your new board is valid:
   - **run**: 3–13 tiles of one color with consecutive numbers (`3B 4B 5B …`),
   - **group**: 3–4 tiles of the same number in distinct colors (`1R 1Y 1K`),
   - **jokers** are wild and may stand in for any tile.
2. Tiles are conserved: old board + old hand and new board + new hand contain
   exactly the same tiles (you may rearrange existing sets freely).
3. You played at least one tile from your hand (otherwise it counts as a draw).
4. Until you have melded (`you_melded == false`), your play must put **at least
   `rules.initial_meld_minimum` points (30)** from your hand onto the board.

For a fuller explanation of melding and scoring with worked examples, see
[`RULES.md`](RULES.md).

## Limits and penalties

- **Time limit**: your program gets `limits.time_limit_seconds` (currently 1.0 s)
  of wall-clock time per turn. On timeout your whole process tree is killed and
  the turn is forfeited.
- **Core limit**: `limits.max_cores` (currently 8) caps how many CPU cores your
  program may use (enforced hard on the Linux server).
- **Illegal move / crash / malformed output**: the turn is forfeited and you draw
  penalty tiles (currently 1 — i.e. the forfeit is treated exactly like a normal
  draw). Every turn outcome is logged and viewable on the game replay page.

## Optional: persistent mode (`runner.mode: "persistent"`)

Instead of being spawned once per turn, your program is started **once per game**
and speaks **newline-delimited JSON** (one message per line):

```
engine → you:  {"type": "init", "player_id": ..., "game_id": ..., "players": [...], "rules": {...}, "limits": {...}}
you → engine:  {"type": "ready"}
engine → you:  {"type": "turn", "game_id": ..., "turn": ..., "you": ..., "you_melded": ..., "hand": [...], "board": [...], ...}
you → engine:  {"type": "move", "board": [...], "hand": [...]}   or   {"type": "draw"}
...(one turn message + one reply per turn)...
engine → you:  {"type": "game_over", "game_id": ..., "winner": ..., "scores": {...}}
you exit
```

The `turn` message has exactly the same fields as the per-turn stdin document
(see above). Because your process persists, you can keep **any internal state**
between turns — opponent models, caches, whether you have melded, etc.

Rules of persistent mode:

- **Flush after every message** (`flush=True` in Python, `fflush(stdout)` in C,
  `std::endl` in C++). This is the classic bug — without it the engine never
  sees your reply and you time out.
- One line per message; compact JSON (no pretty-printing).
- The per-turn **time limit still applies**: the engine waits
  `limits.time_limit_seconds` for each reply. On timeout (or a crash, or a
  malformed reply) your **whole process is killed** and the turn is forfeited;
  a fresh process is started for your next turn, so accumulated state is lost.
- **Scheduling control:** with `runner.suspend_between_turns` on (the default),
  the engine **suspends your process whenever it is not your turn** — on Linux
  via the cgroup freezer, elsewhere via `SIGSTOP` — so you only get CPU during
  your own turn. (In per-turn mode this is automatic: no process exists between
  turns.) If the flag is off, you may compute during opponents' turns, bounded
  by the `limits.max_cores` cap for the whole game.
- See `examples/persistent-python/` for a working starter.

## Common pitfalls (especially C/C++)

- stdout must contain **exactly one JSON document and nothing else** — send debug
  output to **stderr**, never stdout.
- Read stdin **until EOF**; don't assume one `read()` returns the whole document.
- Flush stdout before exiting (`fflush(stdout)` in C, `std::endl`/`std::flush` in
  C++) and exit with status 0.
- Compiled languages: compile **once** into the writable scratch dir (`$TMPDIR`)
  and cache the binary there — it persists for the whole game. The pre-game
  warm-up invocation pays the first compile, so compile time is not charged
  against any turn's time limit. See `examples/c/run.sh`.
- Don't rely on wall-clock time inside your program; the engine kills the whole
  process tree at the deadline.
- stdout+stderr are capped per turn (64 KiB by default); keep output small.
