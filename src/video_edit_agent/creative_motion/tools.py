"""The thin creative tools: render, matte, lint. Each does one mechanical thing and judges nothing visual."""
from __future__ import annotations

import ast
import json
import math
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from video_edit_agent.core import temp_root as temp_mod
from video_edit_agent.creative_motion import frames as frames_mod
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
_LTR_SPAN_BDI_RE = re.compile(
    r"<(?P<tag>span|bdi)\b(?P<attrs>[^>]*)>(?P<body>.*?)</(?P=tag)>",
    re.DOTALL,
)
_DIR_LTR_RE = re.compile(r"""\bdir\s*=\s*(?:\{\s*)?["']ltr["'](?:\s*\})?""", re.IGNORECASE)
_NOWRAP_RE = re.compile(r"""(?:whiteSpace\s*:\s*["']nowrap["']|white-space\s*:\s*nowrap|whitespace-nowrap)""", re.IGNORECASE)
_MULTIWORD_LATIN_INNER_RE = re.compile(
    r"\b[A-Za-z][A-Za-z0-9.+/_-]*(?:[ \t]+[A-Za-z0-9][A-Za-z0-9.+/_-]*)+\b"
)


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


# --- snapshot stills (single bundle + N remotion still + contact sheet) --------------------------------------


@dataclass
class SnapshotResult:
    out_dir: Path
    frames: list[tuple[int, float, Path]]  # (frame_index, time_s, png_path)
    contact_sheet: Path


def select_critical_frames(
    creative_dir: Path,
    workspace: Path,
    meta: dict | None = None,
    *,
    count: int = 5,
) -> list[int]:
    """Automatically select `count` (default 5) critical timeline frames for pre-preview QA snapshots."""
    cdir = Path(creative_dir)
    ws = Path(workspace)
    m = meta if isinstance(meta, dict) else _meta(ws)
    fps = float(m.get("fps") or 30.0)
    base_total = max(1, int(m.get("durationInFrames") or 1))

    pb_doc = _load_json_dict(cdir / "production_brief.json")
    rec_frames = pb_doc.get("recommended_duration_frames") if isinstance(pb_doc, dict) else None
    total = max(base_total, int(rec_frames)) if isinstance(rec_frames, int) and not isinstance(rec_frames, bool) else base_total
    last_f = max(0, total - 1)
    want = max(1, min(int(count), total))

    def _clamp(f: int) -> int:
        return max(0, min(int(f), last_f))

    candidates: list[int] = []
    # 1. Beat midpoints from production_brief.json (if present)
    if isinstance(pb_doc, dict) and isinstance(pb_doc.get("beats"), list):
        for beat in pb_doc["beats"]:
            if not isinstance(beat, dict):
                continue
            timing = beat.get("timing")
            if isinstance(timing, dict):
                sf, ef = timing.get("start_frame"), timing.get("end_frame")
                if isinstance(sf, int) and isinstance(ef, int) and not isinstance(sf, bool) and not isinstance(ef, bool):
                    candidates.append(_clamp((sf + ef) // 2))
                elif isinstance(timing.get("start_s"), (int, float)) and isinstance(timing.get("end_s"), (int, float)):
                    mid_s = (float(timing["start_s"]) + float(timing["end_s"])) / 2.0
                    candidates.append(_clamp(round(mid_s * fps)))

    # 2. Moment midpoints from moments.json (if present)
    moments_data = moments_mod.load(cdir)
    if isinstance(moments_data, dict) and isinstance(moments_data.get("moments"), list):
        for item in moments_data["moments"]:
            if not isinstance(item, dict):
                continue
            try:
                mid_s = (float(item["start"]) + float(item["end"])) / 2.0
            except (KeyError, TypeError, ValueError):
                continue
            candidates.append(_clamp(round(mid_s * fps)))

    unique_cands = sorted(set(candidates))
    selected: list[int] = []
    if len(unique_cands) >= want:
        if want == 1:
            selected = [unique_cands[len(unique_cands) // 2]]
        else:
            for i in range(want):
                idx = round(i * (len(unique_cands) - 1) / (want - 1))
                f = unique_cands[idx]
                if f not in selected:
                    selected.append(f)
    else:
        selected = list(unique_cands)

    # Fill remaining slots from canonical anchor ratios (hook, early-mid, center, late-mid, outro)
    anchors = (0.08, 0.28, 0.50, 0.72, 0.92)
    for ratio in anchors:
        if len(selected) >= want:
            break
        cand = _clamp(round(last_f * ratio))
        if cand not in selected:
            selected.append(cand)

    # Last-resort fill for tiny compositions
    cur = 0
    while len(selected) < want and cur <= last_f:
        if cur not in selected:
            selected.append(cur)
        cur += 1

    return sorted(selected[:want])


def render_stills(
    workspace: Path,
    creative_dir: Path | None = None,
    *,
    frames: list[int] | None = None,
    out_dir: Path | None = None,
    composition: str = "Main",
    scale: float = 0.5,
    timeout: float = 600,
    temp: temp_mod.TempRoot | None = None,
) -> SnapshotResult:
    """Bundle the Remotion workspace ONCE in a temp dir, render critical frames via `remotion still`,
    and assemble a QA contact sheet under `edit/creative/qa/snapshots/`."""
    ws = Path(workspace)
    cdir = Path(creative_dir) if creative_dir is not None else ws.parent
    rt = runtime_mod.require_ready(ws)
    meta = _meta(ws)
    fps = float(meta.get("fps") or 30.0)
    base_total = max(1, int(meta.get("durationInFrames") or 1))
    pb_doc = _load_json_dict(cdir / "production_brief.json")
    rec_frames = pb_doc.get("recommended_duration_frames") if isinstance(pb_doc, dict) else None
    total = max(base_total, int(rec_frames)) if isinstance(rec_frames, int) and not isinstance(rec_frames, bool) else base_total
    last_f = max(0, total - 1)

    if frames is not None:
        cleaned: list[int] = []
        for raw_f in frames:
            val = max(0, min(int(raw_f), last_f))
            if val not in cleaned:
                cleaned.append(val)
        if not cleaned:
            raise ValueError("frames must contain at least one frame index")
        selected = cleaned
    else:
        selected = select_critical_frames(cdir, ws, meta, count=5)

    snap_dir = Path(out_dir) if out_dir is not None else (cdir / "qa" / "snapshots")
    snap_dir.mkdir(parents=True, exist_ok=True)
    eff_temp = temp if temp is not None else _project_temp(ws)
    proc_env = temp_mod.subprocess_env(eff_temp)

    bundle_parent = eff_temp.path if eff_temp.path.is_dir() else None
    with tempfile.TemporaryDirectory(prefix="remotion-bundle-", dir=str(bundle_parent) if bundle_parent else None) as tmp_bundle:
        bundle_dir = Path(tmp_bundle) / "bundle"
        bundle_cmd = [
            str(rt.remotion_cli),
            "bundle",
            "src/index.ts",
            "--out-dir",
            str(bundle_dir),
            "--log",
            "error",
        ]
        bproc = subprocess.run(
            bundle_cmd,
            cwd=str(ws),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=proc_env,
        )
        if bproc.returncode != 0 or not bundle_dir.is_dir():
            raise StudioUnavailable(
                f"Remotion bundle failed:\n{(bproc.stderr or bproc.stdout)[-1800:]}"
            )

        rendered: list[tuple[int, float, Path]] = []
        sheet_inputs: list[tuple[float, Path]] = []
        for frame_idx in selected:
            still_path = snap_dir / f"still-f{frame_idx:05d}.png"
            still_cmd = [
                str(rt.remotion_cli),
                "still",
                str(bundle_dir),
                composition,
                str(still_path.resolve()),
                "--frame",
                str(frame_idx),
                "--browser-executable",
                str(rt.browser),
                "--log",
                "error",
            ]
            if scale != 1.0:
                still_cmd += ["--scale", str(scale)]
            sproc = subprocess.run(
                still_cmd,
                cwd=str(ws),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=proc_env,
            )
            if sproc.returncode != 0 or not still_path.is_file():
                raise StudioUnavailable(
                    f"Remotion still failed at frame {frame_idx}:\n{(sproc.stderr or sproc.stdout)[-1800:]}"
                )
            t_sec = round(frame_idx / fps, 3)
            rendered.append((frame_idx, t_sec, still_path))
            sheet_inputs.append((t_sec, still_path))

    sheet_path = frames_mod.contact_sheet(sheet_inputs, snap_dir / "snapshots-sheet.jpg")
    return SnapshotResult(out_dir=snap_dir, frames=rendered, contact_sheet=sheet_path)


# --- matte (generic subject cutout primitive) ----------------------------------------------------------------


@dataclass
class MatteResult:
    path: Path
    public_name: str  # what to pass to staticFile()
    sample_fps: float = 6.0
    qa_sheet_path: Path | None = None
    meta_path: Path | None = None


MATTE_DEFAULT_WIDTH = 1080
MATTE_MAX_DURATION_SEC = 10.0


def _matte_size(canvas_w: int, canvas_h: int, width: int | None) -> tuple[int, int]:
    """Cutout pixel size: `width` wide at the canvas aspect (even dims), never above the canvas."""
    if not width or width >= canvas_w:
        return canvas_w, canvas_h
    w = max(2, int(width) // 2 * 2)
    h = max(2, round(canvas_h * w / canvas_w) // 2 * 2)
    return w, h


def _matte_frame_boundary(seconds: float, fps: float) -> int:
    """Exact first frame index kept by ffmpeg's `trim=start=<seconds>` filter (ceil with 1e-6 epsilon)."""
    return max(0, math.ceil(float(seconds) * float(fps) - 1e-6))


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
    allow_long_matte: bool = False,
) -> MatteResult:
    """Subject cutout (alpha WebM) of the clean video between start..end, staged under public/matte/.
    It is a primitive: where the cutout goes in the layer stack is the model's decision in TSX.

    `width` is the cutout's pixel width (height follows the canvas aspect). Edge refinement costs
    roughly with pixel count, so the default is a practical creative size; Remotion scales the layer
    to the canvas. Pass `None` for full canvas resolution. `sample_fps` overrides the mask sampling
    rate (defaults to matching `source_fps` from `public/meta.json` to prevent ghosting). Clips
    longer than `MATTE_MAX_DURATION_SEC` (10.0s) are rejected unless `allow_long_matte=True`.
    Writes a sidecar `<name>.meta.json` beside every `.webm` with `start_sec`, `end_sec`, and
    `source_fps`. An identical request is reused, not redone."""
    from video_edit_agent.core.media import run
    from video_edit_agent.subject import detect
    from video_edit_agent.subject.compositor import render_subject_cutout
    from video_edit_agent.subject.segment import resolve_sample_fps

    if end <= start:
        raise ValueError("matte range is empty")
    duration = float(end) - float(start)
    if duration > MATTE_MAX_DURATION_SEC + 1e-9 and not allow_long_matte:
        raise ValueError(
            f"Matte clip duration ({duration:.2f}s) exceeds the {MATTE_MAX_DURATION_SEC:.1f}s limit; "
            "split into shorter behind-subject windows or pass --allow-long-matte to override."
        )
    if sample_fps is not None:
        resolve_sample_fps(sample_fps)
    if not detect.is_available():
        raise StudioUnavailable(
            "Subject isolation is not available (needs the 'subject' extra: mediapipe + opencv). "
            "Text behind the speaker cannot be done truthfully without it."
        )
    meta = _meta(workspace)
    source_fps = float(meta["fps"])
    eff_fps = resolve_sample_fps(source_fps if sample_fps is None else sample_fps)
    size = _matte_size(int(meta["width"]), int(meta["height"]), width)
    safe = _safe_matte_name(name)
    out = Path(workspace) / "public" / "matte" / f"{safe}.webm"
    out.parent.mkdir(parents=True, exist_ok=True)
    meta_out = out.with_suffix(".meta.json")
    stamp = out.with_suffix(".webm.key")
    qa_root = Path(qa_dir) if qa_dir is not None else (Path(workspace).parent / "qa")
    qa_out = qa_root / f"matte_{safe}_edges.jpg"
    try:
        cv = Path(clean_video)
        st = cv.stat()
        key = (
            f"{cv.name}|{st.st_size}|{int(st.st_mtime)}|{start:.3f}|{end:.3f}|"
            f"{size[0]}x{size[1]}|{source_fps:.4f}|{eff_fps:.2f}"
        )
    except OSError:
        key = ""

    def _write_matte_meta() -> Path:
        payload = {
            "start_sec": round(float(start), 4),
            "end_sec": round(float(end), 4),
            "duration_sec": round(duration, 4),
            "source_fps": source_fps,
            "sample_fps": eff_fps,
            "start_frame": _matte_frame_boundary(start, source_fps),
            "end_frame": _matte_frame_boundary(end, source_fps),
            "width": size[0],
            "height": size[1],
            "public_name": f"matte/{out.name}",
        }
        meta_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return meta_out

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
        _write_matte_meta()
        print(
            f"[matte] Reusing cached '{safe}' ({start:.2f}s..{end:.2f}s @ {eff_fps:.2f} fps)",
            flush=True,
        )
        return MatteResult(
            path=out,
            public_name=f"matte/{out.name}",
            sample_fps=eff_fps,
            qa_sheet_path=_maybe_qa(cache_hit=True),
            meta_path=meta_out,
        )  # same window, size, and sample_fps: reuse

    print(
        f"[matte] Generating '{safe}' ({start:.2f}s..{end:.2f}s, {duration:.2f}s @ {eff_fps:.2f} fps, "
        f"{size[0]}x{size[1]})...",
        flush=True,
    )
    cut = render_subject_cutout(
        Path(clean_video), start, end, Path(cache_dir),
        sample_fps=eff_fps, output_fps=source_fps,
        output_size=size, refine=True,
    )
    if cut is None:
        raise StudioUnavailable("No usable subject mask was found in that range.")
    print(f"[matte] Encoding alpha WebM '{out.name}' (frame-accurate trim, PTS reset)...", flush=True)
    proc = run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(cut),
            "-vf", f"trim=start=0:end={duration:.6f},setpts=PTS-STARTPTS",
            "-an", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
            "-b:v", "0", "-crf", "30", str(out),
        ],
        timeout=600, env=temp_mod.subprocess_env(_project_temp(workspace)),
    )
    if proc.returncode != 0 or not out.is_file():
        raise StudioUnavailable(f"Could not encode the alpha cutout as WebM: {proc.stderr[-400:]}")
    if key:
        stamp.write_text(key, encoding="utf-8")
    _write_matte_meta()
    print(f"[matte] Ready: public/matte/{out.name} (+ {meta_out.name})", flush=True)
    return MatteResult(
        path=out,
        public_name=f"matte/{out.name}",
        sample_fps=eff_fps,
        qa_sheet_path=_maybe_qa(cache_hit=False),
        meta_path=meta_out,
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


_JS_CONST_NUM_RE = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*([^;\n]+);?")
_EXPORT_COMP_RE = re.compile(
    r"\b(?:export\s+)?(?:const|function)\s+([A-Z][A-Za-z0-9_]*)\b"
)
_JSX_TAG_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9_]*)\b")
_MATTE_WEBM_RE = re.compile(r"^matte/[^/]+\.webm$", re.IGNORECASE)


def _strip_js_comments(text: str) -> str:
    """Remove `//` and `/* ... */` comments outside string literals."""
    out: list[str] = []
    i, n = 0, len(text)
    quote: str | None = None
    escaped = False
    while i < n:
        ch = text[i]
        if quote is not None:
            out.append(ch)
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
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i = min(n, i + 2)
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _eval_float_expr(expr: str, env: dict[str, float]) -> float | None:
    """Safely evaluate a simple numeric Remotion expression as float (never calls `eval`)."""
    cleaned = expr.strip()
    if not cleaned:
        return None
    cleaned = re.sub(r"\bMath\.(round|floor|ceil)\s*\(", r"\1(", cleaned)
    cleaned = re.sub(r"\bmeta\.fps\b", "fps", cleaned)
    try:
        tree = ast.parse(cleaned, mode="eval")
    except SyntaxError:
        return None

    def _visit(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id in env:
                return float(env[node.id])
            raise ValueError(node.id)
        if isinstance(node, ast.UnaryOp):
            val = _visit(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +val
            if isinstance(node.op, ast.USub):
                return -val
            raise ValueError("unary")
        if isinstance(node, ast.BinOp):
            left = _visit(node.left)
            right = _visit(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ValueError("div0")
                return left / right
            raise ValueError("binop")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) == 1:
            arg = _visit(node.args[0])
            if node.func.id == "round":
                return float(round(arg))
            if node.func.id == "floor":
                return float(math.floor(arg))
            if node.func.id == "ceil":
                return float(math.ceil(arg))
        raise ValueError("unsupported")

    try:
        res = _visit(tree)
    except ValueError:
        return None
    if not math.isfinite(res):
        return None
    return res


def _eval_frame_expr(expr: str, env: dict[str, float]) -> int | None:
    """Safely evaluate a simple numeric Remotion frame expression (never calls `eval`)."""
    val = _eval_float_expr(expr, env)
    return round(val) if val is not None else None


def _extract_jsx_prop_expr(attrs: str, prop_name: str) -> str | None:
    """Extract the value expression for `propName={...}` or `propName="..."` from JSX tag attributes."""
    m = re.search(rf"\b{re.escape(prop_name)}\s*=\s*", attrs)
    if m is None:
        return None
    i = m.end()
    n = len(attrs)
    if i >= n:
        return None
    if attrs[i] == "{":
        depth = 0
        start = i + 1
        quote: str | None = None
        escaped = False
        while i < n:
            ch = attrs[i]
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
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return attrs[start:i].strip()
            i += 1
        return None
    if attrs[i] in ("'", '"'):
        q = attrs[i]
        end = attrs.find(q, i + 1)
        return attrs[i + 1 : end].strip() if end != -1 else None
    return None


def _scan_jsx_tags(text: str) -> list[tuple[int, bool, str, str, bool]]:
    """Return `(pos, is_closing, tag_name, attrs, self_closing)` for JSX tags in `text`."""
    tags: list[tuple[int, bool, str, str, bool]] = []
    n = len(text)
    for m in _JSX_TAG_RE.finditer(text):
        is_closing = bool(m.group(1))
        name = m.group(2)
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
                raw_attrs = text[m.end() : i]
                self_closing = raw_attrs.rstrip().endswith("/")
                if self_closing:
                    raw_attrs = raw_attrs.rstrip()[:-1]
                tags.append((m.start(), is_closing, name, raw_attrs, self_closing))
                break
            i += 1
    return tags


def _collect_numeric_env(text: str, fps: float) -> dict[str, float]:
    env: dict[str, float] = {"fps": fps, "FPS": fps}
    for _ in range(2):
        for m in _JS_CONST_NUM_RE.finditer(text):
            name, expr = m.group(1), m.group(2).strip()
            if name in env or len(expr) > 80:
                continue
            val = _eval_frame_expr(expr, env)
            if val is not None:
                env[name] = float(val)
    return env


@dataclass
class _MattePlacement:
    rel: str
    ref: str
    seq_from: int | None
    seq_dur: int | None
    has_seq: bool
    start_from: int | None
    start_from_expr: str | None
    end_at: int | None
    playback_rate: float | None
    playback_rate_expr: str | None
    component: str | None
    active_start: int | None = None
    active_end: int | None = None


def _enclosing_component(comp_positions: list[tuple[int, str]], pos: int) -> str | None:
    owner: str | None = None
    for cpos, cname in comp_positions:
        if cpos <= pos:
            owner = cname
        else:
            break
    return owner


def _current_seq(seq_stack: list[tuple[int | None, int | None]]) -> tuple[int | None, int | None, bool]:
    if not seq_stack:
        return 0, None, False
    total_from: int | None = 0
    eff_end: int | None = None
    cur_base: int | None = 0
    for sf, sd in seq_stack:
        if sf is None or cur_base is None:
            total_from = None
            cur_base = None
        else:
            cur_base += sf
            total_from = cur_base
        if sd is not None and cur_base is not None:
            cand_end = cur_base + sd
            eff_end = cand_end if eff_end is None else min(eff_end, cand_end)
    eff_dur = (
        max(0, eff_end - total_from)
        if (eff_end is not None and total_from is not None)
        else None
    )
    return total_from, eff_dur, True


def _matte_sync_findings(ws: Path, meta: dict, sources: list[Path]) -> list[Finding]:
    """Detect `MATTE_SYNC_MISMATCH`: matte `<OffthreadVideo>`/`<Video>` non-zero startFrom, playbackRate
    mismatch with base video, start offset mismatch, or overlapping mattes."""
    findings: list[Finding] = []
    ws_fps = float(meta.get("fps") or 30.0)
    placements: list[_MattePlacement] = []
    base_playback_rates: list[float] = []
    # Map component name -> list of `(seq_from, seq_dur)` when mounted inside a `<Sequence>` in another file
    component_mounts: dict[str, list[tuple[int | None, int | None]]] = {}

    for p in sources:
        raw_text = p.read_text(encoding="utf-8", errors="replace")
        text = _strip_js_comments(raw_text)
        rel = p.relative_to(ws).as_posix()
        env = _collect_numeric_env(text, ws_fps)
        comp_positions = [(m.start(), m.group(1)) for m in _EXPORT_COMP_RE.finditer(text)]
        seq_stack: list[tuple[int | None, int | None]] = []

        for pos, is_closing, tag, attrs, self_closing in _scan_jsx_tags(text):
            if tag == "Sequence":
                if is_closing:
                    if seq_stack:
                        seq_stack.pop()
                elif not self_closing:
                    from_expr = _extract_jsx_prop_expr(attrs, "from")
                    dur_expr = _extract_jsx_prop_expr(attrs, "durationInFrames")
                    sf_val = 0 if from_expr is None else _eval_frame_expr(from_expr, env)
                    sd_val = None if dur_expr is None else _eval_frame_expr(dur_expr, env)
                    seq_stack.append((sf_val, sd_val))
                continue

            if is_closing:
                continue

            if tag in ("OffthreadVideo", "Video", "Html5Video"):
                sf_match = _STATIC_FILE_RE.search(attrs)
                if sf_match is None:
                    continue
                ref = sf_match.group("p").strip().replace("\\", "/").lstrip("./")
                rate_expr = _extract_jsx_prop_expr(attrs, "playbackRate")
                rate_val = 1.0 if rate_expr is None else _eval_float_expr(rate_expr, env)
                if ref == "clean.mp4":
                    if rate_val is not None:
                        base_playback_rates.append(rate_val)
                    continue
                if not _MATTE_WEBM_RE.match(ref):
                    continue
                start_from_expr = _extract_jsx_prop_expr(attrs, "startFrom")
                end_at_expr = _extract_jsx_prop_expr(attrs, "endAt")
                start_from_val = 0 if start_from_expr is None else _eval_frame_expr(start_from_expr, env)
                end_at_val = None if end_at_expr is None else _eval_frame_expr(end_at_expr, env)
                seq_from, seq_dur, has_seq = _current_seq(seq_stack)
                placements.append(
                    _MattePlacement(
                        rel=rel,
                        ref=ref,
                        seq_from=seq_from,
                        seq_dur=seq_dur,
                        has_seq=has_seq,
                        start_from=start_from_val,
                        start_from_expr=start_from_expr,
                        end_at=end_at_val,
                        playback_rate=rate_val,
                        playback_rate_expr=rate_expr,
                        component=_enclosing_component(comp_positions, pos),
                    )
                )
            elif tag[0].isupper() and seq_stack:
                seq_from, seq_dur, _ = _current_seq(seq_stack)
                component_mounts.setdefault(tag, []).append((seq_from, seq_dur))

    base_rate = base_playback_rates[0] if base_playback_rates else 1.0

    # Expand placements in modular moment components mounted inside a parent <Sequence>
    resolved_placements: list[_MattePlacement] = []
    for pl in placements:
        if not pl.has_seq and pl.component and pl.component in component_mounts:
            for parent_from, parent_dur in component_mounts[pl.component]:
                resolved_placements.append(
                    _MattePlacement(
                        rel=pl.rel,
                        ref=pl.ref,
                        seq_from=parent_from,
                        seq_dur=parent_dur,
                        has_seq=True,
                        start_from=pl.start_from,
                        start_from_expr=pl.start_from_expr,
                        end_at=pl.end_at,
                        playback_rate=pl.playback_rate,
                        playback_rate_expr=pl.playback_rate_expr,
                        component=pl.component,
                    )
                )
        else:
            resolved_placements.append(pl)

    # Validate each placement against strict matte rules + sidecar .meta.json
    for pl in resolved_placements:
        # 1. Strict rule: matte <OffthreadVideo>/<Video> MUST NOT set a non-zero startFrom
        if pl.start_from_expr is not None and (pl.start_from is None or pl.start_from != 0):
            findings.append(
                Finding(
                    "error",
                    "MATTE_SYNC_MISMATCH",
                    f"{pl.rel}: matte '{pl.ref}' sets non-zero startFrom={pl.start_from_expr!r}; "
                    "matte videos must play from frame 0 inside <Sequence from={start_frame}> with "
                    "startFrom omitted or 0 to prevent keyframe/frame drift.",
                )
            )

        # 2. Strict rule: matte playbackRate MUST match base video playbackRate
        if pl.playback_rate_expr is not None:
            if pl.playback_rate is None or abs(pl.playback_rate - base_rate) > 1e-4:
                findings.append(
                    Finding(
                        "error",
                        "MATTE_SYNC_MISMATCH",
                        f"{pl.rel}: matte '{pl.ref}' sets playbackRate={pl.playback_rate_expr!r} "
                        f"which differs from base video playbackRate={base_rate:g}; mismatched playbackRate causes ghosting.",
                    )
                )
        elif abs(1.0 - base_rate) > 1e-4:
            findings.append(
                Finding(
                    "error",
                    "MATTE_SYNC_MISMATCH",
                    f"{pl.rel}: matte '{pl.ref}' uses default playbackRate=1 while base video uses "
                    f"playbackRate={base_rate:g}; mismatched playbackRate causes ghosting.",
                )
            )

        matte_file = ws / "public" / pl.ref
        meta_file = matte_file.with_suffix(".meta.json")
        mmeta = _load_json_dict(meta_file)
        if mmeta is None:
            continue
        try:
            start_sec = float(mmeta["start_sec"])
            end_sec = float(mmeta["end_sec"])
            source_fps = float(mmeta["source_fps"])
        except (KeyError, TypeError, ValueError):
            continue

        if abs(source_fps - ws_fps) > 0.05:
            findings.append(
                Finding(
                    "error",
                    "MATTE_SYNC_MISMATCH",
                    f"{pl.rel}: matte '{pl.ref}' was generated at source_fps={source_fps} "
                    f"but workspace meta.json fps={ws_fps}; regenerate the matte to avoid ghosting.",
                )
            )

        raw_start_frame = mmeta.get("start_frame")
        raw_end_frame = mmeta.get("end_frame")
        expected_start_frame = (
            int(raw_start_frame)
            if isinstance(raw_start_frame, (int, float)) and not isinstance(raw_start_frame, bool)
            else _matte_frame_boundary(start_sec, source_fps)
        )
        expected_end_frame = (
            int(raw_end_frame)
            if isinstance(raw_end_frame, (int, float)) and not isinstance(raw_end_frame, bool)
            else _matte_frame_boundary(end_sec, source_fps)
        )
        clip_frames = max(1, expected_end_frame - expected_start_frame)

        if pl.seq_from is not None and pl.start_from is not None:
            effective_origin = pl.seq_from - pl.start_from
            if pl.start_from == 0 and effective_origin != expected_start_frame:
                findings.append(
                    Finding(
                        "error",
                        "MATTE_SYNC_MISMATCH",
                        f"{pl.rel}: matte '{pl.ref}' covers {start_sec:.2f}s..{end_sec:.2f}s "
                        f"(expected exact start_frame={expected_start_frame} at {source_fps:g}fps), "
                        f"but placement has Sequence from={pl.seq_from} and startFrom={pl.start_from} "
                        f"(aligned origin frame {effective_origin}, drift={effective_origin - expected_start_frame:+d}f); "
                        "match start_frame exactly with zero frame drift to prevent ghosting.",
                    )
                )
            active_start = pl.seq_from
            remaining = max(1, clip_frames - max(0, pl.start_from))
            if pl.end_at is not None and pl.end_at > pl.start_from:
                remaining = min(remaining, pl.end_at - pl.start_from)
            active_end = active_start + remaining
            if pl.seq_dur is not None:
                active_end = min(active_end, active_start + max(0, pl.seq_dur))
            if active_end > active_start:
                pl.active_start = active_start
                pl.active_end = active_end

    # Detect overlapping matte placements on the timeline
    timed = [p for p in resolved_placements if p.active_start is not None and p.active_end is not None]
    for i in range(len(timed)):
        for j in range(i + 1, len(timed)):
            a, b = timed[i], timed[j]
            assert a.active_start is not None and a.active_end is not None
            assert b.active_start is not None and b.active_end is not None
            if max(a.active_start, b.active_start) < min(a.active_end, b.active_end):
                findings.append(
                    Finding(
                        "error",
                        "MATTE_SYNC_MISMATCH",
                        f"overlapping matte clips: '{a.ref}' ({a.rel}, frames {a.active_start}..{a.active_end}) "
                        f"overlaps temporally with '{b.ref}' ({b.rel}, frames {b.active_start}..{b.active_end}); "
                        "simultaneous mattes cause double-alpha ghosting.",
                    )
                )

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


def _detect_creative_motion_scenes(cdir: Path, ws: Path, sources: list[Path] | None = None) -> list[str]:
    """Return short labels of active creative_motion scenes found in `moments.json` or `workspace/src/`."""
    detected: list[str] = []
    moments_data = moments_mod.load(cdir)
    if isinstance(moments_data, dict) and moments_data.get("moments"):
        detected.append(f"{len(moments_data['moments'])} moment(s) in moments.json")
    src_files = sources if sources is not None else [
        p for p in sorted((ws / "src").rglob("*")) if p.is_file() and p.suffix in SOURCE_SUFFIXES
    ]
    moment_files = [p for p in src_files if "moments" in p.relative_to(ws).parts]
    if moment_files:
        detected.append(f"{len(moment_files)} scene file(s) in src/moments/")
    for p in src_files:
        text = p.read_text(encoding="utf-8", errors="replace")
        if "<Sequence" in text or "matte/" in text or "sfx/" in text:
            detected.append(p.relative_to(ws).as_posix())
            break
    return detected


def _load_json_any(path: Path):
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _brief_outro_tail_s(cdir: Path) -> float:
    doc = _load_json_dict(cdir / "production_brief.json")
    if not isinstance(doc, dict):
        return 0.0
    raw = doc.get("outro_tail_s")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw)):
        return max(0.0, float(raw))
    return 0.0


def _production_brief_findings(
    cdir: Path,
    ws: Path,
    meta: dict,
    sources: list[Path] | None = None,
) -> list[Finding]:
    """Technical contract check for `production_brief.md` and `production_brief.json`."""
    from video_edit_agent.creative_motion import production_brief as pb_mod

    md_path = pb_mod.production_brief_md_path(cdir)
    json_path = pb_mod.production_brief_json_path(cdir)
    findings: list[Finding] = []

    if not md_path.is_file():
        active_scenes = _detect_creative_motion_scenes(cdir, ws, sources)
        scene_note = (
            f"creative_motion scenes detected ({', '.join(active_scenes)}), but "
            if active_scenes
            else ""
        )
        findings.append(Finding(
            "warning",
            "missing-production-brief",
            f"{scene_note}edit/creative/production_brief.md has not been compiled "
            "(run `videoedit studio compile-brief <video>`)",
        ))

    if json_path.is_file():
        doc = pb_mod.load_production_brief(cdir)
        transcript_doc = _load_json_dict(ws / "public" / "transcript.json")
        ref_doc = _load_json_dict(cdir / "reference_analysis.json")
        captions_raw = _load_json_any(ws / "public" / "captions.json")
        if captions_raw is None:
            captions_raw = _load_json_any(cdir / "caption_blocks.json")
        extra_text = _extra_allowed_text(cdir)
        outro_tail = _brief_outro_tail_s(cdir)
        issues = pb_mod.validate_production_brief(
            doc,
            meta=meta,
            transcript=transcript_doc,
            reference_analysis=ref_doc,
            captions=captions_raw,
            allowed_extra_text=extra_text,
            outro_tail_s=outro_tail if outro_tail > 0.0 else None,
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
        for m in _LTR_SPAN_BDI_RE.finditer(text):
            attrs = m.group("attrs")
            if not _DIR_LTR_RE.search(attrs):
                continue
            if _NOWRAP_RE.search(attrs):
                continue
            body_plain = re.sub(r"<[^>]+>", " ", m.group("body")).strip()
            mw = _MULTIWORD_LATIN_INNER_RE.search(body_plain)
            if mw is not None:
                tag = m.group("tag")
                phrase = " ".join(mw.group(0).split())
                findings.append(Finding(
                    "warning",
                    "bidi-ltr-missing-nowrap",
                    f"{rel}: <{tag} dir=\"ltr\"> with multi-word Latin '{phrase}' is missing "
                    'whiteSpace: "nowrap" (white-space: nowrap); add it to prevent BiDi line-break scrambling.',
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

    allowed = _allowed_text(cdir, ws)
    sources = [p for p in sorted((ws / "src").rglob("*")) if p.is_file() and p.suffix in SOURCE_SUFFIXES]
    out += _production_brief_findings(cdir, ws, meta, sources=sources)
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
    out += _matte_sync_findings(ws, meta, sources)
    out += _asset_manifest_findings(cdir, ws, sources)
    out += _execution_contract_findings(cdir, ws, sources)

    data = moments_mod.load(cdir)
    outro_tail = _brief_outro_tail_s(cdir)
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
        if not (0 <= s < e <= duration + outro_tail + 0.05):
            out.append(
                Finding(
                    "error",
                    "moment-timing",
                    f"moment '{mid}' {s}s..{e}s is outside the clean video (0..{duration + outro_tail:g}s) or empty",
                )
            )
    return out


from video_edit_agent.creative_motion.arabic_typography import (
    BEHIND_SUBJECT_DEFAULT_Y_RATIO,
    KASHIDA,
    NON_LEFT_CONNECTING_LETTERS,
    BehindSubjectTextLayout,
    apply_behind_subject_kashida,
    behind_subject_typography_layout,
)
from video_edit_agent.creative_motion.production_brief import (
    compile_production_brief,
    load_production_brief,
    render_production_brief_markdown,
    save_production_brief,
    validate_production_brief,
)
from video_edit_agent.creative_motion.reference_analysis import (
    load_reference_analysis,
    prepare_reference_analysis,
    save_reference_analysis,
    validate_reference_analysis,
)
from video_edit_agent.creative_motion.workspace import (
    GOOGLE_FONTS_OFL_CATALOG,
    PREFERRED_USER_SFX_KEYWORDS,
    USER_FONTS_DIR_ENV,
    USER_SFX_DIR_ENV,
    stage_audio_assets,
    stage_fonts,
)

__all__ = [
    "BEHIND_SUBJECT_DEFAULT_Y_RATIO",
    "GOOGLE_FONTS_OFL_CATALOG",
    "KASHIDA",
    "MATTE_DEFAULT_WIDTH",
    "MATTE_MAX_DURATION_SEC",
    "NON_LEFT_CONNECTING_LETTERS",
    "PREFERRED_USER_SFX_KEYWORDS",
    "USER_FONTS_DIR_ENV",
    "USER_SFX_DIR_ENV",
    "BehindSubjectTextLayout",
    "Finding",
    "MatteResult",
    "SnapshotResult",
    "apply_behind_subject_kashida",
    "behind_subject_typography_layout",
    "compile_production_brief",
    "extract_matte_qa_sheet",
    "frame_range",
    "lint",
    "load_production_brief",
    "load_reference_analysis",
    "make_matte",
    "prepare_reference_analysis",
    "render",
    "render_production_brief_markdown",
    "render_stills",
    "save_production_brief",
    "save_reference_analysis",
    "select_critical_frames",
    "stage_audio_assets",
    "stage_fonts",
    "validate_production_brief",
    "validate_reference_analysis",
]
