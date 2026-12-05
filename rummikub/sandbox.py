"""Process sandboxing: wall-clock timeout with process-group kill, output caps,
and — on Linux with cgroups v2 — hard core/memory/process caps per invocation.

On macOS (development machines) cgroups don't exist, so core/memory caps degrade
to a no-op and only the wall-clock kill and output caps are enforced. Production
runs on Linux, where all caps are hard.
"""
from __future__ import annotations

import os
import selectors
import shutil
import signal
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass

CGROUP_ROOT = "/sys/fs/cgroup"


@dataclass
class Limits:
    time_limit_seconds: float = 1.0
    max_cores: int = 8
    max_memory_mb: int = 512
    max_output_bytes: int = 65536
    max_processes: int = 64

    @classmethod
    def from_config(cls, cfg: dict) -> "Limits":
        raw = (cfg or {}).get("limits", {})
        return cls(
            time_limit_seconds=float(raw.get("time_limit_seconds", 1.0)),
            max_cores=int(raw.get("max_cores", 8)),
            max_memory_mb=int(raw.get("max_memory_mb", 512)),
            max_output_bytes=int(raw.get("max_output_bytes", 65536)),
            max_processes=int(raw.get("max_processes", 64)),
        )

    def as_dict(self) -> dict:
        return {
            "time_limit_seconds": self.time_limit_seconds,
            "max_cores": self.max_cores,
        }


@dataclass
class ProcResult:
    returncode: int | None
    timed_out: bool
    stdout: bytes
    stderr: bytes
    elapsed_ms: float


def kill_process_group(proc: subprocess.Popen):
    """Kill the whole process group (children, threads that forked, etc.)."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass


def suspend_process_group(pid: int):
    """SIGSTOP a whole process group — the process gets no CPU until resumed."""
    try:
        os.killpg(os.getpgid(pid), signal.SIGSTOP)
    except (ProcessLookupError, PermissionError):
        pass


def resume_process_group(pid: int):
    try:
        os.killpg(os.getpgid(pid), signal.SIGCONT)
    except (ProcessLookupError, PermissionError):
        pass


def run_captured(argv, *, cwd, env, input_text, limits: Limits, attach=None) -> ProcResult:
    """Run `argv` once, feeding `input_text` to stdin. Enforces the wall-clock
    limit (kill process group on expiry) and caps stored stdout/stderr at
    `limits.max_output_bytes` (keeps draining so the child can't block)."""
    start = time.monotonic()
    deadline = start + limits.time_limit_seconds
    proc = subprocess.Popen(
        argv, cwd=cwd, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
    )
    if attach is not None:
        try:
            attach(proc.pid)
        except Exception:
            pass
    try:
        proc.stdin.write(input_text.encode())
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass

    out, err = bytearray(), bytearray()
    cap = limits.max_output_bytes
    timed_out = False
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    sel.register(proc.stderr, selectors.EVENT_READ)
    open_streams = 2
    try:
        while open_streams > 0:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            events = sel.select(timeout=remaining)
            if not events:
                timed_out = True
                break
            for key, _ in events:
                try:
                    data = os.read(key.fileobj.fileno(), 65536)
                except OSError:
                    data = b""
                if not data:
                    sel.unregister(key.fileobj)
                    open_streams -= 1
                    continue
                buf = out if key.fileobj is proc.stdout else err
                if len(buf) < cap:
                    buf.extend(data[: cap - len(buf)])
    finally:
        sel.close()
    if timed_out:
        kill_process_group(proc)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        kill_process_group(proc)
        proc.wait(timeout=5)
    elapsed_ms = (time.monotonic() - start) * 1000
    return ProcResult(proc.returncode, timed_out, bytes(out), bytes(err), elapsed_ms)


def cgroups_v2_available() -> bool:
    return (
        os.path.isdir(CGROUP_ROOT)
        and os.path.exists(os.path.join(CGROUP_ROOT, "cgroup.controllers"))
        and os.access(CGROUP_ROOT, os.W_OK)
    )


class NullCgroup:
    """Best-effort no-op used where cgroups v2 is unavailable (e.g. macOS)."""

    active = False

    def __init__(self, label: str, limits: Limits):
        self.label = label

    def attach(self, pid: int):
        pass

    def freeze(self):
        pass

    def unfreeze(self):
        pass

    def destroy(self):
        pass


class Cgroup:
    """A cgroups-v2 cgroup with hard cpu/memory/pids caps."""

    active = True

    def __init__(self, label: str, limits: Limits):
        self.label = label
        _enable_controllers()
        self.path = os.path.join(CGROUP_ROOT, f"rummikub-{label}-{uuid.uuid4().hex[:8]}")
        os.makedirs(self.path)
        self._write("cpu.max", f"{limits.max_cores * 100000} 100000")
        self._write("memory.max", str(limits.max_memory_mb * 1024 * 1024))
        self._write("pids.max", str(limits.max_processes))

    def _write(self, name: str, value: str):
        with open(os.path.join(self.path, name), "w") as f:
            f.write(value)

    def attach(self, pid: int):
        with open(os.path.join(self.path, "cgroup.procs"), "w") as f:
            f.write(str(pid))

    def freeze(self):
        """cgroup v2 freezer: stops ALL processes in the cgroup, even ones that
        escaped the process group via setsid. This is the hard scheduling
        control used between turns in persistent mode."""
        self._write("cgroup.freeze", "1")

    def unfreeze(self):
        self._write("cgroup.freeze", "0")

    def destroy(self):
        kill = os.path.join(self.path, "cgroup.kill")
        if os.path.exists(kill):
            try:
                with open(kill, "w") as f:
                    f.write("1")
            except OSError:
                pass
            time.sleep(0.05)
        shutil.rmtree(self.path, ignore_errors=True)


_controllers_enabled = False


def _enable_controllers():
    """Enable cpu/memory/pids controllers in the root's subtree_control (once)."""
    global _controllers_enabled
    if _controllers_enabled:
        return
    try:
        with open(os.path.join(CGROUP_ROOT, "cgroup.subtree_control"), "w") as f:
            f.write("+cpu +memory +pids")
        _controllers_enabled = True
    except OSError:
        pass


def make_cgroup(label: str, limits: Limits):
    """Return a Cgroup on Linux with cgroups v2, else a NullCgroup (never raises)."""
    if cgroups_v2_available():
        try:
            return Cgroup(label, limits)
        except OSError:
            pass
    return NullCgroup(label, limits)


def make_scratch(root: str, label: str) -> str:
    """A fresh per-game writable scratch dir (becomes the child's HOME/TMPDIR)."""
    os.makedirs(root, exist_ok=True)
    return tempfile.mkdtemp(prefix=f"{label}-", dir=root)
