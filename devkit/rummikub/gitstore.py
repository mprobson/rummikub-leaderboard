"""Per-student bare git repos: the history of record for submissions.

Each student gets a bare repo at <repos_dir>/<name>.git. Every accepted
submission (web upload, CLI, or later git push) is committed to refs/heads/main
via git plumbing (no working clone). The web UI and CLI read history/diffs
from these repos with plain `git log` / `git diff`; the instructor can also
inspect them directly on the server.

All functions tolerate a missing `git` binary (return None / []), so the
tournament keeps working without git installed.
"""
from __future__ import annotations

import fcntl
import os
import re
import shutil
import subprocess

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")

MAX_DIFF_BYTES = 200_000

# git's well-known empty tree object
EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _git() -> str | None:
    return shutil.which("git")


def repos_dir(cfg: dict) -> str:
    return cfg["paths"].get("repos_dir", "repos")


def repo_path(cfg: dict, student_name: str) -> str:
    if not _NAME_RE.match(student_name or ""):
        raise ValueError(f"invalid student name for repo: {student_name!r}")
    # absolute: callers run git with different cwds, and GIT_INDEX_FILE must
    # not resolve relative to a staging dir
    return os.path.abspath(os.path.join(repos_dir(cfg), f"{student_name}.git"))


def _run(args, *, env=None, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, env=env, cwd=cwd)


def _ensure_repo(repo: str):
    if not os.path.exists(os.path.join(repo, "HEAD")):
        os.makedirs(os.path.dirname(repo), exist_ok=True)
        _run(["git", "init", "--bare", repo])
        _run(["git", "--git-dir", repo, "symbolic-ref", "HEAD", "refs/heads/main"])


def commit_tree(cfg: dict, student_name: str, src_dir: str, message: str,
                when: float | None = None) -> str | None:
    """Commit the file tree at `src_dir` to refs/heads/main of the student's
    bare repo; returns the commit sha (None if git is unavailable or fails).
    `when` (epoch seconds) sets the author/committer date — used by the
    backfill tool to preserve original upload times."""
    if not _git():
        return None
    repo = repo_path(cfg, student_name)
    # src_dir must be absolute: it is used both as subprocess cwd and as
    # --work-tree, and a relative path would resolve twice (cwd-relative
    # work-tree under a cwd already inside it) -> silently empty trees
    src_dir = os.path.abspath(src_dir)
    lock_path = repo + ".lock"
    os.makedirs(os.path.dirname(repo), exist_ok=True)
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            _ensure_repo(repo)
            env = dict(
                os.environ,
                GIT_DIR=repo,
                GIT_INDEX_FILE=repo + ".tmp-index",
                GIT_AUTHOR_NAME="Rummikub",
                GIT_AUTHOR_EMAIL="rummikub@localhost",
                GIT_COMMITTER_NAME="Rummikub",
                GIT_COMMITTER_EMAIL="rummikub@localhost",
            )
            if when is not None:
                stamp = f"@{int(when)} +0000"
                env["GIT_AUTHOR_DATE"] = stamp
                env["GIT_COMMITTER_DATE"] = stamp
            head = _run(["git", "--git-dir", repo, "rev-parse", "--verify", "HEAD"])
            if head.returncode == 0:
                # seed the temp index from HEAD so `add -A` also stages deletions
                _run(["git", "--git-dir", repo, "read-tree", head.stdout.strip()], env=env)
            add = _run(["git", "--git-dir", repo, "--work-tree", src_dir, "add", "-A", "."],
                       env=env, cwd=src_dir)
            if add.returncode != 0:
                return None  # never commit an empty tree because add failed
            tree = _run(["git", "--git-dir", repo, "write-tree"], env=env)
            if tree.returncode != 0:
                return None
            if tree.stdout.strip() == EMPTY_TREE_SHA and os.listdir(src_dir):
                return None  # src has files but nothing was staged — refuse
            args = ["git", "--git-dir", repo, "commit-tree", tree.stdout.strip(), "-m", message]
            if head.returncode == 0:
                args += ["-p", head.stdout.strip()]
            commit = _run(args, env=env)
            if commit.returncode != 0:
                return None
            sha = commit.stdout.strip()
            _run(["git", "--git-dir", repo, "update-ref", "refs/heads/main", sha])
            return sha
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            try:
                os.unlink(repo + ".tmp-index")
            except OSError:
                pass


def history(cfg: dict, student_name: str, limit: int = 200) -> list[dict]:
    """Commits on main, newest first: [{'sha', 'time', 'subject'}, ...]."""
    if not _git():
        return []
    repo = repo_path(cfg, student_name)
    if not os.path.exists(os.path.join(repo, "HEAD")):
        return []
    out = _run(["git", "--git-dir", repo, "log", f"--max-count={limit}",
                "--format=%H%x1f%ct%x1f%s", "main"])
    if out.returncode != 0:
        return []
    rows = []
    for line in out.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 3:
            rows.append({"sha": parts[0], "time": int(parts[1]), "subject": parts[2]})
    return rows


def diff(cfg: dict, student_name: str, sha_a: str, sha_b: str) -> dict | None:
    """Unified diff + stat between two commits; patch capped at MAX_DIFF_BYTES.
    Returns {'stat': str, 'patch': str, 'truncated': bool} or None on error."""
    if not _git():
        return None
    repo = repo_path(cfg, student_name)
    stat = _run(["git", "--git-dir", repo, "diff", "--stat", sha_a, sha_b])
    patch = _run(["git", "--git-dir", repo, "diff", sha_a, sha_b])
    if stat.returncode != 0 or patch.returncode != 0:
        return None
    text = patch.stdout
    truncated = len(text) > MAX_DIFF_BYTES
    if truncated:
        text = text[:MAX_DIFF_BYTES] + "\n... (diff truncated)\n"
    return {"stat": stat.stdout, "patch": text, "truncated": truncated}
