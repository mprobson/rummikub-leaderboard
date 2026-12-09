"""Runs one player's code turn by turn, in per-turn or persistent mode.

- per-turn: spawn the entrypoint each turn, one JSON doc in/out (run_captured).
- persistent: one long-lived process per game speaking newline-delimited JSON
  (init -> ready, turn -> move/draw, game_over -> exit). A timeout or protocol
  violation kills the process; it is respawned fresh on the next turn (the
  player loses its accumulated in-memory state — that is the enforcement story).

Both modes classify every turn as ok / draw / invalid / error / timeout using
the engine, so the tournament can apply moves and penalties safely.
"""
from __future__ import annotations

import dataclasses
import json
import os
import queue
import shutil
import subprocess
import threading
from dataclasses import dataclass

from . import protocol
from .engine import Game, check_move
from .protocol import (
    MSG_DRAW,
    MSG_MOVE,
    MSG_READY,
    STATUS_DRAW,
    STATUS_ERROR,
    STATUS_INVALID,
    STATUS_OK,
    STATUS_TIMEOUT,
    ProtocolError,
    game_over_message,
    init_message,
    parse_player_output,
    parse_reply,
    turn_message,
)
from .sandbox import (
    Limits,
    kill_process_group,
    make_cgroup,
    make_scratch,
    resume_process_group,
    run_captured,
    suspend_process_group,
)

MODES = ("per-turn", "persistent")


@dataclass
class TurnOutcome:
    status: str
    input_doc: dict
    board: list | None = None
    hand: list | None = None
    reason: str = ""
    elapsed_ms: float = 0.0
    raw_stdout: str = ""
    stderr_tail: str = ""


def turn_doc_for(game: Game, game_id: str, player_id: str, rules: dict, limits_dict: dict) -> dict:
    return protocol._turn_doc(
        game_id=game_id,
        turn=game.turn_no,
        player_id=player_id,
        you_melded=player_id in game.melded,
        board=game.board,
        hand=game.hands[player_id],
        players=game.players_view(),
        rules=rules,
        limits=limits_dict,
    )


def classify_move(game: Game, player_id: str, input_doc: dict, board, hand, **kw) -> TurnOutcome:
    """Engine-check a parsed move; returns ok, draw, or invalid. A move that
    plays no hand tile (unchanged board/hand) is not illegal — it counts as a
    draw, per PROTOCOL.md."""
    ok, reason, played = check_move(
        game.board, game.hands[player_id], board, hand,
        has_melded=player_id in game.melded,
        initial_meld_min=game.config.initial_meld_min,
    )
    if ok and not played:
        return TurnOutcome(STATUS_DRAW, input_doc, reason="pass (no hand tiles played)", **kw)
    status = STATUS_OK if ok else STATUS_INVALID
    return TurnOutcome(status, input_doc, board=board if ok else None,
                       hand=hand if ok else None, reason=reason, **kw)


def classify_text(game: Game, player_id: str, input_doc: dict, text: str, **kw) -> TurnOutcome:
    """Classify raw per-turn stdout (bare {"draw"} / {"board","hand"} doc)."""
    try:
        status, board, hand = parse_player_output(text)
    except ProtocolError as exc:
        return TurnOutcome(STATUS_ERROR, input_doc, reason=str(exc),
                           raw_stdout=text[-500:], **kw)
    if status == STATUS_DRAW:
        return TurnOutcome(STATUS_DRAW, input_doc, raw_stdout=text[-500:], **kw)
    return classify_move(game, player_id, input_doc, board, hand,
                         raw_stdout=text[-500:], **kw)


class _PersistentProc:
    """A long-lived child process speaking NDJSON; stdout/stderr are pumped by
    daemon threads so a chatty child can never deadlock on a full pipe."""

    def __init__(self, argv, *, cwd, env, limits: Limits, attach=None):
        self.limits = limits
        self.proc = subprocess.Popen(
            argv, cwd=cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True,
        )
        if attach is not None:
            try:
                attach(self.proc.pid)
            except Exception:
                pass
        self._lines: queue.Queue = queue.Queue()
        self._stderr = bytearray()
        self._linebuf = bytearray()
        self._lock = threading.Lock()
        self._threads = [
            threading.Thread(target=self._pump, args=(self.proc.stdout, True), daemon=True),
            threading.Thread(target=self._pump, args=(self.proc.stderr, False), daemon=True),
        ]
        for t in self._threads:
            t.start()

    def _pump(self, stream, is_stdout: bool):
        cap = self.limits.max_output_bytes
        total = 0
        while True:
            # os.read on the raw fd returns as soon as ANY data is available;
            # BufferedReader.read(n) would block until n bytes or EOF.
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > cap and is_stdout:
                self.kill()  # output cap exceeded
                break
            if is_stdout:
                with self._lock:
                    self._linebuf.extend(chunk)
                    while True:
                        i = self._linebuf.find(b"\n")
                        if i < 0:
                            break
                        line = bytes(self._linebuf[:i])
                        del self._linebuf[: i + 1]
                        self._lines.put(line.decode(errors="replace"))
            elif len(self._stderr) < cap:
                self._stderr.extend(chunk[: cap - len(self._stderr)])
        if is_stdout:
            self._lines.put(None)  # EOF sentinel

    def send(self, doc: dict):
        self.proc.stdin.write((json.dumps(doc) + "\n").encode())
        self.proc.stdin.flush()

    def recv(self, timeout: float) -> str | None:
        """Next stdout line, or None on timeout/EOF."""
        try:
            return self._lines.get(timeout=timeout)
        except queue.Empty:
            return None

    def stderr_tail(self, n: int = 500) -> str:
        return bytes(self._stderr[-n:]).decode(errors="replace")

    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    def wait_exit(self, grace: float = 2.0):
        try:
            self.proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            self.kill()

    def kill(self):
        kill_process_group(self.proc)
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


class SubmissionRunner:
    """Runs one student submission across a whole game in the configured mode."""

    def __init__(self, player_id: str, submission_dir: str, *, mode: str,
                 limits: Limits, rules: dict, scratch_root: str,
                 entrypoint=("bash", "run.sh"), env_extra: dict | None = None,
                 warmup_time_limit_seconds: float = 60.0):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
        self.player_id = player_id
        self.submission_dir = submission_dir
        self.mode = mode
        self.limits = limits
        self.rules = rules
        self.limits_dict = limits.as_dict()
        self.scratch_root = scratch_root
        self.entrypoint = list(entrypoint)
        self.env_extra = env_extra or {}
        self.warmup_time_limit_seconds = warmup_time_limit_seconds
        self.warmup_result = None  # ProcResult of the pre-game warm-up, if any
        self._proc: _PersistentProc | None = None
        self._scratch: str | None = None
        self._cgroup = None
        self._suspended = False

    def _env(self) -> dict:
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": self._scratch or "/tmp",
            "TMPDIR": self._scratch or "/tmp",
            "LANG": "C.UTF-8",
        }
        env.update(self.env_extra)
        return env

    def begin_game(self, *, game_id: str, players: list, seed: int | None = None):
        self._scratch = make_scratch(self.scratch_root, f"{game_id}-{self.player_id}")
        self._cgroup = make_cgroup(f"{game_id}-{self.player_id}", self.limits)
        self._warmup()
        if self.mode == "persistent":
            self._spawn(game_id, players)

    def _warmup(self):
        """One sandboxed warm-up invocation before turn 1, under a separate
        (larger) budget. Its purpose is to let run.sh pay a one-time build into
        the per-game $TMPDIR, so the per-turn limit only governs actual play.
        Best effort: if the warm-up itself times out, turns will time out too
        and be recorded as such. Set warmup_time_limit_seconds=0 to disable."""
        if self.warmup_time_limit_seconds <= 0 or self._scratch is None:
            return
        wl = dataclasses.replace(self.limits, time_limit_seconds=self.warmup_time_limit_seconds)
        self.warmup_result = run_captured(
            self.entrypoint, cwd=self.submission_dir, env=self._env(),
            input_text="", limits=wl,
            attach=self._cgroup.attach if self._cgroup else None,
        )

    def _spawn(self, game_id: str, players: list):
        self._kill_proc()
        self._proc = _PersistentProc(
            self.entrypoint, cwd=self.submission_dir, env=self._env(),
            limits=self.limits, attach=self._cgroup.attach if self._cgroup else None,
        )
        try:
            self._proc.send(init_message(
                player_id=self.player_id, game_id=game_id, players=players,
                rules=self.rules, limits=self.limits_dict))
            reply = self._proc.recv(self.limits.time_limit_seconds)
            kind, _ = parse_reply(reply) if reply is not None else (None, None)
            if kind != MSG_READY:
                raise ProtocolError(f"no ready reply (got {reply!r})")
        except (ProtocolError, OSError, BrokenPipeError):
            self._kill_proc()

    def _kill_proc(self):
        if self._proc is not None:
            self._proc.kill()
            self._proc = None

    def take_turn(self, game: Game, game_id: str) -> TurnOutcome:
        fields = dict(
            game_id=game_id, turn=game.turn_no, player_id=self.player_id,
            you_melded=self.player_id in game.melded, board=game.board,
            hand=game.hands[self.player_id], players=game.players_view(),
            rules=self.rules, limits=self.limits_dict,
        )
        doc = protocol._turn_doc(**fields)
        if self.mode == "per-turn":
            res = run_captured(
                self.entrypoint, cwd=self.submission_dir, env=self._env(),
                input_text=json.dumps(doc), limits=self.limits,
                attach=self._cgroup.attach if self._cgroup else None,
            )
            if res.timed_out:
                return TurnOutcome(STATUS_TIMEOUT, doc, reason="time limit exceeded",
                                   elapsed_ms=res.elapsed_ms,
                                   stderr_tail=res.stderr.decode(errors="replace")[-500:])
            return classify_text(game, self.player_id, doc,
                                 res.stdout.decode(errors="replace"),
                                 elapsed_ms=res.elapsed_ms,
                                 stderr_tail=res.stderr.decode(errors="replace")[-500:])

        # persistent mode
        self.resume()  # in case the tournament suspended us between turns
        if self._proc is None or not self._proc.alive:
            self._spawn(game_id, game.players_view())  # respawn after crash/timeout
        if self._proc is None:
            return TurnOutcome(STATUS_ERROR, doc, reason="failed to start process")
        try:
            self._proc.send(turn_message(**fields))
        except (BrokenPipeError, OSError) as exc:
            self._kill_proc()
            return TurnOutcome(STATUS_ERROR, doc, reason=f"process died: {exc}")
        line = self._proc.recv(self.limits.time_limit_seconds)
        if line is None:
            was_alive = self._proc.alive
            self._kill_proc()
            status = STATUS_TIMEOUT if was_alive else STATUS_ERROR
            reason = "time limit exceeded" if was_alive else "process exited"
            return TurnOutcome(status, doc, reason=reason, stderr_tail=self._stderr_tail())
        try:
            kind, payload = parse_reply(line)
        except ProtocolError as exc:
            self._kill_proc()
            return TurnOutcome(STATUS_ERROR, doc, reason=str(exc), raw_stdout=line[:500])
        if kind == MSG_DRAW:
            return TurnOutcome(STATUS_DRAW, doc, raw_stdout=line[:500])
        board, hand = payload
        return classify_move(game, self.player_id, doc, board, hand, raw_stdout=line[:500])

    def _stderr_tail(self) -> str:
        return self._proc.stderr_tail() if self._proc else ""

    def suspend(self):
        """Stop this player's process (it is not their turn). Persistent mode
        only; per-turn mode has no process between turns. On Linux with cgroups
        this freezes the whole cgroup (catches setsid escapees); otherwise it
        SIGSTOPs the process group (works on macOS too)."""
        if self.mode != "persistent" or self._suspended:
            return
        if self._cgroup is not None and self._cgroup.active:
            self._cgroup.freeze()
        elif self._proc is not None and self._proc.alive:
            suspend_process_group(self._proc.proc.pid)
        self._suspended = True

    def resume(self):
        if not self._suspended:
            return
        if self._cgroup is not None and self._cgroup.active:
            self._cgroup.unfreeze()
        elif self._proc is not None and self._proc.alive:
            resume_process_group(self._proc.proc.pid)
        self._suspended = False

    def end_game(self, *, game_id: str, winner, scores):
        self.resume()  # a frozen process could not read game_over
        if self._proc is not None and self._proc.alive:
            try:
                self._proc.send(game_over_message(game_id=game_id, winner=winner, scores=scores))
                self._proc.wait_exit(grace=2.0)
            except (OSError, BrokenPipeError):
                pass
        self._kill_proc()
        if self._cgroup is not None:
            self._cgroup.destroy()
            self._cgroup = None
        if self._scratch is not None:
            shutil.rmtree(self._scratch, ignore_errors=True)
            self._scratch = None


class BotRunner:
    """In-process baseline player with the same runner interface (no limits)."""

    def __init__(self, player_id: str, fn):
        self.player_id = player_id
        self.fn = fn

    def begin_game(self, **kw):
        pass

    def take_turn(self, game: Game, game_id: str) -> TurnOutcome:
        doc = turn_doc_for(game, game_id, self.player_id, self._rules, self._limits_dict)
        reply = self.fn(doc)
        return classify_text(game, self.player_id, doc, json.dumps(reply))

    def bind(self, rules: dict, limits_dict: dict):
        self._rules = rules
        self._limits_dict = limits_dict

    def suspend(self):
        pass

    def resume(self):
        pass

    def end_game(self, **kw):
        pass


def smoke_test_submission(submission_dir, *, mode: str, limits: Limits, rules: dict,
                          limits_dict: dict, scratch_root: str,
                          time_limit_seconds: float = 30.0,
                          entrypoint=("bash", "run.sh")) -> tuple[bool, str]:
    """Probe-run a submission once in a throwaway sandbox, in the configured
    mode: per-turn gets one probe turn document on stdin; persistent gets
    init -> ready -> turn -> move/draw. Returns (ok, detail). Used at upload
    time so broken code is rejected with a clear error instead of timing out
    on every turn of every game."""
    if mode not in MODES:
        return False, f"unknown runner mode {mode!r}"
    scratch = make_scratch(scratch_root, "smoke")
    cg = make_cgroup("smoke", limits)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": scratch,
        "TMPDIR": scratch,
        "LANG": "C.UTF-8",
    }
    probe = dataclasses.replace(limits, time_limit_seconds=time_limit_seconds)
    fields = dict(game_id="smoke", turn=0, player_id="smoke", you_melded=False,
                  board=[], hand=["1R", "2R", "3R"],
                  players=[{"id": "smoke", "tiles_left": 3}],
                  rules=rules, limits=limits_dict)
    try:
        if mode == "per-turn":
            res = run_captured(list(entrypoint), cwd=submission_dir, env=env,
                               input_text=json.dumps(protocol._turn_doc(**fields)),
                               limits=probe, attach=cg.attach)
            if res.timed_out:
                return False, f"timed out after {time_limit_seconds:g}s on the probe turn"
            try:
                parse_player_output(res.stdout.decode(errors="replace"))
            except ProtocolError as exc:
                tail = res.stderr.decode(errors="replace")[-200:]
                return False, f"probe turn produced invalid output ({exc}); stderr: {tail}"
            return True, "ok"
        proc = _PersistentProc(list(entrypoint), cwd=submission_dir, env=env,
                               limits=probe, attach=cg.attach)
        try:
            proc.send(init_message(player_id="smoke", game_id="smoke",
                                   players=fields["players"], rules=rules,
                                   limits=limits_dict))
            reply = proc.recv(time_limit_seconds)
            if reply is None:
                tail = proc.stderr_tail()
                return False, (f"no ready reply within {time_limit_seconds:g}s"
                               + (f"; stderr: {tail}" if tail else ""))
            try:
                kind, _ = parse_reply(reply)
            except ProtocolError as exc:
                return False, f"bad init reply ({exc}): {reply[:200]}"
            if kind != MSG_READY:
                return False, f"expected ready, got {reply[:200]!r}"
            proc.send(turn_message(**fields))
            line = proc.recv(time_limit_seconds)
            if line is None:
                return False, f"no move reply within {time_limit_seconds:g}s"
            try:
                parse_reply(line)
            except ProtocolError as exc:
                return False, f"bad turn reply ({exc}): {line[:200]}"
            return True, "ok"
        finally:
            proc.kill()
    finally:
        cg.destroy()
        shutil.rmtree(scratch, ignore_errors=True)


def make_runner(player_id: str, source: tuple, *, mode: str, limits: Limits,
                rules: dict, limits_dict: dict, scratch_root: str,
                entrypoint=("bash", "run.sh"), warmup_time_limit_seconds: float = 60.0):
    """source is ("bot", fn) or ("submission", dir)."""
    kind, ref = source
    if kind == "bot":
        r = BotRunner(player_id, ref)
        r.bind(rules, limits_dict)
        return r
    return SubmissionRunner(player_id, ref, mode=mode, limits=limits, rules=rules,
                            scratch_root=scratch_root, entrypoint=entrypoint,
                            warmup_time_limit_seconds=warmup_time_limit_seconds)
