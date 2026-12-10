"""Store a student submission: validate, smoke-test, persist to the DB, extract."""
from __future__ import annotations

import io
import logging
import shutil
import tempfile
import zipfile
from pathlib import Path

log = logging.getLogger(__name__)

from . import gitstore
from .runner import smoke_test_submission
from .sandbox import Limits

PY_WRAPPER_RUN_SH = '#!/usr/bin/env bash\nexec python3 "$(cd "$(dirname "$0")" && pwd)/player.py"\n'


def _is_junk(name: str) -> bool:
    """macOS Finder artifacts: __MACOSX/, AppleDouble ._* files, .DS_Store."""
    return any(p == "__MACOSX" or p.startswith("._") or p == ".DS_Store"
               for p in name.split("/"))


def _safe_relpath(name: str, prefix: str) -> str | None:
    """Strip the wrapper prefix and normalize; reject absolute paths and '..'."""
    rel = name[len(prefix):] if prefix else name
    parts = []
    for p in rel.split("/"):
        if p in ("", "."):
            continue
        if p == ".." or (len(p) > 1 and p[1] == ":"):
            raise ValueError(f"zip contains an unsafe path: {name!r}")
        parts.append(p)
    return "/".join(parts) if parts else None


def _extract_zip(data: bytes, dest: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = [i.filename for i in z.infolist() if not i.is_dir() and not _is_junk(i.filename)]
        prefix = ""
        if "run.sh" not in files:
            # Auto-unwrap a single top-level folder (e.g. macOS Finder zips a
            # folder as folder/... instead of putting the files at the root).
            tops = {n.split("/")[0] for n in files}
            if len(tops) == 1 and f"{next(iter(tops))}/run.sh" in files:
                prefix = next(iter(tops)) + "/"
        dest_resolved = dest.resolve()
        for info in z.infolist():
            if info.is_dir() or _is_junk(info.filename):
                continue
            rel = _safe_relpath(info.filename, prefix)
            if rel is None:
                continue
            target = (dest / rel).resolve()
            if dest_resolved != target and dest_resolved not in target.parents:
                raise ValueError(f"zip contains an unsafe path: {info.filename!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _smoke_test(cfg: dict, staging: Path):
    """Probe-run the staged submission once (generous budget) so broken code is
    rejected at upload with a clear error instead of timing out in games."""
    sub_cfg = cfg.get("submission", {})
    if not sub_cfg.get("smoke_test", True):
        return
    limits = Limits.from_config(cfg)
    ok, detail = smoke_test_submission(
        str(staging),
        mode=cfg["runner"].get("mode", "per-turn"),
        limits=limits,
        rules={"initial_meld_minimum": int(cfg["tournament"].get("initial_meld_minimum", 30))},
        limits_dict=limits.as_dict(),
        scratch_root=cfg["paths"].get("scratch_dir", "data/scratch"),
        time_limit_seconds=float(sub_cfg.get("smoke_test_time_limit_seconds", 30)),
        entrypoint=tuple(sub_cfg.get("entrypoint", ["bash", "run.sh"])),
    )
    if not ok:
        raise ValueError(
            f"smoke test failed: {detail}. Fix run.sh so it answers one probe "
            "turn (read JSON on stdin, print one JSON move) and resubmit."
        )


def store_submission(cfg: dict, db, student_id: int, filename: str, data: bytes, *,
                     source: str = "web", note: str = "") -> int:
    """Returns the new submission id (and makes it the active one).

    A single `.py` file is auto-wrapped in a generated run.sh; anything else is
    treated as a zip that must contain run.sh at its root (a single top-level
    wrapper folder is unwrapped automatically; __MACOSX junk is ignored).
    The staged code is smoke-tested before it is accepted, then committed to
    the student's git history repo (gitstore; best-effort if git is missing).
    Raises ValueError on a bad submission (nothing is stored in that case).
    """
    if not filename:
        raise ValueError("missing filename")
    if not (filename.endswith(".py") or filename.endswith(".zip")):
        raise ValueError("submission must be a .zip (with run.sh) or a single .py file")
    subs_root = Path(cfg["paths"]["submissions_dir"])
    subs_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=subs_root))
    try:
        if filename.endswith(".py"):
            (staging / "player.py").write_bytes(data)
            (staging / "run.sh").write_text(PY_WRAPPER_RUN_SH)
        else:
            try:
                _extract_zip(data, staging)
            except zipfile.BadZipFile as exc:
                raise ValueError(f"not a valid zip: {exc}") from exc
            if not (staging / "run.sh").exists():
                raise ValueError(
                    "zip must contain run.sh at its root — select the files themselves "
                    "when zipping, not the enclosing folder (a single top-level folder "
                    "is fine, it gets unwrapped automatically)"
                )
        _smoke_test(cfg, staging)
        name = db.student_name(student_id) or str(student_id)
        try:
            sha = gitstore.commit_tree(cfg, name, str(staging), f"submission ({source}, {filename})")
        except Exception as exc:
            # git history is best-effort; never block a valid submission — but
            # say so loudly, otherwise history silently goes missing (this is
            # how a server ends up with submissions but no git_commit)
            log.warning("git history commit failed for student %s (%s): %s",
                        name, filename, exc, exc_info=True)
            sha = None
        sub_id = db.add_submission(student_id, filename, data, source=source,
                                   note=note, git_commit=sha)
        dest = subs_root / str(student_id) / str(sub_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging), str(dest))
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return sub_id
