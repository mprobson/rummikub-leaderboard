# Rummikub dev kit

Test your player **locally**.
The dev kit runs your `run.sh` against the exact same game
engine, rules, and 1-second-per-turn limit the server uses.

## Run it — no install needed

The engine is vendored in `rummikub/` and needs only the Python >= 3.11
standard library. From this folder:

```bash
python3 devkit.py selftest myplayer -n 20     # works as-is
```

(From anywhere: `python3 /path/to/devkit/devkit.py ...`.)

Your player lives in `myplayer/` (a copy of the example Python player):
`myplayer/run.sh` is what gets executed, once per turn, with one JSON turn
document on stdin. Put your code in `myplayer/player.py` (or replace the
folder with your own language — just keep a `run.sh` at the top).

## Commands

All commands take the **player directory** as an optional last argument
(default: `myplayer/` if it exists, else the current directory — so from this
folder, bare `python3 devkit.py selftest` just works). Full option list with
examples: `python3 devkit.py --help` and `python3 devkit.py <command> --help`.
If the directory has no `run.sh`, the command stops immediately with a clear
error instead of failing every turn.

```bash
# 1. Run ONE turn: feed a turn doc on stdin, see the verdict
#    (a sample turn doc ships as demo-input.json in this folder)
python3 devkit.py turn myplayer < demo-input.json

# 2. Selftest: generate N random valid game states and play each one
python3 devkit.py selftest myplayer -n 20
# exits 0 if every case was ok or a draw; prints per-case status/elapsed/reason

# 3. Play full games locally against bots
python3 devkit.py play myplayer -g 10 -v
```

Common options:

| option | meaning |
|---|---|
| `player` (last arg) | directory containing your `run.sh` (default: `myplayer/`, else `.`) |
| `-n / --cases N` | selftest: number of generated states (default: 20) |
| `-g / --games N` | play: number of games — no cap (default: 1) |
| `--seed S` | replay a previous run; if omitted, a random seed is chosen and printed |
| `--bots LIST` | play: bot mix, e.g. `--bots greedy,random-legal,greedy` (cycled to fill the table; default: random mix each game) |
| `-v / --verbose` | play: print every turn of every game, not just the summary |

**Seeds:** if you omit `--seed`, a random (time-based) seed is chosen and
printed in the header and summary, e.g. `seed=1737052800 (re-run with
--seed 1737052800 to reproduce)`. Copy that number to replay the exact same
states/games — handy when you find a failing case and want to debug it.

## Notes

- **Time limit is best effort locally.** The 1 s limit is always enforced by
  wall-clock kill (works on macOS and Linux). The core cap (`max_cores`) is
  enforced via cgroups on Linux only; on macOS it is not applied, so a player
  that hogs CPU may get slightly more than its share locally — the server
  enforces both.
- **Compile once, play many.** A warm-up invocation (60 s budget, not charged
  to any turn) runs before each game/selftest, so if your `run.sh` compiles
  your code into `$TMPDIR`, the per-turn limit only covers actual play — same
  as on the server.
- Bots are just reference players (`random-legal` picks a uniformly random
  legal move, `greedy` plays the move that leaves the lowest hand value). Their
  source is in the engine package if you want to read it.

## Protocol reference

- `docs/PROTOCOL.md` in the course repo — the exact JSON you read/write.
- `docs/RULES.md` in the course repo — the rules as implemented (stock
  Rummikub: 106 tiles, runs 3–13, groups 3–4, joker = 30, initial meld >= 30).

<details>
<summary>Advanced: uv install, config.yaml, and custom limits</summary>

- **uv entry point (optional).** `uv sync && uv run rummikub-dev ...` installs
  the kit and gives you a `rummikub-dev` command instead of
  `python3 devkit.py` — same code, no difference in behavior.
- **config.yaml (optional).** If a `config.yaml` exists next to
  `devkit.py`, its values are used (same format as the server's); a missing
  file means the standard defaults (1.0 s per turn, `max_cores: 8`, table
  size 4, initial meld minimum 30). A `config.yaml` requires PyYAML
  (`pip install pyyaml`); without one, no third-party packages are needed.
  Global flag: `--config PATH` (default: `config.yaml`).
- **Limits are best effort locally** (see Notes above); tweak
  `limits.time_limit_seconds` in a config.yaml to experiment with a
  different per-turn budget.

</details>
