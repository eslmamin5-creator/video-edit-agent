"""What a request needs BEFORE any expensive work, split into basic editing and creative editing.

A surgical request ("قص أول 5 ثواني") needs only FFmpeg (plus a local speech model when it must listen). The
creative path additionally needs Node/npm, Remotion and an already-present browser. Nothing here installs or
downloads anything; `Need.fix` is the one explicit next step.
"""
from __future__ import annotations

import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

from video_edit_agent.core import temp_root as temp_mod


@dataclass
class Need:
    key: str  # "ffmpeg" | "asr-model" | "disk" | "node" | "remotion" | "browser"
    ok: bool
    detail: str
    fix: str | None = None
    blocking: bool = True


@dataclass
class Readiness:
    basic: list[Need] = field(default_factory=list)
    creative: list[Need] = field(default_factory=list)

    @property
    def basic_ready(self) -> bool:
        return all(n.ok or not n.blocking for n in self.basic)

    @property
    def creative_ready(self) -> bool:
        return self.basic_ready and all(n.ok or not n.blocking for n in self.creative)

    def missing(self, group: str = "basic") -> list[Need]:
        return [n for n in getattr(self, group) if not n.ok]

    def as_dict(self) -> dict:
        return {
            "basic": [asdict(n) for n in self.basic], "creative": [asdict(n) for n in self.creative],
            "basic_ready": self.basic_ready, "creative_ready": self.creative_ready,
        }


def asr_model_state(config=None) -> tuple[str, str, bool]:
    """(provider, model, available locally). Reads the cache only; never contacts the network."""
    from video_edit_agent.transcription.providers import faster_whisper as fw

    requested = getattr(getattr(config, "transcription", None), "model", None) or "auto"
    cached = fw.cached_models()
    if requested == "auto":
        return "faster-whisper", (cached[0] if cached else fw.DEFAULT_MODEL), bool(cached)
    return "faster-whisper", requested, requested in cached


def _asr_need(config, *, needs_asr: bool, allow_download: bool) -> Need | None:
    if not needs_asr:
        return None
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        # a cloud provider may serve instead; the router reports that, it is not a local-model problem
        return Need("asr-model", True, "local speech model not installed (another provider may be used)", blocking=False)
    provider, model, local = asr_model_state(config)
    if local or allow_download:
        return Need("asr-model", True, f"{provider} / {model}" + ("" if local else " (download approved)"))
    return Need(
        "asr-model", False, f"the local speech model '{model}' is not on this computer yet (one-time download)",
        fix="videoedit check --fetch-asr-model   (or add --allow-model-download to the edit command)",
    )


def check_basic(
    *, needs_asr: bool, config=None, allow_download: bool = False, video: Path | None = None,
    edit_dir: Path | None = None,
) -> list[Need]:
    have_ff = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
    out = [Need(
        "ffmpeg", have_ff, "FFmpeg + ffprobe found" if have_ff else "FFmpeg/ffprobe not found",
        fix="install FFmpeg and make sure `ffmpeg` and `ffprobe` are on PATH (see `videoedit setup --check`)",
    )]
    asr = _asr_need(config, needs_asr=needs_asr, allow_download=allow_download)
    if asr is not None:
        out.append(asr)
    if video is not None:
        try:
            size = Path(video).stat().st_size
        except OSError:
            size = 0
        root = temp_mod.resolve_temp_root(config=config, edit_dir=edit_dir)
        # an edit writes the output plus an intermediate: ~2.5x the source is a coarse but safe floor
        disk = temp_mod.check_disk_space(root, max(temp_mod.MIN_FREE_BYTES, int(size * 2.5)))
        out.append(Need(
            "disk", disk.ok, disk.warning or f"{(disk.free or 0) / 1024 ** 3:.1f} GB free for scratch",
            fix=f"free some space, or point {temp_mod.TEMP_ENV} at a bigger drive",
        ))
    return out


def check_creative(workspace: Path | None = None) -> list[Need]:
    from video_edit_agent.creative_motion import runtime as rt_mod

    rt = rt_mod.detect(workspace if workspace is not None and Path(workspace).is_dir() else None)
    node_ok = bool(rt.node and rt.npm)
    out = [Need(
        "node", node_ok, f"Node {rt.node} / npm {rt.npm}" if node_ok else "Node.js + npm not found",
        fix="install Node.js LTS from https://nodejs.org",
    )]
    if workspace is None or not Path(workspace).is_dir():
        out.append(Need(
            "remotion", False, "Remotion is installed per project, once, with your approval (a large download)",
            fix="videoedit studio install <video> --approve", blocking=False,
        ))
    else:
        out.append(Need(
            "remotion", rt.remotion_cli is not None,
            "Remotion installed in this project" if rt.remotion_cli else "Remotion not installed yet",
            fix="videoedit studio install <video> --approve",
        ))
    out.append(Need(
        "browser", rt.browser is not None, rt.browser_source or "no Chrome/Chromium/Edge found",
        fix="install Chrome or Edge, or set VIDEOEDIT_BROWSER to its executable",
    ))
    return out


def readiness(
    *, needs_asr: bool = True, creative: bool = False, config=None, allow_download: bool = False,
    video: Path | None = None, edit_dir: Path | None = None, workspace: Path | None = None,
) -> Readiness:
    r = Readiness(basic=check_basic(
        needs_asr=needs_asr, config=config, allow_download=allow_download, video=video, edit_dir=edit_dir,
    ))
    if creative:
        r.creative = check_creative(workspace)
    return r


def fetch_asr_model(model: str) -> str:
    """The ONE explicit, user-approved model download. Returns the local path."""
    from video_edit_agent.transcription.providers import faster_whisper as fw

    try:
        from faster_whisper.utils import download_model
    except ImportError as exc:
        raise RuntimeError("faster-whisper is not installed (pip install video-edit-agent[local])") from exc
    name = fw.DEFAULT_MODEL if model in ("", "auto") else model
    from video_edit_agent.core import data_root

    return str(download_model(name, cache_dir=str(data_root.whisper_root())))


__all__ = [
    "Need", "Readiness", "asr_model_state", "check_basic", "check_creative", "fetch_asr_model", "readiness",
]
