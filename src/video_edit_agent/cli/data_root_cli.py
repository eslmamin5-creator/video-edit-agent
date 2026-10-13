"""`videoedit data-root`: where the product keeps its heavy, shared, per-machine data."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import typer
from rich.console import Console

from video_edit_agent.core import data_root as dr

app = typer.Typer(help="The shared data root: Remotion runtime, model and npm caches.", no_args_is_help=True)
console = Console(highlight=False, markup=False)


def dir_size(path: Path, limit_files: int = 400_000) -> int:
    total = 0
    n = 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                n += 1
                if n > limit_files:
                    return total
                try:
                    total += os.lstat(os.path.join(root, f)).st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _gb(n: float) -> str:
    return f"{n / 1e9:.2f} GB"


def _free(path: Path) -> str:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        u = shutil.disk_usage(p)
        return f"{_gb(u.free)} free of {_gb(u.total)}"
    except OSError:
        return "unknown"


def known_default_caches() -> dict[str, Path]:
    """Where tools would write if nothing redirected them (read-only inspection; used by the storage audit)."""
    home = Path.home()
    local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
    roaming = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    return {
        "npm cache (default)": local / "npm-cache" if os.name == "nt" else home / ".npm",
        "npm global (roaming)": roaming / "npm-cache",
        "Hugging Face cache (default)": home / ".cache" / "huggingface",
        "system TEMP": Path(os.environ.get("TEMP", os.environ.get("TMPDIR", "/tmp"))),
    }


@app.command("show")
def show() -> None:
    """Where the data root is, and where it came from."""
    root = dr.resolve()
    console.print(f"data root   {root.path}   [{root.source}]")
    console.print(f"config file {dr.config_path()}")
    console.print(f"free        {_free(root.path)}")
    for kind in ("npm", "models", "browser", "tmp"):
        console.print(f"cache/{kind.ljust(7)} {root.cache(kind)}")
    console.print(f"runtime     {root.remotion_runtime}")


@app.command("set")
def set_(path: Path = typer.Argument(..., help="Folder for the shared data (created if missing).")) -> None:  # noqa: B008
    """Choose the shared data root (persisted). Existing installs are not moved or deleted."""
    root = dr.set_data_root(path)
    console.print(f"data root set to {root.path}")
    console.print(f"saved in {dr.config_path()}")


@app.command("audit")
def audit() -> None:
    """Sizes and free space of the data root, the tool default caches and the system temp. Reads only."""
    root = dr.resolve()
    console.print(f"data root {root.path}  [{root.source}]  {_free(root.path)}")
    for label, p in (("runtime", root.runtime), ("cache/npm", root.cache("npm")), ("cache/models", root.cache("models")),
                     ("cache/browser", root.cache("browser")), ("cache/tmp", root.cache("tmp"))):
        console.print(f"  {label.ljust(14)} {_gb(dir_size(p)).rjust(10)}  {p}")
    sysdrive = Path(os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else Path("/")
    console.print(f"system drive {sysdrive}  {_free(sysdrive)}")
    for label, p in known_default_caches().items():
        if p.exists():
            console.print(f"  {label.ljust(30)} {_gb(dir_size(p)).rjust(10)}  {p}")


__all__ = ["app", "dir_size", "known_default_caches"]
