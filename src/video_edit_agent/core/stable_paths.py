"""Persisted paths that mean the same thing whatever the shell's working directory is.

A path that belongs to the project (inside `base`) is stored project-relative, in POSIX form. A path outside it is
stored as a normalized absolute path (an explicit external reference). Nothing relative to the current directory is
ever stored. Reading reverses this: a relative stored path is anchored at `base`, never at the current directory.
"""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath


def _norm(path: Path | str) -> Path:
    """Absolute and normalized as of NOW (a relative input is anchored at the current directory, once, here)."""
    return Path(os.path.abspath(os.fspath(path)))


def persist_path(path: Path | str, base: Path | str) -> str:
    """Project-relative POSIX text when `path` is inside `base`, else the normalized absolute path (POSIX slashes)."""
    p, b = _norm(path), _norm(base)
    try:
        return p.relative_to(b).as_posix()
    except ValueError:
        return p.as_posix()


def is_persisted_absolute(text: str) -> bool:
    return PurePosixPath(text).is_absolute() or PureWindowsPath(text).is_absolute()


def resolve_persisted(text: str, base: Path | str) -> Path:
    """The usable location of a stored path: absolute stays, relative is anchored at `base`.

    A legacy relative value (written by older versions relative to some unknown directory) that does not exist under
    `base` is returned untouched so existing projects keep opening."""
    if is_persisted_absolute(text):
        return Path(text)
    candidate = _norm(Path(base) / PureWindowsPath(text).as_posix())
    if candidate.exists():
        return candidate
    legacy = Path(text)
    return legacy if legacy.exists() else candidate


__all__ = ["is_persisted_absolute", "persist_path", "resolve_persisted"]
