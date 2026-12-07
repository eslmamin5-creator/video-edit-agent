"""Shared, project-local runtime discovery for the HyperFrames backend (GSAP + the npm cache).

Git worktrees of one project each have their own checkout but should share ONE runtime/cache: the `.runtime/` folder
is git-ignored, so a fresh worktree never has it. Discovery therefore looks, in order, at

1. an explicit override (`VEA_RUNTIME_DIR`; the older `VEA_GSAP_PATH` / `VEA_HF_CACHE` keep working),
2. `<start>/.runtime`, then the `.runtime` of the checkout this PACKAGE was imported from (not the cwd), 3. the `.runtime` of the checkout the worktree belongs to (found through `git rev-parse --git-common-dir`),
4. the `.runtime` of any ancestor directory (the `.claude/worktrees/<name>` layout, when git is not usable).

Nothing here hard-codes a path, requires a global install, or downloads anything on its own: a missing piece is
REPORTED (`runtime_report`), and `ensure_gsap` only installs after the caller states the user approved it.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

RUNTIME_DIRNAME = ".runtime"
RUNTIME_ENV = "VEA_RUNTIME_DIR"
GSAP_ENV = "VEA_GSAP_PATH"
HF_CACHE_ENV = "VEA_HF_CACHE"
GSAP_VERSION = "3.12.5"
_GSAP_REL = Path("vendor") / "gsap" / "node_modules" / "gsap" / "dist" / "gsap.min.js"
_MAX_ANCESTORS = 8


def _git_common_dir(start: Path) -> Path | None:
    """The shared `.git` directory of the repository `start` belongs to (None when git is missing or `start` is not in
    a repository). Isolated so tests can replace it."""
    git = shutil.which("git")
    if git is None:
        return None
    try:
        r = subprocess.run(
            [git, "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=str(start),
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = r.stdout.strip()
    return Path(out) if r.returncode == 0 and out else None


def common_checkout_root(start: Path | None = None) -> Path | None:
    """The main checkout this worktree belongs to (its working directory), or None."""
    common = _git_common_dir(Path(start or Path.cwd()))
    if common is None:
        return None
    return common.parent if common.name == ".git" else None


def package_checkout_root(module_file: Path | str | None = None) -> Path | None:
    """The source/editable checkout this package was imported from (the folder holding `src/` and `pyproject.toml`),
    found from the installed package's own location -- never from the current directory. None for a wheel install.
    The module must live UNDER `<checkout>/src`: a wheel installed into a project's own venv sits next to that
    project's pyproject.toml and src/, and must not be mistaken for a checkout of this package."""
    here = Path(module_file or __file__).resolve()
    for parent in list(here.parents)[:6]:
        if (parent / "pyproject.toml").is_file() and (parent / "src").is_dir():
            try:
                here.relative_to((parent / "src").resolve())
            except ValueError:
                continue
            return parent
    return None


def candidate_runtime_dirs(start: Path | None = None) -> list[Path]:
    """Every place a runtime may live, most specific first, de-duplicated. Existence is NOT checked here.

    1. `VEA_RUNTIME_DIR` (explicit),
    2. `<start>/.runtime` (a project-local runtime, when one is intentionally present; `start` defaults to the cwd),
    3. the package's own checkout `.runtime` and the main checkout it belongs to (a worktree shares its parent's),
    4. the main checkout / ancestors of `start` (the project may itself live in a worktree).
    The user's current directory only ADDS candidates; the package location alone is enough to find the runtime."""
    base = Path(start or Path.cwd()).resolve()
    out: list[Path] = []
    env = os.environ.get(RUNTIME_ENV)
    if env:
        out.append(Path(env))
    out.append(base / RUNTIME_DIRNAME)
    pkg = package_checkout_root()
    if pkg is not None:
        out.append(pkg / RUNTIME_DIRNAME)
        pkg_main = common_checkout_root(pkg)
        if pkg_main is not None:
            out.append(pkg_main / RUNTIME_DIRNAME)
    root = common_checkout_root(base)
    if root is not None:
        out.append(root / RUNTIME_DIRNAME)
    for parent in list(base.parents)[:_MAX_ANCESTORS]:
        out.append(parent / RUNTIME_DIRNAME)
    seen: set[Path] = set()
    return [p for p in out if not (p in seen or seen.add(p))]


def resolve_runtime_root(start: Path | None = None) -> Path:
    """The first existing runtime directory; when none exists, where a runtime SHOULD be created (the shared
    checkout's, so every worktree reuses it), without creating anything."""
    cands = candidate_runtime_dirs(start)
    for c in cands:
        if c.is_dir():
            return c
    base = Path(start or Path.cwd()).resolve()
    pkg = package_checkout_root()
    root = common_checkout_root(base) or (common_checkout_root(pkg) if pkg is not None else None) or pkg
    if root is not None:
        return root / RUNTIME_DIRNAME
    if os.environ.get(RUNTIME_ENV):
        return cands[0]
    # Installed user mode: no checkout to hold a runtime, so one fixed per-user location (never the cwd).
    from video_edit_agent.product.home import installed_runtime_dir

    return installed_runtime_dir()


def find_gsap(start: Path | None = None) -> Path | None:
    """A local `gsap.min.js` (never a CDN). Order: the runtime override's copy, the legacy explicit file, then every
    other discovered runtime."""
    override = os.environ.get(RUNTIME_ENV)
    if override and (Path(override) / _GSAP_REL).is_file():
        return Path(override) / _GSAP_REL
    explicit = os.environ.get(GSAP_ENV)
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    for d in candidate_runtime_dirs(start):
        p = d / _GSAP_REL
        if p.is_file():
            return p
    return None


def hyperframes_cache(start: Path | None = None) -> Path:
    """The npm cache the pinned HyperFrames CLI is fetched into (never the global cache)."""
    env = os.environ.get(HF_CACHE_ENV)
    if env:
        return Path(env)
    return resolve_runtime_root(start) / "hyperframes-cache"


@dataclass
class RuntimeReport:
    root: Path
    gsap: Path | None
    missing: list[str] = field(default_factory=list)  # human-readable, actionable
    system_missing: list[str] = field(default_factory=list)  # needs the user to install software

    @property
    def ok(self) -> bool:
        return not self.missing and not self.system_missing


def runtime_report(start: Path | None = None) -> RuntimeReport:
    """What is and is not available. Never installs anything."""
    rep = RuntimeReport(root=resolve_runtime_root(start), gsap=find_gsap(start))
    for tool in ("node", "npx"):
        if shutil.which(tool) is None:
            rep.system_missing.append(f"{tool} is not installed (install Node.js yourself; this tool will not do it)")
    if rep.gsap is None:
        rep.missing.append(f"gsap.min.js not found in any runtime; run the approved setup to install it under {rep.root}")
    return rep


def ensure_gsap(start: Path | None = None, *, approved: bool = False) -> Path | None:
    """Installs GSAP into the shared project-local runtime, but ONLY when `approved` (the user said yes). Without
    approval this just returns what is already there."""
    found = find_gsap(start)
    if found is not None or not approved:
        return found
    npm = shutil.which("npm")
    if npm is None:
        return None
    target = resolve_runtime_root(start) / "vendor" / "gsap"
    target.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [npm, "install", "--prefix", str(target), "--no-audit", "--no-fund", f"gsap@{GSAP_VERSION}"],
            capture_output=True, text=True, timeout=300, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return find_gsap(start)


__all__ = [
    "GSAP_ENV",
    "HF_CACHE_ENV",
    "RUNTIME_ENV",
    "RuntimeReport",
    "candidate_runtime_dirs",
    "common_checkout_root",
    "ensure_gsap",
    "find_gsap",
    "hyperframes_cache",
    "package_checkout_root",
    "resolve_runtime_root",
    "runtime_report",
]
