from __future__ import annotations

import os
from pathlib import Path

READY_FILE_ENV = "OOTP_TRACKER_READY_FILE"


def signal_launcher_ready(data_dir: Path) -> bool:
    """Write the launcher's one-shot ready signal without affecting app startup on failure."""
    raw_path = os.environ.get(READY_FILE_ENV, "").strip()
    if not raw_path:
        return False

    try:
        allowed_dir = (data_dir / "launcher").resolve()
        ready_path = Path(raw_path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return False

    if ready_path.parent != allowed_dir or not ready_path.name.startswith("ready-"):
        return False

    try:
        allowed_dir.mkdir(parents=True, exist_ok=True)
        ready_path.write_text("ready\n", encoding="utf-8")
    except OSError:
        return False
    return True
