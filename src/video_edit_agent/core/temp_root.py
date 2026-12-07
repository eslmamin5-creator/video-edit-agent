"""Product-specific scratch space for heavy subprocesses (Remotion frame extraction, FFmpeg, browser).

Remotion writes every extracted source frame into the process temp folder. On a machine whose system drive is
nearly full that fails mid-render with a misleading "Failed to fetch ... low disk space" error. The user must not
have to know that, so the product owns a temp root and hands it to the child processes explicitly.

Resolution order (first hit wins):
  1. `VIDEOEDIT_TEMP_ROOT` environment variable,
  2. `temp_root` in the layered config (user config or the project's `edit/config.yaml`),
  3. `<edit dir>/cache/tmp` of the project being edited (the same drive as the media, which must hold it anyway),
  4. `<system temp>/video-edit-agent`.

Nothing here ever mutates this process's environment, and the system TEMP/TMP are never changed: the override is
built as a COPY of the environment and given to the child processes only.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

TEMP_ENV = "VIDEOEDIT_TEMP_ROOT"
MIN_FREE_BYTES = 512 * 1024 * 1024  # never worth starting a render below this, whatever the estimate says
_WARN_FACTOR = 1.5  # warn below estimate x 1.5 ...
_FAIL_FACTOR = 0.5  # ... and refuse below estimate x 0.5 (obviously insufficient)


@dataclass(frozen=True)
class TempRoot:
    path: Path
    source: str  # "env" | "config" | "project" | "system"

    def free_bytes(self) -> int | None:
        return free_bytes(self.path)

    def describe(self) -> str:
        free = self.free_bytes()
        gb = f", {free / 1024 ** 3:.1f} GB free" if free is not None else ""
        return f"{self.path}  [{self.source}{gb}]"


def free_bytes(path: Path) -> int | None:
    """Free bytes on the volume that holds `path` (or its nearest existing parent). None when unknown."""
    p = Path(path)
    for cand in [p, *p.parents]:
        if cand.exists():
            try:
                return shutil.disk_usage(cand).free
            except OSError:
                return None
    return None


def resolve_temp_root(*, config=None, edit_dir: Path | str | None = None) -> TempRoot:
    """Where scratch files for this run go. Pure resolution: nothing is created."""
    env = os.environ.get(TEMP_ENV, "").strip()
    if env:
        return TempRoot(Path(env).expanduser(), "env")
    cfg_value = getattr(config, "temp_root", None) if config is not None else None
    if cfg_value:
        return TempRoot(Path(str(cfg_value)).expanduser(), "config")
    if edit_dir is not None:
        return TempRoot(Path(edit_dir) / "cache" / "tmp", "project")
    return TempRoot(Path(tempfile.gettempdir()) / "video-edit-agent", "system")


def subprocess_env(root: TempRoot | Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """A COPY of the environment with TEMP/TMP/TMPDIR pointing at the product temp root (created on demand).
    The caller's own environment (and so the user's Windows TEMP/TMP) is left exactly as it was."""
    path = root.path if isinstance(root, TempRoot) else Path(root)
    path.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ if base is None else base)
    for var in ("TEMP", "TMP", "TMPDIR"):
        env[var] = str(path)
    from video_edit_agent.core import data_root

    return data_root.apply_cache_env(env)  # npm / model / browser caches live under the product data root too


@dataclass
class DiskCheck:
    ok: bool            # False: refuse to start
    warning: str | None  # set when it may fit but is tight
    free: int | None
    needed: int

    @property
    def message(self) -> str | None:
        return None if self.ok and self.warning is None else self.warning


def estimate_render_bytes(*, frames: int, width: int, height: int, scale: float = 1.0) -> int:
    """Rough scratch need of a Remotion render: extracted source frames at composition size. Deliberately a coarse
    figure (about half a byte per pixel per frame) with a floor, only used to catch an OBVIOUSLY full disk."""
    per_frame = max(1, int(width * scale)) * max(1, int(height * scale)) * 0.5
    return max(MIN_FREE_BYTES, int(frames * per_frame))


def check_disk_space(root: TempRoot | Path, needed: int) -> DiskCheck:
    path = root.path if isinstance(root, TempRoot) else Path(root)
    free = free_bytes(path)
    if free is None:
        return DiskCheck(True, None, None, needed)
    where = f"the temp folder {path}"
    need_gb, free_gb = needed / 1024 ** 3, free / 1024 ** 3
    if free < max(MIN_FREE_BYTES, needed * _FAIL_FACTOR):
        return DiskCheck(
            False,
            f"Not enough disk space in {where}: {free_gb:.1f} GB free, this render needs about {need_gb:.1f} GB. "
            f"Free some space or point {TEMP_ENV} (or `temp_root` in the config) at a bigger drive.",
            free, needed,
        )
    if free < needed * _WARN_FACTOR:
        return DiskCheck(
            True,
            f"Disk space is tight in {where}: {free_gb:.1f} GB free, this render needs about {need_gb:.1f} GB. "
            f"If it fails, set {TEMP_ENV} to a folder on a bigger drive.",
            free, needed,
        )
    return DiskCheck(True, None, free, needed)


__all__ = [
    "MIN_FREE_BYTES", "TEMP_ENV", "DiskCheck", "TempRoot", "check_disk_space", "estimate_render_bytes",
    "free_bytes", "resolve_temp_root", "subprocess_env",
]
