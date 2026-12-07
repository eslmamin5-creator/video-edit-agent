"""The thin creative tools: render, matte, lint. Each does one mechanical thing and judges nothing visual."""
from __future__ import annotations

import json
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from video_edit_agent.core import temp_root as temp_mod
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import runtime as runtime_mod
from video_edit_agent.creative_motion.runtime import StudioUnavailable

_STATIC_FILE_RE = re.compile(r"""staticFile\(\s*(["'`])(?P<p>[^"'`]+)\1\s*\)""")
_ARABIC_RUN_RE = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿][؀-ۿݐ-ݿ"
                            r"ﭐ-﷿ﹰ-﻿\s]*")
_DIACRITICS_RE = re.compile(r"[ً-ٰٟـ]")
SOURCE_SUFFIXES = (".ts", ".tsx", ".js", ".jsx")
_AUDIO_TAG_RE = re.compile(r"<(?:Html5)?Audio\b")
_VIDEO_TAG_RE = re.compile(r"<(?:Html5Video|OffthreadVideo|Video)\b(?P<attrs>.*?)/?>", re.DOTALL)
_CORE_STATIC_FILES = {"clean.mp4", "meta.json", "transcript.json", "captions.json"}
_UNSEEDED_RANDOM_RE = re.compile(r"\bMath\.random\s*\(")
_TIMER_MOTION_RE = re.compile(r"\b(?:setTimeout|setInterval|requestAnimationFrame)\s*\(")
_CSS_ANIMATION_RE = re.compile(r"(?<![\w-])(?:transition|animation)\s*:")
_FORBIDDEN_REMOTION_CLI_RE = re.compile(r"\bnpx\s+remotion\b", re.IGNORECASE)


def _meta(workspace: Path) -> dict:
    p = Path(workspace) / "public" / "meta.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise StudioUnavailable("The workspace is not initialised (public/meta.json missing): run init first.") from exc


# --- render ---------------------------------------------------------------------------------------------------


def frame_range(start: float | None, end: float | None, meta: dict) -> tuple[int, int] | None:
    """Inclusive Remotion frame range for a seconds range on the clean timeline, or None for the whole video."""
    if start is None and end is None:
        return None
    fps, total = float(meta["fps"]), int(meta["durationInFrames"])
    a = max(0, math.floor((start or 0.0) * fps))
    b = total - 1 if end is None else min(total - 1, math.ceil(end * fps) - 1)
    if b < a:
        raise ValueError(f"empty render range: {start}s..{end}s")
    return a, b


def render(
    workspace: Path, out_path: Path, *, start: float | None = None, end: float | None = None,
    composition: str = "Main", preview: bool = True, timeout: float = 1800,
    temp: temp_mod.TempRoot | None = None, on_warning=None,
) -> Path:
    """Renders the whole composition or a time range with the workspace's own Remotion install and a browser
    already on this machine. Raises StudioUnavailable (with what is missing) when the runtime is not ready or the
    scratch disk is obviously too small.

    Scratch files go to the product temp root (`temp`, default: resolved from env/config/project), passed to the
    child process only: the user's own TEMP/TMP are never changed."""
    ws = Path(workspace)
    rt = runtime_mod.require_ready(ws)
    meta = _meta(ws)
    rng = frame_range(start, end, meta)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if temp is None:
        from video_edit_agent.core.config import AppConfig

        # <video dir>/edit/creative/workspace -> <video dir>
        project_dir = ws.parents[2] if len(ws.parents) > 2 else None
        cfg = AppConfig.load(project_dir=project_dir) if project_dir is not None else None
        temp = temp_mod.resolve_temp_root(config=cfg, edit_dir=ws.parents[1] if len(ws.parents) > 1 else None)
    frames = int(meta["durationInFrames"]) if rng is None else rng[1] - rng[0] + 1
    check = temp_mod.check_disk_space(
        temp, temp_mod.estimate_render_bytes(
            frames=frames, width=int(meta["width"]), height=int(meta["height"]), scale=0.5 if preview else 1.0,
        ),
    )
    if not check.ok:
        raise StudioUnavailable(check.message or "not enough disk space for this render")
    if check.warning and on_warning is not None:
        on_warning(check.warning)

    cmd = [str(rt.remotion_cli), "render", "src/index.ts", composition, str(out_path.resolve()),
           "--browser-executable", str(rt.browser), "--log", "error"]
    if rng is not None:
        cmd += ["--frames", f"{rng[0]}-{rng[1]}"]
    if preview:
        cmd += ["--scale", "0.5", "--crf", "30"]
    proc = subprocess.run(
        cmd, cwd=str(ws), capture_output=True, text=True, timeout=timeout, check=False,
        env=temp_mod.subprocess_env(temp),
    )
    if proc.returncode != 0 or not out_path.is_file():
        raise StudioUnavailable(f"Remotion render failed:\n{(proc.stderr or proc.stdout)[-1800:]}")
    return out_path


def _project_temp(workspace: Path) -> temp_mod.TempRoot:
    ws = Path(workspace)
    from video_edit_agent.core.config import AppConfig

    project_dir = ws.parents[2] if len(ws.parents) > 2 else None
    cfg = AppConfig.load(project_dir=project_dir) if project_dir is not None else None
    return temp_mod.resolve_temp_root(config=cfg, edit_dir=ws.parents[1] if len(ws.parents) > 1 else None)


# --- matte (generic subject cutout primitive) ----------------------------------------------------------------


@dataclass
class MatteResult:
    path: Path
    public_name: str  # what to pass to staticFile()
    sample_fps: float = 6.0
    qa_sheet_path: Path | None = None


MATTE_DEFAULT_WIDTH = 1080


def _matte_size(canvas_w: int, canvas_h: int, width: int | None) -> tuple[int, int]:
    """Cutout pixel size: `width` wide at the canvas aspect (even dims), never above the canvas."""
    if not width or width >= canvas_w:
        return canvas_w, canvas_h
    w = max(2, int(width) // 2 * 2)
    h = max(2, round(canvas_h * w / canvas_w) // 2 * 2)
    return w, h


def _safe_matte_name(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name).strip("_") or "matte"


def extract_matte_qa_sheet(
    clean_video: Path,
    matte_video: Path,
    out_path: Path | None = None,
    *,
    creative_dir: Path | None = None,
    name: str | None = None,
    start: float = 0.0,
    end: float | None = None,
    count: int = 4,
    thumb_width: int = 360,
) -> Path:
    """Generate a high-contrast edge QA sheet (`original | checkerboard | magenta`) for a matte video."""
    from video_edit_agent.subject.compositor import build_matte_edge_qa_sheet

    matte_path = Path(matte_video)
    if out_path is None:
        cdir = Path(creative_dir) if creative_dir is not None else None
        if cdir is None:
            if (
                matte_path.parent.name == "matte"
                and len(matte_path.parents) >= 3
                and matte_path.parents[1].name == "public"
                and matte_path.parents[2].name == "workspace"
            ):
                cdir = matte_path.parents[3]
            else:
                raise StudioUnavailable("creative_dir or out_path is required to write the matte QA sheet.")
        safe = _safe_matte_name(name or matte_path.stem)
        out_path = cdir / "qa" / f"matte_{safe}_edges.jpg"

    try:
        res = build_matte_edge_qa_sheet(
            Path(clean_video),
            matte_path,
            Path(out_path),
            start=start,
            end=end,
            count=count,
            thumb_width=thumb_width,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        raise StudioUnavailable(f"Could not generate matte edge QA sheet: {exc}") from exc
    return res.qa_sheet_path


def make_matte(
    workspace: Path, clean_video: Path, cache_dir: Path, *, start: float, end: float, name: str,
    width: int | None = MATTE_DEFAULT_WIDTH,
    sample_fps: float | None = None,
    generate_qa: bool = True,
    qa_dir: Path | None = None,
) -> MatteResult:
    """Subject cutout (alpha WebM) of the clean video between start..end, staged under public/matte/.
    It is a primitive: where the cutout goes in the layer stack is the model's decision in TSX.

    `width` is the cutout's pixel width (height follows the canvas aspect). Edge refinement costs
    roughly with pixel count, so the default is a practical creative size; Remotion scales the layer
    to the canvas. Pass `None` for full canvas resolution. `sample_fps` overrides the mask sampling
    rate (default 6.0 fps; raise for fast motion). An identical request is reused, not redone."""
    from video_edit_agent.core.media import run
    from video_edit_agent.subject import detect
    from video_edit_agent.subject.compositor import render_subject_cutout
    from video_edit_agent.subject.segment import resolve_sample_fps

    eff_fps = resolve_sample_fps(sample_fps)
    if not detect.is_available():
        raise StudioUnavailable(
            "Subject isolation is not available (needs the 'subject' extra: mediapipe + opencv). "
            "Text behind the speaker cannot be done truthfully without it."
        )
    if end <= start:
        raise ValueError("matte range is empty")
    meta = _meta(workspace)
    size = _matte_size(int(meta["width"]), int(meta["height"]), width)
    safe = _safe_matte_name(name)
    out = Path(workspace) / "public" / "matte" / f"{safe}.webm"
    out.parent.mkdir(parents=True, exist_ok=True)
    stamp = out.with_suffix(".webm.key")
    qa_root = Path(qa_dir) if qa_dir is not None else (Path(workspace).parent / "qa")
    qa_out = qa_root / f"matte_{safe}_edges.jpg"
    try:
        cv = Path(clean_video)
        st = cv.stat()
        key = (
            f"{cv.name}|{st.st_size}|{int(st.st_mtime)}|{start:.3f}|{end:.3f}|"
            f"{size[0]}x{size[1]}|{float(meta['fps']):.4f}|{eff_fps:.2f}"
        )
    except OSError:
        key = ""

    def _maybe_qa(*, cache_hit: bool) -> Path | None:
        if not generate_qa:
            return None
        if cache_hit and qa_out.is_file():
            return qa_out
        try:
            return extract_matte_qa_sheet(
                Path(clean_video),
                out,
                qa_out,
                start=start,
                end=end,
            )
        except StudioUnavailable:
            return None

    if key and out.is_file() and stamp.is_file() and stamp.read_text(encoding="utf-8") == key:
        return MatteResult(
            path=out,
            public_name=f"matte/{out.name}",
            sample_fps=eff_fps,
            qa_sheet_path=_maybe_qa(cache_hit=True),
        )  # same window, size, and sample_fps: reuse
    cut = render_subject_cutout(
        Path(clean_video), start, end, Path(cache_dir),
        sample_fps=eff_fps, output_fps=float(meta["fps"]),
        output_size=size, refine=True,
    )
    if cut is None:
        raise StudioUnavailable("No usable subject mask was found in that range.")
    proc = run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(cut), "-an", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
         "-b:v", "0", "-crf", "30", str(out)],
        timeout=600, env=temp_mod.subprocess_env(_project_temp(workspace)),
    )
    if proc.returncode != 0 or not out.is_file():
        raise StudioUnavailable(f"Could not encode the alpha cutout as WebM: {proc.stderr[-400:]}")
    if key:
        stamp.write_text(key, encoding="utf-8")
    return MatteResult(
        path=out,
        public_name=f"matte/{out.name}",
        sample_fps=eff_fps,
        qa_sheet_path=_maybe_qa(cache_hit=False),
    )


# --- lint (technical validity only) --------------------------------------------------------------------------


@dataclass
class Finding:
    level: str  # "error" | "warning"
    code: str
    message: str

    def as_dict(self) -> dict:
        return {"level": self.level, "code": self.code, "message": self.message}


def _norm_arabic(text: str) -> str:
    return re.sub(r"\s+", " ", _DIACRITICS_RE.sub("", text)).strip()


def _allowed_text(creative_dir: Path, workspace: Path) -> str:
    parts: list[str] = []
    tp = workspace / "public" / "transcript.json"
    if tp.is_file():
        try:
            doc = json.loads(tp.read_text(encoding="utf-8"))
            parts += [s.get("text", "") for s in doc.get("segments", [])]
        except (OSError, ValueError):
            pass
    # Provenance, in order: the spoken transcript above; the user's request; a user-supplied script or
    # document the project was given (script.txt); text the brand/user approved for on-screen use.
    for extra in (creative_dir / "request.txt", creative_dir / "script.txt", creative_dir / "approved_text.txt"):
        if extra.is_file():
            parts.append(extra.read_text(encoding="utf-8"))
    return _norm_arabic(" ".join(parts))


def _has_audible_source(texts: list[str]) -> bool:
    """True when some composition source plays sound: an <Audio>, or a video element that is not muted."""
    for text in texts:
        if _AUDIO_TAG_RE.search(text):
            return True
        for m in _VIDEO_TAG_RE.finditer(text):
            attrs = m.group("attrs")
            if not re.search(r"\bmuted\b", attrs) and not re.search(r"volume=\{\s*0\s*\}", attrs):
                return True
    return False


_VOLUME_ATTR_RE = re.compile(r"\bvolume\s*=")
_REMOTE_AUDIO_URL_RE = re.compile(r"\bsrc\s*=\s*(?:\{\s*)?([\"'`])https?://", re.IGNORECASE)


def _iter_audio_elements(text: str) -> list[str]:
    """Extract `<Audio ...>` / `<Html5Audio ...>` attribute bodies without breaking on `=>` inside JSX props."""
    elements: list[str] = []
    n = len(text)
    for m in _AUDIO_TAG_RE.finditer(text):
        i = m.end()
        brace_depth = 0
        quote: str | None = None
        escaped = False
        while i < n:
            ch = text[i]
            if quote is not None:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == quote:
                    quote = None
                i += 1
                continue
            if ch in ("'", '"', "`"):
                quote = ch
                i += 1
                continue
            if ch == "{":
                brace_depth += 1
            elif ch == "}" and brace_depth > 0:
                brace_depth -= 1
            elif ch == ">" and brace_depth == 0:
                elements.append(text[m.end() : i])
                break
            i += 1
    return elements


def _documented_audio_paths(cdir: Path) -> tuple[bool, set[str]]:
    """Return `(has_manifest_context, documented_public_paths)` from `manifest.json` and `asset_manifest.json`."""
    manifest = _load_json_dict(cdir / "manifest.json")
    asset_manifest = _load_json_dict(cdir / "asset_manifest.json")
    has_context = manifest is not None or asset_manifest is not None
    documented: set[str] = set()

    if isinstance(manifest, dict) and isinstance(manifest.get("audio"), list):
        for entry in manifest["audio"]:
            if isinstance(entry, dict):
                pub = entry.get("public") or entry.get("public_path")
                if isinstance(pub, str) and pub.strip():
                    documented.add(pub.strip().replace("\\", "/").lstrip("./"))

    if isinstance(asset_manifest, dict):
        for key in ("audio_assets", "assets"):
            items = asset_manifest.get(key)
            if isinstance(items, list):
                for entry in items:
                    if isinstance(entry, dict):
                        pub = entry.get("public_path") or entry.get("public")
                        if isinstance(pub, str) and pub.strip():
                            documented.add(pub.strip().replace("\\", "/").lstrip("./"))
    return has_context, documented


def _secondary_audio_findings(cdir: Path, ws: Path, sources: list[Path]) -> list[Finding]:
    """Validate secondary `<Audio>` / `<Html5Audio>` elements for local staging, documentation, and volume."""
    findings: list[Finding] = []
    has_context, documented = _documented_audio_paths(cdir)
    for p in sources:
        text = p.read_text(encoding="utf-8", errors="replace")
        rel = p.relative_to(ws).as_posix()
        for attrs in _iter_audio_elements(text):
            if _REMOTE_AUDIO_URL_RE.search(attrs):
                findings.append(Finding(
                    "error",
                    "remote-audio-source",
                    f"{rel}: secondary <Audio> uses a remote URL; stage licensed local audio under public/sfx/ instead.",
                ))
                continue
            sf = _STATIC_FILE_RE.search(attrs)
            if sf is None:
                if not _VOLUME_ATTR_RE.search(attrs):
                    findings.append(Finding(
                        "warning",
                        "secondary-audio-missing-volume",
                        f"{rel}: <Audio> has no explicit volume prop; set volume (< 1.0 or ducked) to protect voice clarity.",
                    ))
                continue
            ref = sf.group("p")
            if "${" in ref:
                if not _VOLUME_ATTR_RE.search(attrs):
                    findings.append(Finding(
                        "warning",
                        "secondary-audio-missing-volume",
                        f"{rel}: secondary <Audio> staticFile('{ref}') has no explicit volume prop; set volume (< 1.0 or ducked) to protect voice clarity.",
                    ))
                continue
            norm_ref = ref.strip().replace("\\", "/").lstrip("./")
            if norm_ref in _CORE_STATIC_FILES:
                continue
            if has_context and norm_ref not in documented:
                findings.append(Finding(
                    "warning",
                    "undocumented-secondary-audio",
                    f"{rel}: secondary <Audio> staticFile('{ref}') is not documented with source/license in manifest.json or asset_manifest.json.",
                ))
            if not _VOLUME_ATTR_RE.search(attrs):
                findings.append(Finding(
                    "warning",
                    "secondary-audio-missing-volume",
                    f"{rel}: secondary <Audio> staticFile('{ref}') has no explicit volume prop; set volume (< 1.0 or ducked) to protect voice clarity.",
                ))
    return findings


def _audio_findings(cdir: Path, ws: Path, sources: list[Path]) -> list[Finding]:
    from video_edit_agent.creative_motion import audio_check

    findings = _secondary_audio_findings(cdir, ws, sources)
    if audio_check.is_intentionally_silent(cdir):
        return findings
    clean = ws / "public" / "clean.mp4"
    try:
        from video_edit_agent.core.media import probe

        speaks = probe(clean).has_audio
    except Exception:  # noqa: BLE001 - lint reports; an unreadable probe is the render's problem
        return findings
    if not speaks:
        return findings
    texts = [p.read_text(encoding="utf-8", errors="replace") for p in sources]
    if _has_audible_source(texts):
        return findings
    findings.append(Finding(
        "error", "no-audible-source",
        "the clean video has speech but no composition source plays audio (every video layer is muted and there is "
        "no <Audio>): the render would be silent. Add <Audio src={staticFile('clean.mp4')} />, or declare the video "
        "silent with `videoedit studio silent <video>`.",
    ))
    return findings


def _reference_analysis_findings(cdir: Path) -> list[Finding]:
    """Technical contract check for `reference_analysis.json` whenever references are staged."""
    manifest_file = cdir / "manifest.json"
    if not manifest_file.is_file():
        return []
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    refs = manifest.get("references") if isinstance(manifest, dict) else None
    if not refs:
        return []

    from video_edit_agent.creative_motion import reference_analysis as ref_analysis_mod

    if not ref_analysis_mod.analysis_json_path(cdir).is_file():
        return [Finding(
            "warning",
            "missing-reference-analysis",
            "references are present but edit/creative/reference_analysis.json is missing; "
            "run `videoedit studio refs <video>` to prepare durable reference understanding.",
        )]

    doc = ref_analysis_mod.load_reference_analysis(cdir)
    expected_ids = [str(r["id"]) for r in refs if isinstance(r, dict) and r.get("id")]
    issues = ref_analysis_mod.validate_reference_analysis(
        doc,
        expected_ref_ids=expected_ids or None,
        require_complete=False,
    )
    findings: list[Finding] = []
    for issue in issues:
        code = issue.code if issue.code.startswith("reference-analysis-") else f"reference-analysis-{issue.code}"
        findings.append(Finding(issue.level, code, issue.message))

    if isinstance(doc, dict):
        pending_ids = [
            str(entry.get("ref_id") or "?")
            for entry in (doc.get("references") or [])
            if isinstance(entry, dict) and entry.get("status") == ref_analysis_mod.STATUS_PENDING
        ]
        if pending_ids and not any(f.code == "reference-analysis-incomplete" for f in findings):
            findings.append(Finding(
                "warning",
                "reference-analysis-incomplete",
                f"reference_analysis.json has entries pending Claude review ({', '.join(pending_ids)}); "
                "inspect extracted frames and complete all 16 analysis fields.",
            ))
    return findings


def _load_json_dict(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _extra_allowed_text(cdir: Path) -> str:
    parts: list[str] = []
    for extra in (cdir / "request.txt", cdir / "script.txt", cdir / "approved_text.txt"):
        if extra.is_file():
            try:
                parts.append(extra.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
    return "\n".join(parts)


def _production_brief_findings(cdir: Path, ws: Path, meta: dict) -> list[Finding]:
    """Technical contract check for `production_brief.md` and `production_brief.json`."""
    from video_edit_agent.creative_motion import production_brief as pb_mod

    md_path = pb_mod.production_brief_md_path(cdir)
    json_path = pb_mod.production_brief_json_path(cdir)
    findings: list[Finding] = []

    if not md_path.is_file():
        findings.append(Finding(
            "warning",
            "missing-production-brief",
            "edit/creative/production_brief.md has not been compiled (run `videoedit studio compile-brief <video>`)",
        ))

    if json_path.is_file():
        doc = pb_mod.load_production_brief(cdir)
        transcript_doc = _load_json_dict(ws / "public" / "transcript.json")
        ref_doc = _load_json_dict(cdir / "reference_analysis.json")
        extra_text = _extra_allowed_text(cdir)
        issues = pb_mod.validate_production_brief(
            doc,
            meta=meta,
            transcript=transcript_doc,
            reference_analysis=ref_doc,
            allowed_extra_text=extra_text,
            require_complete=False,
        )
        for issue in issues:
            code = (
                issue.code
                if issue.code.startswith("production-brief-")
                else f"production-brief-{issue.code}"
            )
            findings.append(Finding(issue.level, code, issue.message))
        if (
            isinstance(doc, dict)
            and doc.get("status") == pb_mod.STATUS_DRAFT
            and not any(f.code == "production-brief-incomplete" for f in findings)
        ):
            findings.append(Finding(
                "warning",
                "production-brief-incomplete",
                "edit/creative/production_brief.json is in draft status; "
                "complete all beat fields and verify with `videoedit studio check-brief <video>`.",
            ))
    elif md_path.is_file():
        try:
            md_text = md_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            md_text = ""
        if not md_text.strip():
            findings.append(Finding(
                "error",
                "production-brief-empty",
                "edit/creative/production_brief.md is empty; compile a valid beat-level production brief.",
            ))

    return findings


def _asset_manifest_findings(cdir: Path, ws: Path, sources: list[Path]) -> list[Finding]:
    """Technical contract check for `asset_manifest.json` and `staticFile()` tracking."""
    from video_edit_agent.creative_motion import asset_router

    manifest_path = asset_router.asset_manifest_path(cdir)
    pb_doc = _load_json_dict(cdir / "production_brief.json")

    if not manifest_path.is_file():
        beats = pb_doc.get("beats") if isinstance(pb_doc, dict) else None
        has_declared_assets = isinstance(beats, list) and any(
            isinstance(b, dict) and isinstance(b.get("assets"), list) and len(b["assets"]) > 0
            for b in beats
        )
        if has_declared_assets:
            return [Finding(
                "warning",
                "missing-asset-manifest",
                "production_brief.json declares beat assets but edit/creative/asset_manifest.json is missing; "
                "run `videoedit studio assets <video>` to route and track them.",
            )]
        return []

    doc = asset_router.load_asset_manifest(cdir)
    issues = asset_router.validate_asset_manifest(doc, workspace=ws, production_brief=pb_doc)
    findings: list[Finding] = []
    for issue in issues:
        code = (
            issue.code
            if issue.code.startswith(("asset-", "required-asset-"))
            else f"asset-manifest-{issue.code}"
        )
        findings.append(Finding(issue.level, code, asset_router.redact_secrets(issue.message)))

    tracked: set[str] = set()
    if isinstance(doc, dict) and isinstance(doc.get("assets"), list):
        for entry in doc["assets"]:
            if isinstance(entry, dict) and isinstance(entry.get("public_path"), str) and entry["public_path"].strip():
                tracked.add(entry["public_path"].strip().replace("\\", "/").lstrip("./"))

    for p in sources:
        text = p.read_text(encoding="utf-8", errors="replace")
        rel = p.relative_to(ws).as_posix()
        for m in _STATIC_FILE_RE.finditer(text):
            ref = m.group("p")
            if "${" in ref:
                continue
            norm_ref = ref.strip().replace("\\", "/").lstrip("./")
            if norm_ref in _CORE_STATIC_FILES or norm_ref.startswith("refs/"):
                continue
            if norm_ref not in tracked:
                findings.append(Finding(
                    "warning",
                    "untracked-static-asset",
                    asset_router.redact_secrets(
                        f"{rel}: staticFile('{ref}') is not tracked in edit/creative/asset_manifest.json"
                    ),
                ))

    return findings


def _execution_contract_findings(cdir: Path, ws: Path, sources: list[Path]) -> list[Finding]:
    """Verify staged Remotion execution contract completeness/integrity and deterministic TSX patterns."""
    from video_edit_agent.creative_motion import workspace as workspace_mod

    findings: list[Finding] = []
    manifest_file = cdir / "manifest.json"
    gdst = ws / "guidance"

    if manifest_file.is_file() or gdst.is_dir():
        expected_hashes = workspace_mod.expected_execution_contract_hashes()
        required_rels = (
            "02_remotion.md",
            *(
                f"{workspace_mod.REMOTION_CONTRACT_DIRNAME}/{name}"
                for name in workspace_mod.REMOTION_CONTRACT_FILES
            ),
        )
        manifest = _load_json_dict(manifest_file)
        ec_meta = manifest.get("execution_contract") if isinstance(manifest, dict) else None
        recorded_files = (
            ec_meta.get("files")
            if isinstance(ec_meta, dict) and isinstance(ec_meta.get("files"), dict)
            else {}
        )

        for rel in required_rels:
            staged = gdst / rel
            if not staged.is_file():
                findings.append(Finding(
                    "error",
                    "execution-contract-missing",
                    f"staged Remotion execution contract file 'guidance/{rel}' is missing; "
                    "refresh the creative workspace so TSX follows the complete execution contract.",
                ))
                continue
            actual_sha = workspace_mod.file_sha256(staged)
            expected_sha = expected_hashes.get(rel)
            recorded_sha = recorded_files.get(rel) if isinstance(recorded_files.get(rel), str) else None
            mismatch_reasons: list[str] = []
            if expected_sha is not None and actual_sha != expected_sha:
                mismatch_reasons.append("shipped package sha256")
            if recorded_sha is not None and actual_sha != recorded_sha:
                mismatch_reasons.append("manifest recorded sha256")
            if mismatch_reasons:
                findings.append(Finding(
                    "warning",
                    "execution-contract-stale",
                    f"staged Remotion execution contract file 'guidance/{rel}' does not match "
                    f"{' and '.join(mismatch_reasons)}; refresh the workspace before editing TSX.",
                ))

    for p in sources:
        text = p.read_text(encoding="utf-8", errors="replace")
        rel = p.relative_to(ws).as_posix()
        if _UNSEEDED_RANDOM_RE.search(text):
            findings.append(Finding(
                "warning",
                "nondeterministic-motion",
                f"{rel}: unseeded Math.random() breaks frame determinism; use Remotion's seeded random('seed').",
            ))
        timer_match = _TIMER_MOTION_RE.search(text)
        if timer_match:
            findings.append(Finding(
                "warning",
                "nondeterministic-motion",
                f"{rel}: '{timer_match.group(0)}' breaks Remotion frame determinism; "
                "drive motion with useCurrentFrame(), interpolate(), and spring().",
            ))
        css_match = _CSS_ANIMATION_RE.search(text)
        if css_match:
            findings.append(Finding(
                "warning",
                "css-transition-animation",
                f"{rel}: CSS '{css_match.group(0)}' is non-deterministic in Remotion renders; "
                "animate from useCurrentFrame() instead.",
            ))
        if _FORBIDDEN_REMOTION_CLI_RE.search(text):
            findings.append(Finding(
                "warning",
                "forbidden-remotion-cli",
                f"{rel}: raw 'npx remotion' bypasses repo gates; use 'videoedit studio render|review' instead.",
            ))

    return findings


def lint(creative_dir: Path, *, clean_sha: str | None = None) -> list[Finding]:
    """Technical checks only: workspace shape, missing assets, timing bounds, on-screen Arabic that is neither
    spoken, requested nor listed in `approved_text.txt`. It reports; it never edits text and never scores looks."""
    cdir = Path(creative_dir)
    ws = cdir / "workspace"
    out: list[Finding] = []
    for rel in ("package.json", "src/index.ts", "src/Root.tsx", "public/clean.mp4", "public/meta.json"):
        if not (ws / rel).is_file():
            out.append(Finding("error", "missing-workspace-file", f"{rel} is missing from the workspace"))
    if out:
        return out
    meta = _meta(ws)
    duration = float(meta["duration_s"])
    if clean_sha is not None:
        from video_edit_agent.creative_motion.workspace import file_sha

        if file_sha(ws / "public" / "clean.mp4") != clean_sha:
            out.append(Finding("error", "stale-clean-video", "public/clean.mp4 differs from the recorded clean video"))
    if not (cdir / "brief.md").is_file():
        out.append(Finding("warning", "no-brief", "edit/creative/brief.md has not been written"))
    else:
        brief = (cdir / "brief.md").read_text(encoding="utf-8", errors="replace").upper()
        missing = [w for w in ("USE", "ADAPT", "DO NOT USE") if w not in brief]
        if missing:
            out.append(Finding(
                "warning", "no-treatment-audit",
                "brief.md has no reference-grammar audit (classify reference characteristics as USE / ADAPT / "
                f"DO NOT USE with a reason); missing: {', '.join(missing)}",
            ))

    out += _reference_analysis_findings(cdir)
    out += _production_brief_findings(cdir, ws, meta)

    allowed = _allowed_text(cdir, ws)
    sources = [p for p in sorted((ws / "src").rglob("*")) if p.is_file() and p.suffix in SOURCE_SUFFIXES]
    for p in sources:
        text = p.read_text(encoding="utf-8", errors="replace")
        rel = p.relative_to(ws).as_posix()
        for m in _STATIC_FILE_RE.finditer(text):
            ref = m.group("p")
            if "${" in ref:
                continue
            if not (ws / "public" / ref).exists():
                out.append(Finding("error", "missing-asset", f"{rel}: staticFile('{ref}') does not exist in public/"))
        for m in _ARABIC_RUN_RE.finditer(text):
            run_text = _norm_arabic(m.group(0))
            if len(run_text) >= 2 and run_text not in allowed:
                out.append(Finding(
                    "warning", "arabic-text-not-from-speech",
                    f"{rel}: on-screen Arabic '{run_text}' is not in the transcript, the request, "
                    "script.txt (a user-supplied script) or approved_text.txt; confirm with the user before using it",
                ))

    out += _audio_findings(cdir, ws, sources)
    out += _asset_manifest_findings(cdir, ws, sources)
    out += _execution_contract_findings(cdir, ws, sources)

    data = moments_mod.load(cdir)
    seen: set[str] = set()
    for m in data["moments"]:
        mid = str(m.get("id", "?"))
        if mid in seen:
            out.append(Finding("error", "duplicate-moment-id", f"moment id '{mid}' is used twice"))
        seen.add(mid)
        try:
            s, e = float(m["start"]), float(m["end"])
        except (KeyError, TypeError, ValueError):
            out.append(Finding("error", "moment-timing", f"moment '{mid}' needs numeric start and end"))
            continue
        if not (0 <= s < e <= duration + 0.05):
            out.append(Finding(
                "error", "moment-timing",
                f"moment '{mid}' {s}s..{e}s is outside the clean video (0..{duration}s) or empty",
            ))
    return out


__all__ = ["Finding", "MatteResult", "extract_matte_qa_sheet", "frame_range", "lint", "make_matte", "render"]
