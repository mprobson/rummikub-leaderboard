# Starter code

Complete, working minimal players in three languages. Each directory is a
valid submission as-is: zip it up (or upload the single `player.py` for the
Python one) and it will play legal moves — it plays the first legal set it
finds in hand, otherwise draws. Replace the strategy with your own algorithm.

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

Test one locally (from its directory):

```bash
cd examples/cpp
echo '{"game_id":"test","turn":0,"you":"me","you_melded":false,"hand":["5R","6R","7R","1K"],"board":[],"players":[{"id":"me","tiles_left":4}],"rules":{"initial_meld_minimum":30},"limits":{"time_limit_seconds":1.0,"max_cores":2}}' | bash run.sh
```

Note for compiled languages: `run.sh` compiles into `$TMPDIR` (the writable
scratch dir the engine provides, which persists for the whole game) and caches
the binary there, so compile time is paid once per game, not once per turn.
