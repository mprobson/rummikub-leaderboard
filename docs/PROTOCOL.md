# Rummikub Player Protocol (student-facing spec)

Your task: implement **one Rummikub player** as a command-line program. Once per
turn, the tournament engine runs your program, sends it the current game state
as JSON on **stdin**, and reads your move as JSON from **stdout**.

## Submission format

- Upload a **zip file** containing a shell script **`run.sh`** at its root.
  `run.sh` may build/run anything (Python, C, Rust, …) — it just has to read
  JSON from stdin and write JSON to stdout. Example `run.sh`:

  ```bash
  #!/usr/bin/env bash
  exec python3 player.py
  ```

- Convenience: uploading a **single `.py` file** is auto-wrapped in a generated
  `run.sh` (`python3 player.py`), so plain Python submissions need no zip.
- Your program runs with the submission directory as its working directory,
  with `HOME` and `TMPDIR` pointed at a fresh per-turn scratch directory.

## Per-turn input (stdin, one JSON document)

```json
{
  "game_id": "r1-g3",
  "turn": 14,
  "you": "alice",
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
  "limits": {"time_limit_seconds": 1.0, "max_cores": 2}
}
```

- Tiles are strings: `"<1-13><R|B|Y|K>"` (e.g. `"7R"`) or `"JOKER"`.
- `board` is a list of sets; each set is a list of tiles.
- `hand` is **your** current hand. `players` lists everyone's remaining tile count.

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
4. Until you have melded, your first play must put **at least 30 points** from
   your hand onto the board.

## Limits and penalties

- **Time limit**: your program gets `limits.time_limit_seconds` (currently 1.0 s)
  of wall-clock time per turn. On timeout your whole process tree is killed and
  the turn is forfeited.
- **Core limit**: `limits.max_cores` (currently 2) caps how many CPU cores your
  program may use (enforced hard on the Linux server).
- **Illegal move / crash / malformed output**: the turn is forfeited and you
  draw penalty tiles (currently 3). Every turn outcome is logged and viewable
  on the game replay page.

## Testing locally

```bash
echo '{"game_id":"test","turn":0,"you":"me","hand":["5R","6R","7R"],"board":[],"players":[{"id":"me","tiles_left":3}],"rules":{"initial_meld_minimum":30},"limits":{"time_limit_seconds":1.0,"max_cores":2}}' | bash run.sh
```
