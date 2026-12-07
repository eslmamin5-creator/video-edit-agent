"""The product's own per-user folder: where it remembers the last project and keeps installed-mode runtime data.

It never touches the OS TEMP/TMP. `VIDEOEDIT_HOME` overrides the location (tests, portable installs).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HOME_ENV = "VIDEOEDIT_HOME"
_LAST = "last_project.json"


def user_data_dir() -> Path:
    env = os.environ.get(HOME_ENV, "").strip()
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "video-edit-agent"


def installed_runtime_dir() -> Path:
    """Runtime root of an installed package (there is no checkout to hold a `.runtime`)."""
    return user_data_dir() / "runtime"


def remember_project(folder: Path | str, source: str | None = None) -> None:
    """Best effort: a failure to remember must never break a command."""
    try:
        d = user_data_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / _LAST).write_text(
            json.dumps({"folder": str(Path(folder).resolve()), "source": source}, ensure_ascii=False), encoding="utf-8",
        )
    except OSError:
        pass


def last_project() -> dict | None:
    try:
        data = json.loads((user_data_dir() / _LAST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and data.get("folder") and Path(data["folder"]).is_dir():
        return data
    return None


__all__ = ["HOME_ENV", "installed_runtime_dir", "last_project", "remember_project", "user_data_dir"]
