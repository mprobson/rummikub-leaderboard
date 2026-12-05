# In-class intro (instructor notes, ~15 min)

Goal of today: every student leaves able to submit a working player and find
themselves on the leaderboard.

## What to show (in order)

1. **The task** (2 min) — `docs/PROTOCOL.md`: your program is a command-line
   filter. Each turn it gets the board + your hand as one JSON doc on stdin and
   answers with one JSON doc on stdout. Two execution modes exist (per-turn
   spawn vs. persistent process); both are supported — start with per-turn.
2. **Live local demo** (3 min) — in `examples/python/`:
   ```bash
   bash run.sh < ../demo-input.json
   ```
   → prints `{"draw": true}` — the starters are I/O skeletons that always draw;
   the algorithm is the students' job.
   Point at the starter code in `examples/` (python, persistent-python, c, cpp).
3. **The website** (4 min) — leaderboard URL (fill in): log in with name +
   token → Submit page → upload → after the round, Leaderboard + Games → replay
   (every turn, status, timing, exact JSON — the debugging tool).
4. **Rules & limits** (3 min) — legal sets, ≥30 initial meld, tile conservation
   (full explainer with worked examples: `docs/RULES.md` — melding + scoring);
   1.0 s wall-clock per turn, 8 cores hard cap, timeout/illegal ⇒ forfeit + 1
   penalty tile; in persistent mode your process is frozen between your turns.
5. **First milestone** (3 min) — submit the *unmodified* starter; after round 1
   you should be on the leaderboard. Then iterate on strategy.

## What to send students

- `docs/STUDENTS.md` (quick start) and `docs/PROTOCOL.md` (full spec)
- the `examples/` directory (all four starters + vendored JSON libs + `demo-input.json`)
- each student's **login token** (from `python -m rummikub.cli add-student <name>`
  or the Admin page) — send individually, not in a shared channel
- the **leaderboard URL**

## Instructor to-dos

- Deploy on the Linux server first (`deploy/README.md`); verify with
  `python -m rummikub.cli demo` that games run under the real limits.
- Set `ADMIN_TOKEN` env var; keep `config.yaml` limits at 1.0 s / 8 cores for now.
- Run round 1 from the Admin page after submissions are in.
