# Starter code

Complete, minimal players in four flavors. Each directory is a valid
submission as-is: zip it up (or upload the single `player.py` for the Python
one). The starters are pure I/O skeletons — they parse the turn and **always
draw**, so they can never make an illegal move. Replace the reply logic with
your own algorithm.

| Directory | Language | Mode |
|---|---|---|
| `python/` | Python 3, stdlib only (`json`) | per-turn (spawned each turn) |
| `persistent-python/` | Python 3, stdlib only | persistent (NDJSON message loop) |
| `c/` | C, vendored [cJSON](https://github.com/DaveGamble/cJSON) (MIT) in `vendor/` | per-turn |
| `cpp/` | C++17, vendored [nlohmann/json](https://github.com/nlohmann/json) (MIT) in `vendor/` | per-turn |

The tournament's `runner.mode` config selects how submissions are executed;
`persistent-python/` shows the persistent protocol (see `docs/PROTOCOL.md`).

The vendored libraries are single-file and carry their MIT license in their
own headers. Copy the `vendor/` directory into your submission if you use them.

Test one locally (from its directory) with the shipped demo turn:

```bash
cd examples/cpp
bash run.sh < ../demo-input.json
```

Note for compiled languages: `run.sh` compiles into `$TMPDIR` (the writable
scratch dir the engine provides, which persists for the whole game) and caches
the binary there. The engine also gives each player one warm-up invocation at
game start with a separate 60 s budget, so the compile is paid once per game
and never charged to a turn's time limit.
