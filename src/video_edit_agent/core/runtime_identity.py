"""Runtime identity: which build is actually running, and whether it is the checkout the user thinks it is.

Git worktrees of one project each hold their own source, while an editable install points at exactly one of them. A
command run from worktree A can silently execute worktree B's code. This module reports the loaded package path, the
build (commit, branch, dirty flag) and the machine runtime, and flags a mismatch between the current directory's
repository and the imported package checkout. It only inspects; it never installs or changes anything.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

from video_edit_agent import __version__
from video_edit_agent.bootstrap import shared_runtime

LAUNCHER_ENV = "VIDEOEDIT_LAUNCHER"
_BUILD_INFO = "_build_info.json"  # written at wheel-build time; a source checkout asks git instead


@dataclass
class RuntimeIdentity:
    version: str
    package_path: str
    checkout_root: str | None  # None for a wheel install
    install_kind: str  # "source-checkout" | "installed-package"
    commit: str | None = None
    branch: str | None = None
    dirty: bool | None = None
    runtime_root: str | None = None
    ffmpeg: str | None = None
    node: str | None = None
    asr_provider: str | None = None
    asr_model: str | None = None
    asr_note: str | None = None
    creative_engine: str = "unknown"
    cwd: str = ""
    cwd_repo_root: str | None = None
    temp_root: str | None = None
    temp_root_source: str | None = None
    temp_free_gb: float | None = None
    launcher: str | None = None  # the checkout-local launcher that started this process, if any
    mismatch: str | None = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def build_label(self) -> str:
        if not self.commit:
            return "build unknown"
        return f"{self.commit}{' (dirty)' if self.dirty else ''}"

    def header(self) -> str:
        """One concise line for the top of command output."""
        asr = f"{self.asr_provider}/{self.asr_model or '?'}" if self.asr_provider else "none"
        return (
            f"videoedit {self.version} · {self.build_label} · {self.package_path} · ASR {asr}"
        )


def _git(cwd: Path, *args: str) -> str | None:
    git = shutil.which("git")
    if git is None or not cwd.exists():
        return None
    try:
        r = subprocess.run(
            [git, *args], cwd=str(cwd), capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = r.stdout.strip()
    return out if r.returncode == 0 else None


def _same_path(a: Path | str, b: Path | str) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return str(a) == str(b)


def _tool_version(exe: str) -> str | None:
    path = shutil.which(exe)
    if path is None:
        return None
    try:
        r = subprocess.run([path, "-version" if exe == "ffmpeg" else "--version"],
                           capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return path
    first = (r.stdout or r.stderr).splitlines()[:1]
    return f"{first[0].strip()} [{path}]" if first else path


def _read_build_info(package_dir: Path) -> dict:
    p = package_dir / _BUILD_INFO
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _asr_identity(cfg, offline: bool, prefer_local: bool) -> tuple[str | None, str | None, str | None]:
    try:
        from video_edit_agent.transcription.router import TranscriptionRouter

        router = TranscriptionRouter(
            cfg.transcription, offline=offline, gemini_model=cfg.gemini.transcription_model, prefer_local=prefer_local,
        )
        ident = router.expected_identity()
    except Exception as exc:  # noqa: BLE001 - identity reporting must never fail a command
        return None, None, f"could not resolve ({exc})"
    if ident is None:
        return None, None, "no transcription provider is available"
    return ident[0], ident[1], None


def collect_identity(
    cwd: Path | None = None, *, config=None, offline: bool = False, prefer_local: bool = True,
) -> RuntimeIdentity:
    """Gathers the identity. `prefer_local` is how the ASR line is resolved (the surgical default)."""
    cwd = Path(cwd or Path.cwd()).resolve()
    package_dir = Path(__file__).resolve().parent.parent
    checkout = shared_runtime.package_checkout_root()
    ident = RuntimeIdentity(
        version=__version__, package_path=str(package_dir), checkout_root=str(checkout) if checkout else None,
        install_kind="source-checkout" if checkout else "installed-package", cwd=str(cwd),
    )
    if checkout is not None:
        ident.commit = _git(checkout, "rev-parse", "--short", "HEAD")
        ident.branch = _git(checkout, "rev-parse", "--abbrev-ref", "HEAD")
        status = _git(checkout, "status", "--porcelain")
        ident.dirty = None if status is None else bool(status)
    else:
        info = _read_build_info(package_dir)
        ident.commit = info.get("commit")
        ident.branch = info.get("branch")
        ident.dirty = info.get("dirty")
    try:
        ident.runtime_root = str(shared_runtime.resolve_runtime_root(cwd))
    except Exception as exc:  # noqa: BLE001
        ident.notes.append(f"runtime root unresolved: {exc}")
    ident.ffmpeg = _tool_version("ffmpeg")
    ident.node = _tool_version("node")

    if config is None:
        from video_edit_agent.core.config import AppConfig

        try:
            config = AppConfig.load(project_dir=cwd)
        except Exception as exc:  # noqa: BLE001
            ident.notes.append(f"config not loaded: {exc}")
    if config is not None:
        ident.asr_provider, ident.asr_model, ident.asr_note = _asr_identity(
            config, offline or config.offline, prefer_local,
        )

    rep = shared_runtime.runtime_report(cwd)
    if rep.ok:
        ident.creative_engine = "hyperframes: ready (legacy creative engine)"
    else:
        why = "; ".join(rep.system_missing + rep.missing) or "unavailable"
        ident.creative_engine = f"hyperframes: unavailable ({why})"

    try:
        from video_edit_agent.core import temp_root as temp_mod

        tr = temp_mod.resolve_temp_root(config=config, edit_dir=None)
        ident.temp_root, ident.temp_root_source = str(tr.path), tr.source
        free = tr.free_bytes()
        ident.temp_free_gb = None if free is None else round(free / 1024 ** 3, 1)
    except Exception as exc:  # noqa: BLE001
        ident.notes.append(f"temp root unresolved: {exc}")

    ident.launcher = os.environ.get(LAUNCHER_ENV) or None
    top = _git(cwd, "rev-parse", "--show-toplevel")
    ident.cwd_repo_root = top
    if top and checkout is not None and not _same_path(top, checkout) and is_videoedit_checkout(Path(top)):
        ident.mismatch = mismatch_message(top, str(checkout))
    return ident


def is_videoedit_checkout(root: Path) -> bool:
    """True when `root` is a video-edit-agent source checkout (any other repo is just someone's project)."""
    return (Path(root) / "src" / "video_edit_agent" / "__init__.py").is_file()


def launcher_for(root: Path | str) -> str:
    """The launcher script of a checkout: the explicit way to run THAT checkout's code, no install needed."""
    name = "videoedit.cmd" if os.name == "nt" else "videoedit"
    return str(Path(root) / "scripts" / name)


def mismatch_message(cwd_repo: str, loaded_checkout: str) -> str:
    return (
        f"This directory is the videoedit checkout at {cwd_repo}, but this command is running code from "
        f"{loaded_checkout}. Run this checkout's own launcher instead: {launcher_for(cwd_repo)} "
        f"(no install or PYTHONPATH needed). To make the global `videoedit` follow this checkout, run "
        f"`pip install -e .` here."
    )


def _temp_line(ident: RuntimeIdentity) -> str:
    if not ident.temp_root:
        return "unresolved"
    free = f", {ident.temp_free_gb} GB free" if ident.temp_free_gb is not None else ""
    return f"{ident.temp_root}  [{ident.temp_root_source}{free}]"


def format_report(ident: RuntimeIdentity) -> list[str]:
    asr = f"{ident.asr_provider} / {ident.asr_model or 'model unrecorded'}" if ident.asr_provider else (
        f"unavailable ({ident.asr_note})" if ident.asr_note else "unavailable"
    )
    mode = "development (repo checkout)" if ident.install_kind == "source-checkout" else "installed user mode"
    rows = [
        ("version", ident.version),
        ("mode", mode),
        ("build", f"{ident.build_label}" + (f"  branch {ident.branch}" if ident.branch else "")),
        ("package", f"{ident.package_path}  [{ident.install_kind}]"),
        ("checkout", ident.checkout_root or "n/a (installed package)"),
        ("runtime root", ident.runtime_root or "unresolved"),
        ("ffmpeg", ident.ffmpeg or "NOT FOUND"),
        ("node", ident.node or "not installed"),
        ("ASR", asr),
        ("creative engine", ident.creative_engine),
        ("temp root", _temp_line(ident)),
        ("launcher", ident.launcher or "none (entry point / python -m)"),
        ("cwd", ident.cwd),
    ]
    width = max(len(k) for k, _ in rows)
    return [f"{k.ljust(width)}  {v}" for k, v in rows]


__all__ = [
    "LAUNCHER_ENV", "RuntimeIdentity", "collect_identity", "format_report", "is_videoedit_checkout", "launcher_for",
    "mismatch_message",
]
