"""Preview-first workflow of an advanced shot: propose -> micro-preview (+ reasons) -> revise -> approve -> lock.

The final render replays the SAME recipe through `render_shot_clip`, the function the preview uses, so approval
locks exactly what was seen. A preview is bound to the recipe it was rendered from (`<preview>.recipe`): once the
recipe changes (a revision) the preview is stale and cannot be approved.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from video_edit_agent.advanced import brand_input, eligibility, planner
from video_edit_agent.advanced import style_dna as sdna
from video_edit_agent.advanced.compose import compose_shot
from video_edit_agent.advanced.fonts import resolve_font
from video_edit_agent.advanced.renderers import registry
from video_edit_agent.advanced.spec import TREATMENT_TYPE, AdvancedShotSpec
from video_edit_agent.core.schemas import EDL, Transcript
from video_edit_agent.localization.interface import t
from video_edit_agent.render.composition import RenderPlan
from video_edit_agent.render.export import resolve_preset
from video_edit_agent.render.ffmpeg import RenderError, render
from video_edit_agent.render.micro_preview import (
    MicroPreviewError,
    slice_edl,
    timeline_to_source_window,
)
from video_edit_agent.review import locked_treatments as locks


class StyleApprovalRequired(RuntimeError):
    """The reference-derived StyleDNA must be shown and approved before the first shot is built."""

    def __init__(self, dna: sdna.StyleDNA):
        self.dna = dna
        super().__init__("STYLE_DNA_APPROVAL_REQUIRED")


class NoEligibleMoment(RuntimeError):
    def __init__(self, rejections: list[eligibility.Rejection]):
        self.rejections = rejections
        super().__init__("NO_ELIGIBLE_MOMENT: " + ", ".join(sorted({r.code for r in rejections})) if rejections else "NO_ELIGIBLE_MOMENT")


@dataclass
class Proposal:
    lock: locks.LockedTreatment
    candidate: eligibility.Candidate
    reasons: list[str]
    rejections: list[eligibility.Rejection] = field(default_factory=list)


# ---- time mapping ---------------------------------------------------------------------------------------------


def source_to_timeline(edl: EDL, t_src: float) -> float | None:
    """Timeline second at which source second `t_src` plays (None when the edit cut it out)."""
    for clip in edl.clips:
        if clip.source_in - 1e-6 <= t_src <= clip.source_out + 1e-6:
            speed = clip.speed if clip.speed and clip.speed > 0 else 1.0
            return clip.timeline_in + (t_src - clip.source_in) / speed
    return None


def _to_timeline(edl: EDL, cand: eligibility.Candidate) -> eligibility.Candidate | None:
    """The candidate re-timed to the edit timeline; None when any of its words was cut (the shot would desync)."""
    import copy

    out = copy.deepcopy(cand)
    for w in [*out.headline_words, *[w for p in out.points for w in p.words]]:
        a, b = source_to_timeline(edl, w.start), source_to_timeline(edl, w.end)
        if a is None or b is None:
            return None
        w.start, w.end = a, b
    out.start = out.headline_words[0].start if out.headline_words else out.points[0].start
    out.end = out.points[-1].end
    # a cut inside the span would make the beats drift away from the speech
    if out.end - out.start > (cand.end - cand.start) * 1.15 + 0.5:
        return None
    return out


# ---- rendering ------------------------------------------------------------------------------------------------


def recipe_hash(spec: AdvancedShotSpec) -> str:
    dump = spec.model_dump(mode="json")
    if not spec.states:
        dump.pop("states", None)  # a Phase A recipe hashes exactly as it did before `states` existed
    return hashlib.sha256(json.dumps(dump, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def render_base_clip(edl: EDL, window: tuple[float, float], out: Path, *, crf: int = 20) -> Path:
    """The normal (v0.2.3-style) picture + audio for the timeline `window`, with no captions or graphics on top."""
    try:
        sub = slice_edl(edl, *timeline_to_source_window(edl, *window), zoom=None)
        render(RenderPlan(edl=sub), out, resolve_preset("reel"), crf=crf)
    except (RenderError, MicroPreviewError) as exc:
        raise MicroPreviewError(str(exc)) from exc
    return out


def render_shot_clip(spec: AdvancedShotSpec, edl: EDL, out: Path, workdir: Path, *, strict_renderer: bool = False) -> Path:
    """The shot clip for `spec.window` (canvas size, with audio). Used for the preview AND the final render."""
    workdir.mkdir(parents=True, exist_ok=True)
    base = render_base_clip(edl, spec.window, workdir / "base.mp4")
    # a multi-state shot only exists in the strict HyperFrames backend: never a silent fallback
    renderer = registry.select(spec.renderer, strict=strict_renderer or bool(spec.states))
    return compose_shot(spec, base, out, renderer, workdir / renderer.name)


def preview_path(review_dir: Path, treatment_id: str, spec: AdvancedShotSpec | None = None) -> Path:
    """Where a preview lives. With a `spec` the path is recipe-aware (`advanced_<id>_<hash>.mp4`), so every rendered
    revision keeps its own review artifact; without one it is the legacy `advanced_<id>.mp4` that earlier previews
    (and the locks that point at them) use -- those are never renamed or invalidated."""
    base = Path(review_dir) / "micro_previews"
    if spec is None:
        return base / f"advanced_{treatment_id}.mp4"
    return base / f"advanced_{treatment_id}_{recipe_hash(spec)[:12]}.mp4"


def _bound_to(path: Path, spec: AdvancedShotSpec) -> bool:
    side = path.with_suffix(".recipe")
    return path.exists() and side.exists() and side.read_text(encoding="utf-8") == recipe_hash(spec)


def current_preview(review_dir: Path, lock: locks.LockedTreatment) -> Path | None:
    """The preview file bound to exactly this lock's current recipe (recipe-aware path first, then the legacy path),
    or None when there is none (never rendered, or stale after a revision)."""
    if lock.advanced is None:
        return None
    for cand in (preview_path(review_dir, lock.treatment_id, lock.advanced), preview_path(review_dir, lock.treatment_id)):
        if _bound_to(cand, lock.advanced):
            return cand
    return None


def render_preview(review_dir: Path, lock: locks.LockedTreatment, edl: EDL) -> Path:
    """Micro-preview of the shot (only its own window). Binds the file to the recipe it shows; earlier revisions'
    previews are left untouched."""
    assert lock.advanced is not None
    out = preview_path(review_dir, lock.treatment_id, lock.advanced)
    out.parent.mkdir(parents=True, exist_ok=True)
    sidecar = out.with_suffix(".recipe")
    if sidecar.exists():
        sidecar.unlink()
    render_shot_clip(lock.advanced, edl, out, out.parent / f"_work_{lock.treatment_id}")
    sidecar.write_text(recipe_hash(lock.advanced), encoding="utf-8")
    return out


def preview_is_current(review_dir: Path, lock: locks.LockedTreatment) -> bool:
    return current_preview(review_dir, lock) is not None


# ---- proposal -------------------------------------------------------------------------------------------------


def reasons_text(spec: AdvancedShotSpec, lang: str = "ar") -> list[str]:
    p = spec.provenance
    kind = t(f"adv_kind_{p.trigger_kind}", lang) if p.trigger_kind else ""
    if spec.states:
        return [
            t("adv_why_moment_states", lang, kind=kind, n=len(spec.states)),
            t("adv_why_treatment", lang, side=t(f"adv_val_{spec.layout.side}", lang)),
        ]
    return [
        t("adv_why_moment", lang, kind=kind, n=len(spec.beats), headline=spec.headline),
        t("adv_why_treatment", lang, side=t(f"adv_val_{spec.layout.side}", lang)),
    ]


def propose(
    project_root: Path, review_dir: Path, edl: EDL, transcript: Transcript, *, brand_name: str | None = None,
    renderer: str = "hyperframes", pick: int = 0, max_points: int = 3, probe_dir: Path | None = None,
    include_multi_state: bool = False,
) -> Proposal:
    """Finds the best eligible moment and drafts a PENDING advanced shot for it (nothing is rendered or locked)."""
    from video_edit_agent.subject.framing import analyze_clip

    dna = sdna.resolve_style(project_root, review_dir)
    if sdna.needs_approval(dna):
        sdna.save_style(review_dir, dna)
        raise StyleApprovalRequired(dna)
    store = locks.load_locks(review_dir)
    res = eligibility.find_candidates(transcript, max_candidates=max(pick + 3, 3), include_multi_state=include_multi_state)
    usable: list[eligibility.Candidate] = []
    for c in res.candidates:
        mapped = _to_timeline(edl, c)
        if mapped is None:
            continue
        if len(mapped.points) > max_points and mapped.kind != eligibility.KIND_MULTI_STATE:
            mapped.points = mapped.points[:max_points]
            mapped.end = mapped.points[-1].end
        if store.owns(mapped.start - 1.0, mapped.end + 1.5):
            continue  # an approved treatment owns this stretch: never overridden
        usable.append(mapped)
    if len(usable) <= pick:
        raise NoEligibleMoment(res.rejections)
    cand = usable[pick]
    brand = brand_input.resolve_brand(project_root, brand_name)
    frame = (edl.width, edl.height)
    probe_dir = probe_dir or Path(review_dir) / "micro_previews" / "_probe"
    probe_dir.mkdir(parents=True, exist_ok=True)
    face = None
    try:
        probe = render_base_clip(edl, (cand.start, min(cand.start + 3.0, edl.total_duration)), probe_dir / "face_probe.mp4", crf=28)
        fa = analyze_clip(probe, 0.0, 2.5)
        face = tuple(fa.face) if fa is not None and fa.face is not None else None
    except (MicroPreviewError, OSError):
        face = None
    spec = planner.plan_shot(
        cand, dna=dna, brand=brand, face=face, src_size=frame, frame=frame, fps=round(edl.fps) or 30,
        # the backend actually used is what gets locked; a multi-state shot demands HyperFrames (no fallback)
        renderer=registry.select(renderer, strict=cand.kind == eligibility.KIND_MULTI_STATE).name,
        window_limit=(0.0, edl.total_duration),
    )
    spec.provenance.reasons = reasons_text(spec)
    font = resolve_font(spec.typography.font_family, brand.fonts_dir, bold=True)
    if font is not None:
        spec.typography.font_file = str(font)
    if brand.fonts_dir is not None:
        spec.extra["fonts_dir"] = str(brand.fonts_dir)
    tid = f"adv_{round(spec.window[0] * 1000):07d}"
    lock = locks.LockedTreatment(
        treatment_id=tid, treatment_type=TREATMENT_TYPE, approval_status=locks.PENDING,
        text=spec.headline or " / ".join(s.label for s in spec.states),
        start=spec.window[0], end=spec.window[1], advanced=spec, locked_from_preview=False,
        notes=[f"trigger:{cand.kind}"],
    )
    store.locks = [lk for lk in store.locks if lk.treatment_id != tid] + [lock]
    locks.save_locks(review_dir, store)
    return Proposal(lock=lock, candidate=cand, reasons=spec.provenance.reasons, rejections=res.rejections)


# ---- revision / approval --------------------------------------------------------------------------------------


def revise(review_dir: Path, treatment_id: str, request: str) -> locks.LockedTreatment:
    """Natural-language revision. The old approval stops counting; a new preview and a new OK are needed."""
    from video_edit_agent.advanced.revision import apply_advanced_revision

    store = locks.load_locks(review_dir)
    draft = apply_advanced_revision(store, treatment_id, request)
    locks.save_locks(review_dir, store)
    return draft


def approve(review_dir: Path, treatment_id: str) -> locks.LockedTreatment:
    """Locks the recipe the current preview shows. Refuses a missing or stale preview."""
    store = locks.load_locks(review_dir)
    lk = store.get(treatment_id)
    if lk is None or lk.advanced is None:
        raise KeyError(treatment_id)
    prev = current_preview(review_dir, lk)
    if prev is None:
        raise ValueError(t("adv_err_preview_stale", "ar"))
    out = locks.approve_from_preview(store, lk, prev)
    out.preview_timeline_start = lk.advanced.window[0]
    locks.save_locks(review_dir, store)
    return out


def approve_style(project_root: Path, review_dir: Path) -> sdna.StyleDNA:
    dna = sdna.resolve_style(project_root, review_dir)
    return sdna.approve(review_dir, dna)


# ---- final render: replay + fidelity --------------------------------------------------------------------------


def verify_lock_replay(lock: locks.LockedTreatment, *, final: Path | None, final_offset: float = 0.0) -> dict:
    """The final render must reproduce the approved preview: same recipe hash, same backend, and (when both files
    exist) the same pictures at representative frames. Raises LockedTreatmentFidelityError otherwise."""
    from video_edit_agent.qa import locked_fidelity as fid

    rep = fid.FidelityReport(lock.treatment_id)
    spec = lock.advanced
    prev = Path(lock.locked_preview_path)
    side = prev.with_suffix(".recipe")
    rep.record("recipe_hash", spec is not None and side.exists() and side.read_text(encoding="utf-8") == recipe_hash(spec))
    rep.record("preview_file", prev.exists(), path=str(prev))
    if spec is not None and prev.exists() and final is not None:
        import tempfile

        a0, b0 = spec.window
        with tempfile.TemporaryDirectory() as tmp:
            for i, frac in enumerate((0.15, 0.5, 0.85)):
                tt = (b0 - a0) * frac
                a = fid.extract_frame(prev, tt, Path(tmp) / f"p{i}.png")
                b = fid.extract_frame(final, a0 + tt + final_offset, Path(tmp) / f"f{i}.png")
                mad = fid.region_mad(a, b, (0.0, 0.0, 1.0, 0.65))  # captions below are not part of the preview
                rep.record(f"frame_{frac}", mad <= fid.FRAME_MAD_TOL, mad=round(mad, 2))
    rep.assert_ok()
    return {"ok": rep.ok, "checks": rep.checks}


__all__ = [
    "NoEligibleMoment", "Proposal", "StyleApprovalRequired", "approve", "approve_style", "current_preview", "preview_is_current",
    "preview_path", "propose", "reasons_text", "recipe_hash", "render_base_clip", "render_preview", "render_shot_clip",
    "revise", "source_to_timeline", "verify_lock_replay",
]
