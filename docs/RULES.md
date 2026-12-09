# Rummikub rules as enforced by this engine

This page explains the two things that most often trip students up: **what
counts as a legal meld** and **how the score is computed**. The wire format
(stdin/stdout JSON) is specified in `PROTOCOL.md`; this page is the rules
reference. Everything here is enforced server-side by `rummikub/engine.py` —
the engine never trusts a submitted board, it re-validates everything.

## Tiles and values

- 4 colors — `R` red, `B` blue, `Y` yellow, `K` black — with numbers 1–13, two
  copies of each (104 tiles), plus **2 jokers**.
- Tile code: `"<number><color>"`, e.g. `"7R"`, or `"JOKER"`.
- A tile's **point value is its number**; a **joker is worth 30 points**, both
  when you meld it and when it is left in your hand at the end of the game.

## Melding: what a legal set is

The board is a list of **sets**. Every set on the board must always be one of:

- **Run** — 3 to 13 tiles of the *same color* with *consecutive* numbers, e.g.
  `["5R","6R","7R"]` or `["1B","2B",...,"13B"]`. A run may not exceed 13 tiles
  and may not repeat a number.
- **Group** — 3 or 4 tiles with the *same number* in *all different colors*,
  e.g. `["7R","7B","7Y"]`. At most 4 (one per color).

**Jokers are wild**: a joker may stand in for any tile in a set. In a run it
must fill a real gap — `["5R","JOKER","7R"]` is a legal 5-6-7 run, but
`["5R","JOKER","9R"]` is not (the joker would have to be both 6 and 8). A set
can never be all jokers: the deck only has 2, and a set needs at least 3.

## Melding: what your move must satisfy

Your output is the **full new board plus full new hand** (not a list of
individual plays). On every turn the engine checks:

1. **Every set on your new board is valid** (rules above).
2. **Tiles are conserved**: old board + old hand and new board + new hand
   contain exactly the same multiset of tiles. You may freely rearrange,
   extend, or split existing sets — anything goes as long as each resulting
   set is valid and no tile appears or disappears.
3. **You played at least one tile from your hand** (your hand shrinks by ≥ 1
   tile). Playing nothing is a pass and counts as a draw.
4. **Initial meld**: until you have melded (`you_melded == false` in your turn
   input), the tiles you move from hand to board *this turn* must total
   **at least `rules.initial_meld_minimum` points (30)**, with jokers counting
   30. After your first successful meld there is no minimum — any legal play
   is fine for the rest of the game.

### Worked examples

Hand `["10R","11R","12R"]`, empty board, not yet melded:

- play `["10R","11R","12R"]` as a new run → 10+11+12 = **33 ≥ 30** → legal
  initial meld, `you_melded` becomes true.

Hand `["3R","4R","5R"]`, empty board, not yet melded:

- play `["3R","4R","5R"]` → 3+4+5 = **12 < 30** → **invalid** (initial meld too
  small). You must draw instead. Once melded, this play would be fine.

Board `[["1R","2R","3R"]]`, hand `["4R","1B","1Y","1K"]`, already melded:

- new board `[["1R","2R","3R","4R"], ["1B","1Y","1K"]]`, new hand `[]` →
  extends the run (runs may grow to 13) and forms a new group; tiles conserved;
  4 tiles played → **legal**, and it empties the hand → you win.

Board `[["5R","6R","7R"]]`, hand `["8R","JOKER"]`, already melded:

- new board `[["5R","6R","7R","8R","JOKER"]]` (joker as 9R), hand `[]` →
  **legal**.
- new board `[["5R","6R","JOKER"], ["7R","8R","JOKER"]]`... would need 2
  jokers but you only hold 1 → tile conservation fails → **invalid**. (Splitting
  a run is allowed in principle, but only with the tiles you actually have.)

## Scoring

A game ends when (a) a player **empties their hand** — they win immediately —
(b) the **stock runs out**, or (c) the **turn limit** (`max_turns`) is reached;
in cases (b) and (c) the player with the **lowest hand total wins**.

Scoring is **winner-takes-pot** (`score_game`):

- every player's score starts at **−(total value of the tiles left in their
  hand)**, jokers counting 30;
- the **winner additionally gains the pot** = the sum of all *opponents'*
  remaining hand values.

So if you empty your hand while opponents hold tiles worth 40, 25 and 10, you
score **+75** and they score −40, −25, −10 — the game is zero-sum when someone
goes out. If the game instead ends on stock exhaustion or the turn limit, the
winner (lowest hand) still takes the pot, so the game's scores sum to
−(winner's own remaining hand) — slightly negative overall.

**Penalties hurt twice**: a timeout, crash, or illegal move forfeits the turn
and you draw `invalid_move_penalty_tiles` (currently **1**) penalty tiles from
the stock — with the default of 1, a forfeit is treated **exactly like a normal
draw**. Those tiles add to your hand total at the end *and* feed the winner's
pot. (Set the penalty to 0 for a pure pass, or higher for a harsher forfeit.)

**Standings** on the leaderboard are the sum of your scores over all official
round games. Practice games (the button on the submissions page) are recorded
and replayable but never count.

## Quick checklist for every move

- [ ] every set on the new board is a valid run or group (jokers fill gaps)
- [ ] same tiles overall: old board + old hand == new board + new hand
- [ ] at least one tile left your hand (otherwise just `{"draw": true}`)
- [ ] if `you_melded` is false: played hand tiles total ≥ 30 points
- [ ] stdout is exactly one JSON document (`{"board": ..., "hand": ...}` or
      `{"draw": true}`) — debug output goes to stderr
