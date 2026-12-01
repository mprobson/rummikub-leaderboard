"""Store a student submission: validate, persist to the DB, extract to disk."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

PY_WRAPPER_RUN_SH = '#!/usr/bin/env bash\nexec python3 "$(cd "$(dirname "$0")" && pwd)/player.py"\n'


def store_submission(cfg: dict, db, student_id: int, filename: str, data: bytes) -> int:
    """Returns the new submission id (and makes it the active one).

    A single `.py` file is auto-wrapped in a generated run.sh; anything else is
    treated as a zip that must contain run.sh at its root.
    Raises ValueError on a bad submission.
    """
    if not filename:
        raise ValueError("missing filename")
    if not (filename.endswith(".py") or filename.endswith(".zip")):
        raise ValueError("submission must be a .zip (with run.sh) or a single .py file")
    sub_id = db.add_submission(student_id, filename, data)
    dest = Path(cfg["paths"]["submissions_dir"]) / str(student_id) / str(sub_id)
    dest.mkdir(parents=True, exist_ok=True)
    if filename.endswith(".py"):
        (dest / "player.py").write_bytes(data)
        (dest / "run.sh").write_text(PY_WRAPPER_RUN_SH)
    else:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                z.extractall(dest)
        except zipfile.BadZipFile as exc:
            raise ValueError(f"not a valid zip: {exc}") from exc
        if not (dest / "run.sh").exists():
            raise ValueError("zip must contain run.sh at its root")
    return sub_id
