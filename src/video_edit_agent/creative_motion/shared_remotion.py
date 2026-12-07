"""One shared, versioned Remotion install per machine, linked into every creative workspace.

A workspace used to run `npm install` on its own: ~400 MB of node_modules per project. Now the dependency set a
workspace declares (its `package.json`) names a TOOLCHAIN VERSION, and that version is installed once under

    <data_root>/runtime/remotion/<toolchain-version>/node_modules

A workspace gets a directory link (`workspace/node_modules` -> that folder), so Remotion's CLI, its bundler and
every `import` resolve exactly as they would from a local install, and a second project costs no download and no
disk. A workspace that already holds a REAL local `node_modules` (made before this) is left alone and keeps using it.

Nothing here deletes anything.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from video_edit_agent.core import data_root as data_root_mod

TOOLCHAIN_FILE = "toolchain.json"


class SharedRuntimeError(Exception):
    """The shared runtime could not be installed or linked; the message is meant to be shown to the user."""


@dataclass(frozen=True)
class Toolchain:
    version: str  # e.g. "tc-1a2b3c4d5e"
    dependencies: dict
    dev_dependencies: dict


def read_package(workspace: Path) -> dict:
    try:
        return json.loads((Path(workspace) / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def toolchain_for(workspace_or_package: Path | dict) -> Toolchain:
    """The toolchain version is a hash of the declared dependency set: two workspaces that declare the same
    dependencies share one install; a changed dependency range is a different (new) toolchain."""
    pkg = workspace_or_package if isinstance(workspace_or_package, dict) else read_package(workspace_or_package)
    deps = dict(sorted((pkg.get("dependencies") or {}).items()))
    dev = dict(sorted((pkg.get("devDependencies") or {}).items()))
    digest = hashlib.sha256(json.dumps({"d": deps, "v": dev}, sort_keys=True).encode()).hexdigest()[:10]
    return Toolchain(f"tc-{digest}", deps, dev)


def runtime_dir(tc: Toolchain, *, root: Path | None = None) -> Path:
    base = Path(root) if root is not None else data_root_mod.resolve().remotion_runtime
    return base / tc.version


def node_modules_of(tc: Toolchain, *, root: Path | None = None) -> Path:
    return runtime_dir(tc, root=root) / "node_modules"


def _cli_in(node_modules: Path) -> Path | None:
    for name in ("remotion.cmd", "remotion"):
        p = node_modules / ".bin" / name
        if p.exists():
            return p
    return None


def is_installed(tc: Toolchain, *, root: Path | None = None) -> bool:
    return _cli_in(node_modules_of(tc, root=root)) is not None


def link_kind(workspace: Path) -> str:
    """"shared" (a link into the shared runtime), "local" (a real node_modules folder, or a link that points
    somewhere else, such as a project's own backup: both are left exactly as they are) or "none"."""
    nm = Path(workspace) / "node_modules"
    if not (nm.exists() or nm.is_symlink() or _is_junction(nm)):
        return "none"
    if not (nm.is_symlink() or _is_junction(nm)):
        return "local"
    try:
        target = nm.resolve()
        if target.is_relative_to(data_root_mod.resolve().runtime.resolve()):
            return "shared"
    except (OSError, ValueError):
        pass
    return "local"


def _is_junction(p: Path) -> bool:
    """A Windows directory junction (a reparse point that `is_symlink` does not report on older Pythons)."""
    try:
        attrs = getattr(os.lstat(str(p)), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


def _make_link(target: Path, link: Path) -> None:
    if sys.platform == "win32":
        try:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
            return
        except (ImportError, OSError, AttributeError):
            r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True, check=False)
            if r.returncode != 0:
                raise SharedRuntimeError(f"Could not link the shared runtime: {(r.stderr or r.stdout).strip()}")
            return
    os.symlink(target, link, target_is_directory=True)


def link_workspace(workspace: Path, tc: Toolchain, *, root: Path | None = None) -> str:
    """Makes `workspace/node_modules` resolve to the shared install. Returns "shared" | "local".
    A real local node_modules is never replaced or removed."""
    ws = Path(workspace)
    kind = link_kind(ws)
    if kind == "local":
        return "local"
    target = node_modules_of(tc, root=root)
    if not target.is_dir():
        raise SharedRuntimeError("The shared runtime is not installed yet.")
    nm = ws / "node_modules"
    if kind == "shared":
        try:
            if nm.resolve() == target.resolve():
                return "shared"
        except OSError:
            pass
        if nm.is_symlink():
            nm.unlink()
        else:
            os.rmdir(nm)  # a junction: removing the link never touches its target
    ws.mkdir(parents=True, exist_ok=True)
    _make_link(target, nm)
    return "shared"


BACKUP_NAME = "_runtime_backup"
MIGRATION_FILE = "migration.json"


@dataclass
class MigrationPlan:
    workspace: Path
    toolchain: str
    previous: str  # "directory" (a real local node_modules) | "link" (a link elsewhere) | "shared" | "none"
    previous_target: str | None  # where a previous link pointed (it stays where it is)
    local_version: str | None
    shared_version: str | None
    backup_dir: Path
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


def _package_version(node_modules: Path, name: str) -> str | None:
    try:
        return json.loads((Path(node_modules) / name / "package.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        return None


def plan_migration(workspace: Path, creative_dir: Path, *, root: Path | None = None) -> MigrationPlan:
    """What switching a workspace to the shared runtime would do, and whether it is safe. Changes nothing."""
    ws = Path(workspace)
    tc = toolchain_for(ws)
    nm = ws / "node_modules"
    problems: list[str] = []
    kind = link_kind(ws)
    previous, target = "none", None
    if kind == "shared":
        previous = "shared"
    elif kind == "local":
        if nm.is_symlink() or _is_junction(nm):
            previous = "link"
            try:
                target = str(nm.resolve())
            except OSError:
                target = None
        else:
            previous = "directory"
    shared_nm = node_modules_of(tc, root=root)
    if not (ws / "package.json").is_file():
        problems.append("The workspace has no package.json.")
    if not is_installed(tc, root=root):
        problems.append("The shared runtime for this toolchain is not installed (nothing is downloaded here).")
    local_v = _package_version(nm, "remotion") if previous in ("directory", "link") else None
    shared_v = _package_version(shared_nm, "remotion")
    if local_v and shared_v and local_v.split(".")[0] != shared_v.split(".")[0]:
        problems.append(f"Remotion major version differs (workspace has {local_v}, shared runtime has {shared_v}).")
    backup = Path(creative_dir) / BACKUP_NAME
    if previous == "directory" and (backup / "node_modules").exists():
        problems.append("A previous backup already exists; it is never overwritten.")
    return MigrationPlan(ws, tc.version, previous, target, local_v, shared_v, backup, problems)


def migrate_workspace(workspace: Path, creative_dir: Path, *, root: Path | None = None) -> MigrationPlan:
    """Points the workspace at the shared runtime, keeping whatever it had recoverable.

    - a real local node_modules folder is MOVED (same volume: an instant rename, no copy, nothing deleted) to
      `<creative>/_runtime_backup/node_modules`; moving it back restores the project exactly;
    - a link to somewhere else (a project's own backup) is only unlinked; the folder it pointed at is untouched.
    Raises SharedRuntimeError when the plan has problems. Never installs or downloads."""
    plan = plan_migration(workspace, creative_dir, root=root)
    if not plan.ok:
        raise SharedRuntimeError("; ".join(plan.problems))
    ws = Path(workspace)
    nm = ws / "node_modules"
    if plan.previous == "shared":
        return plan
    tc = toolchain_for(ws)
    if plan.previous in ("directory", "link"):
        plan.backup_dir.mkdir(parents=True, exist_ok=True)
        note = {"previous": plan.previous, "previous_target": plan.previous_target, "remotion": plan.local_version,
                "toolchain": plan.toolchain,
                "restore": "remove the node_modules link in the workspace, then move this folder back"
                if plan.previous == "directory" else "recreate the link to previous_target"}
        (plan.backup_dir / MIGRATION_FILE).write_text(json.dumps(note, indent=2), encoding="utf-8")
        if plan.previous == "directory":
            os.rename(nm, plan.backup_dir / "node_modules")
        elif nm.is_symlink():
            nm.unlink()
        else:
            os.rmdir(nm)  # a junction: removing the link never touches its target
    link_workspace(ws, tc, root=root)
    return plan


def install(
    tc: Toolchain, *, approved: bool, timeout: float = 1800, root: Path | None = None, npm_cmd: str | None = None,
) -> Path:
    """Installs the toolchain once. Large and networked, so it only runs when the user approved it. npm's cache
    and scratch go to the data root, never to the system drive."""
    target = runtime_dir(tc, root=root)
    if is_installed(tc, root=root):
        return target
    if not approved:
        raise SharedRuntimeError(
            "Installing Remotion downloads a large set of npm packages from the internet (once for all projects). "
            "Re-run with --approve once you agree."
        )
    npm = npm_cmd or shutil.which("npm") or shutil.which("npm.cmd")
    if npm is None:
        raise SharedRuntimeError("npm was not found; install Node.js first.")
    target.mkdir(parents=True, exist_ok=True)
    pkg = {"name": f"videoedit-remotion-{tc.version}", "private": True, "version": "0.0.0",
           "dependencies": tc.dependencies, "devDependencies": tc.dev_dependencies}
    (target / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")
    scratch = (Path(root) / ".." / ".." / "cache" / "tmp").resolve() if root is not None else data_root_mod.tmp_dir()
    env = data_root_mod.controlled_env(temp=scratch)
    proc = subprocess.run(
        [npm, "install", "--no-audit", "--no-fund"], cwd=str(target), capture_output=True, text=True,
        timeout=timeout, check=False, env=env,
    )
    if proc.returncode != 0:
        raise SharedRuntimeError(f"npm install failed:\n{(proc.stderr or proc.stdout)[-1500:]}")
    (target / TOOLCHAIN_FILE).write_text(
        json.dumps({"version": tc.version, "dependencies": tc.dependencies, "devDependencies": tc.dev_dependencies},
                   indent=2),
        encoding="utf-8",
    )
    return target


def describe(workspace: Path) -> dict:
    """What a workspace resolves to, for status / manifest. No absolute paths of the project."""
    tc = toolchain_for(workspace)
    return {"toolchain": tc.version, "kind": link_kind(workspace), "shared_installed": is_installed(tc)}


def record(creative_dir: Path, workspace: Path) -> dict:
    """Writes `<creative>/runtime.json`: which toolchain this project renders with and whether that is the shared
    install or a project-local one. Version and kind only; no absolute path of the project or the data root."""
    info = describe(workspace)
    Path(creative_dir).mkdir(parents=True, exist_ok=True)
    (Path(creative_dir) / "runtime.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


__all__ = [
    "MigrationPlan",
    "SharedRuntimeError",
    "Toolchain",
    "describe",
    "install",
    "is_installed",
    "link_kind",
    "link_workspace",
    "migrate_workspace",
    "node_modules_of",
    "plan_migration",
    "read_package",
    "record",
    "runtime_dir",
    "toolchain_for",
]
