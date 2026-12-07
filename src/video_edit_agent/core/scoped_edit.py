"""The scoped (surgical / content) edit: the minimum capability set for what the user actually asked for.

It reuses the same editorial, caption and render primitives as the full pipeline but never touches B-roll, motion,
the headline/rhythm director, brand treatments, reference analysis, the Creative Director, locked treatments or the
Gemini visual QA. Output is a new, versioned file under `<edit>/surgical/`; the source media is never written, every
version keeps its EDL and a plain summary, and `undo_last` steps back without deleting anything.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from video_edit_agent.core.config import AppConfig
from video_edit_agent.core.media import MediaError, content_hash, extract_audio, probe
from video_edit_agent.core.project import ProjectMemory, ProjectPaths
from video_edit_agent.core.schemas import EDL, EDLClip, Transcript, TransitionType
from video_edit_agent.core.scope import EditScope

SCOPED_DIRNAME = "surgical"
HISTORY_FILE = "history.json"
_MIN_PIECE_S = 0.02
_MIN_CUT_S = 0.01


@dataclass
class ScopedResult:
    project_dir: Path
    final_output: Path | None
    version: int | None = None
    edl: EDL | None = None
    transcript: Transcript | None = None
    summary: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    reused_version: bool = False  # the identical request was already rendered; nothing was recomputed


# ---- edit math ---------------------------------------------------------------------------------------------


def _even(n: int) -> int:
    return max(2, n - (n % 2))


def identity_edl(source: Path, duration: float, *, width: int, height: int, fps: float, has_audio: bool) -> EDL:
    clip = EDLClip(
        source_file=str(source), source_in=0.0, source_out=duration, timeline_in=0.0, timeline_out=duration,
        has_real_audio=has_audio, transition_in=TransitionType.HARD_CUT, transition_out=TransitionType.HARD_CUT,
    )
    return EDL(clips=[clip], width=width, height=height, fps=fps)


def apply_trim(edl: EDL, *, lo: float, hi: float) -> EDL:
    """Restricts the EDL to the source window [lo, hi] and re-lays the timeline contiguously."""
    clips: list[EDLClip] = []
    cursor = 0.0
    for clip in edl.clips:
        s, e = max(clip.source_in, lo), min(clip.source_out, hi)
        if e - s < _MIN_PIECE_S:
            continue
        first = not clips
        clips.append(clip.model_copy(update={
            "source_in": s, "source_out": e, "timeline_in": cursor, "timeline_out": cursor + (e - s),
            "transition_in": TransitionType.HARD_CUT if first else clip.transition_in,
            "audio_fade_in_ms": 0 if first else clip.audio_fade_in_ms,
        }))
        cursor += e - s
    if clips:
        clips[-1] = clips[-1].model_copy(update={"audio_fade_out_ms": 0})
    return edl.model_copy(update={"clips": clips})


def removed_ranges(edl: EDL, source_duration: float) -> list[dict]:
    """The source spans NOT present in the edit (head, gaps between kept clips, tail)."""
    spans = sorted((c.source_in, c.source_out) for c in edl.clips)
    cuts: list[dict] = []
    cursor = 0.0
    for s, e in spans:
        if s - cursor >= _MIN_CUT_S:
            cuts.append({"source_start": round(cursor, 3), "source_end": round(s, 3), "seconds": round(s - cursor, 3)})
        cursor = max(cursor, e)
    if source_duration - cursor >= _MIN_CUT_S:
        cuts.append({
            "source_start": round(cursor, 3), "source_end": round(source_duration, 3),
            "seconds": round(source_duration - cursor, 3),
        })
    return cuts


# ---- versions / undo ---------------------------------------------------------------------------------------


def scoped_dir(edit_dir: Path) -> Path:
    return Path(edit_dir) / SCOPED_DIRNAME


def load_history(edit_dir: Path) -> dict:
    p = scoped_dir(edit_dir) / HISTORY_FILE
    if not p.is_file():
        return {"versions": [], "current": None}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"versions": [], "current": None}
    data.setdefault("versions", [])
    data.setdefault("current", None)
    return data


def _save_history(edit_dir: Path, history: dict) -> None:
    d = scoped_dir(edit_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / HISTORY_FILE).write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")


def has_history(edit_dir: Path) -> bool:
    return bool(load_history(edit_dir)["versions"])


def current_version(edit_dir: Path) -> dict | None:
    h = load_history(edit_dir)
    return next((v for v in h["versions"] if v["n"] == h["current"]), None)


def undo_last(edit_dir: Path) -> dict:
    """Makes the previous version current again. Versions and files are kept, so nothing is lost."""
    h = load_history(edit_dir)
    vers = sorted(v["n"] for v in h["versions"])
    cur = h["current"]
    if cur is None or cur not in vers or vers.index(cur) == 0:
        raise KeyError("There is no earlier edited version to go back to.")
    h["current"] = vers[vers.index(cur) - 1]
    _save_history(edit_dir, h)
    return next(v for v in h["versions"] if v["n"] == h["current"])


def _stat_sig(p: Path) -> tuple[int, int]:
    st = p.stat()
    return st.st_size, st.st_mtime_ns


def _edl_digest(edl: EDL, scope: EditScope) -> str:
    payload = json.dumps(
        {"edl": edl.model_dump(mode="json"), "captions": scope.captions}, sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _low_confidence_words(transcript: Transcript, threshold: float = 0.6) -> int:
    return sum(1 for s in transcript.segments for w in s.words if w.confidence < threshold)


# ---- the run -----------------------------------------------------------------------------------------------


def run_scoped_edit(
    source_video: Path,
    scope: EditScope,
    *,
    config: AppConfig | None = None,
    offline: bool = False,
    preset_name: str | None = None,
    caption_style_name: str = "word-highlight",
    brand_name: str | None = None,
    brand_path: Path | str | None = None,
    project_root: Path | str | None = None,
    on_progress=None,
    router=None,
) -> ScopedResult:
    """Runs only what `scope` needs. `router` is injectable for tests."""
    if scope.runs_full_pipeline:
        raise ValueError("a creative/legacy scope runs the full pipeline, not the scoped edit")

    def progress(stage: str) -> None:
        if on_progress:
            on_progress(stage)

    source_video = Path(source_video)
    cfg = config or AppConfig.load(project_dir=source_video.parent)
    offline = offline or cfg.offline
    paths = ProjectPaths.for_source(source_video)
    paths.ensure()
    memory = ProjectMemory.load_or_new(paths)
    memory.source_inventory.append(str(source_video))
    warnings: list[str] = []
    original_sig = _stat_sig(source_video)

    def fail(message: str, transcript: Transcript | None = None) -> ScopedResult:
        memory.log_rejected(message)
        memory.save()
        return ScopedResult(project_dir=paths.edit_dir, final_output=None, transcript=transcript, warnings=[message])

    progress("probe")
    try:
        info = probe(source_video)
    except MediaError as exc:
        return fail(f"Could not probe source media: {exc}")

    cleanup: dict = {"performed": False}  # semantic retake removal only runs when it was asked for
    # 1. Speech timing, only when pause/retake decisions or captions need it. Local-first and private.
    transcript: Transcript | None = None
    asr: dict = {"used": False}
    audio_path: Path | None = None
    if scope.needs_asr:
        from video_edit_agent.transcription.base import TranscriptionUnavailable
        from video_edit_agent.transcription.router import (
            TranscriptionRouter,
            load_transcript,
            save_transcript,
        )

        progress("transcribe")
        audio_path = paths.cache_dir / f"{content_hash(source_video)}.wav"
        if not audio_path.exists():
            extract_audio(source_video, audio_path)
        router = router or TranscriptionRouter(
            cfg.transcription, offline=offline, gemini_model=cfg.gemini.transcription_model, prefer_local=True,
        )
        cache = paths.cache_dir / f"{audio_path.stem}.transcript.json"
        cached = load_transcript(cache) if cache.exists() else None
        reused = cached is not None and router.cache_is_valid(cached, accept_any=True)
        if reused:
            transcript = cached
        else:
            try:
                transcript = router.transcribe(audio_path)
            except TranscriptionUnavailable as exc:
                return fail(str(exc))
            save_transcript(transcript, cache)
        asr = {"used": True, "provider": transcript.provider, "model": transcript.model, "reused_cache": reused}
        if transcript.provider not in {"faster-whisper", "openai-whisper", "whisper.cpp"}:
            warnings.append(
                f"No local transcription was available, so {transcript.provider} was used for speech timing "
                "(install faster-whisper for fully local runs)."
            )
        if scope.captions:
            from video_edit_agent.review.corrections import apply_corrections, load_corrections

            corrections = load_corrections(paths.edit_dir / "review")
            if corrections:
                transcript = apply_corrections(transcript, corrections)
        memory.log_decision(
            f"Scoped edit ({scope.mode}): speech timing from {transcript.provider}/{transcript.model or 'unknown'}"
        )

    # 2. The EDL: pause/retake cuts from the transcript, or the whole source; then the head/tail trim.
    progress("edl")
    if preset_name:
        from video_edit_agent.render.export import resolve_preset

        p = resolve_preset(preset_name)
        width, height, fps = p.width, p.height, p.fps
    else:  # keep the source's own frame: a surgical edit does not reframe the video
        width, height = _even(info.width), _even(info.height)
        fps = info.fps if info.fps and info.fps > 0 else 30.0
    if scope.cut_pauses or scope.remove_retakes:
        from video_edit_agent.editorial.planner import build_edl

        assert transcript is not None
        edl, verdicts = build_edl(
            transcript, source_video, crossfade_ms=cfg.editorial.crossfade_ms, width=width, height=height, fps=fps,
            audio_path=audio_path, remove_retakes=scope.remove_retakes,
        )
        edl = edl.model_copy(update={"clips": [c.model_copy(update={"has_real_audio": info.has_audio}) for c in edl.clips]})
        if scope.remove_retakes:
            from video_edit_agent.editorial.cleanup_report import build_report

            cleanup = build_report(transcript, verdicts)
    else:
        edl = identity_edl(source_video, info.duration, width=width, height=height, fps=fps, has_audio=info.has_audio)
    if scope.trims:
        edl = apply_trim(edl, lo=scope.cut_first, hi=max(scope.cut_first, info.duration - scope.cut_last))
    from video_edit_agent.editorial.edl import validate as validate_edl

    try:
        if not edl.clips:
            raise ValueError("nothing would be left after the requested cuts")
        validate_edl(edl)
    except Exception as exc:  # noqa: BLE001
        return fail(f"EDL validation failed: {exc}", transcript)

    # 3. The same request on the same source is not rendered twice.
    digest = _edl_digest(edl, scope)
    history = load_history(paths.edit_dir)
    cur = next((v for v in history["versions"] if v["n"] == history["current"]), None)
    if cur is not None and cur.get("digest") == digest and Path(cur["output"]).is_file():
        return ScopedResult(
            project_dir=paths.edit_dir, final_output=Path(cur["output"]), version=cur["n"], edl=edl,
            transcript=transcript, summary=json.loads(Path(cur["summary"]).read_text(encoding="utf-8")),
            warnings=warnings, reused_version=True,
        )

    n = max((v["n"] for v in history["versions"]), default=0) + 1
    out_dir = scoped_dir(paths.edit_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"v{n:03d}"
    out_path, edl_path, summary_path = out_dir / f"{stem}.mp4", out_dir / f"{stem}.edl.json", out_dir / f"{stem}.summary.json"

    # 4. Captions (content scope only): brand look comes from the resolved brand, nothing else of it is applied.
    caption_burn = None
    if scope.captions:
        progress("captions")
        assert transcript is not None
        from video_edit_agent.brand.loader import resolve_brand_source, resolve_fonts_dir
        from video_edit_agent.captions.brand_style import resolve_brand_caption_style
        from video_edit_agent.captions.engine import write_captions
        from video_edit_agent.core.project_context import find_project_root
        from video_edit_agent.render.composition import CaptionBurn

        root = find_project_root(source_video, project_root)
        bsrc = resolve_brand_source(
            brand_name or cfg.brand, brand_path=brand_path, project_root=root,
            state_dir=paths.edit_dir, cache_dir=paths.cache_dir,
        )
        if bsrc.blocked:
            return fail(
                f"brand kit found in {bsrc.folder} but its profile is unresolved ({bsrc.status}). "
                + " ".join(bsrc.notes),
                transcript,
            )
        style = resolve_brand_caption_style(caption_style_name, bsrc.brand).style
        ass_path = out_dir / f"{stem}.captions.ass"
        write_captions(transcript, edl, style, ass_path, out_dir / f"{stem}.captions.srt")
        caption_burn = CaptionBurn(ass_path=ass_path, fonts_dir=resolve_fonts_dir(bsrc.brand))

    # 5. Render + the technical checks only (duration/streams); no visual or brand QA.
    progress("render")
    from video_edit_agent.qa.technical import run_technical_qa
    from video_edit_agent.render.composition import RenderPlan
    from video_edit_agent.render.export import resolve_preset
    from video_edit_agent.render.export_validation import assert_export_compatible
    from video_edit_agent.render.ffmpeg import render as render_ffmpeg

    preset = dataclasses.replace(
        resolve_preset(preset_name or "reel"), width=edl.width, height=edl.height, fps=edl.fps,
    )
    try:
        render_ffmpeg(RenderPlan(edl=edl, captions=caption_burn), out_path, preset)
    except Exception as exc:  # noqa: BLE001 - reported, never a half-written "final"
        return fail(f"Render failed: {exc}", transcript)
    try:
        assert_export_compatible(out_path, preset)
    except Exception as exc:  # noqa: BLE001
        if preset_name:  # a requested delivery preset must be honoured; a source-sized edit only warns
            return fail(f"Render failed: {exc}", transcript)
        warnings.append(f"Output is source-sized and may not meet delivery-preset limits: {exc}")
    qa_issues = [f"[{i.severity.value}] {i.category}: {i.message}" for i in run_technical_qa(out_path, edl)]

    # 6. Persist: EDL, summary, history. The original is verified untouched.
    from video_edit_agent.editorial.edl import save as save_edl

    save_edl(edl, edl_path)
    cuts = removed_ranges(edl, info.duration)
    kept = edl.total_duration
    summary = {
        "version": n,
        "scope": dataclasses.asdict(scope),
        "active": scope.active(),
        "skipped": scope.skipped(),
        "source": str(source_video),
        "source_duration_s": round(info.duration, 3),
        "output": str(out_path),
        "output_duration_s": round(kept, 3),
        "removed_seconds": round(max(0.0, info.duration - kept), 3),
        "cuts": cuts,
        "clips": len(edl.clips),
        "asr": asr,
        "semantic_cleanup": cleanup,
        "low_confidence_words": _low_confidence_words(transcript) if (transcript and scope.captions) else 0,
        "qa_issues": qa_issues,
        "original_untouched": _stat_sig(source_video) == original_sig,
        "edl": str(edl_path),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    history["versions"].append({
        "n": n, "output": str(out_path), "edl": str(edl_path), "summary": str(summary_path), "digest": digest,
        "scope": dataclasses.asdict(scope),
    })
    history["current"] = n
    _save_history(paths.edit_dir, history)
    memory.render_history.append(f"Scoped edit v{n:03d} ({scope.mode}) rendered to {out_path}")
    memory.save()
    return ScopedResult(
        project_dir=paths.edit_dir, final_output=out_path, version=n, edl=edl, transcript=transcript,
        summary=summary, warnings=warnings,
    )


__all__ = [
    "ScopedResult", "apply_trim", "current_version", "has_history", "identity_edl", "load_history", "removed_ranges",
    "run_scoped_edit", "scoped_dir", "undo_last",
]
