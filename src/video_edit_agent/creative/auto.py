"""The automatic Creative Director pass of a normal edit.

Runs without the user asking for anything "advanced" whenever a generator is available, and never makes the edit
depend on it: with no generator, no proposals, or nothing that earns a scene, the result is `no_advanced_scene` and the
stable edit proceeds untouched. The pass is asynchronous because the generator is an external agent: it submits a
request, and a later run ingests the submission. Re-running is idempotent.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from video_edit_agent.advanced.renderers.base import RendererUnavailable
from video_edit_agent.core.schemas import EDL, Transcript
from video_edit_agent.creative import builder, director, history
from video_edit_agent.creative import workflow as dyn
from video_edit_agent.creative.generation import (
    CreativeGenerator,
    GenerationRequest,
    ProposalSubmission,
    SceneSubmission,
    resolve_generator,
)
from video_edit_agent.creative.inspiration import InspirationLibrary, load_library
from video_edit_agent.creative.models import AssetRef, DirectorDecision, SafeZones
from video_edit_agent.creative.renderer import DynamicSceneRenderer
from video_edit_agent.render.micro_preview import MicroPreviewError, timeline_to_source_window
from video_edit_agent.review import locked_treatments as locks

NO_GENERATOR = "no_generator"
AWAITING_PROPOSALS = "awaiting_proposals"
NO_ADVANCED_SCENE = "no_advanced_scene"
AWAITING_SCENES = "awaiting_scenes"
SCENES_READY = "scenes_ready"


@dataclass
class CreativePassResult:
    status: str
    decision: DirectorDecision | None = None
    scene_ids: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def stable_edit_only(self) -> bool:
        return self.status in (NO_GENERATOR, NO_ADVANCED_SCENE)


def _digest(transcript: Transcript, edl: EDL, review_dir: Path) -> dict:
    return {
        "timeline_duration": round(edl.total_duration, 3),
        "canvas": {"width": edl.width, "height": edl.height, "fps": edl.fps},
        "words": [
            {"i": i, "word": w.word, "start": round(w.start, 3), "end": round(w.end, 3), "confidence": round(w.confidence, 3)}
            for i, w in enumerate(transcript.words)
        ],
        "clips": [
            {"timeline_in": c.timeline_in, "timeline_out": c.timeline_out, "source_in": c.source_in, "source_out": c.source_out,
             **({"pause_after_s": c.pause_after_s, "pause_kind": c.pause_kind} if c.pause_kind else {})}
            for c in edl.clips
        ],
        "locked_windows": [list(w) for w in locks.load_locks(review_dir).owned_windows()],
        "inspiration": "creative/inspiration_library (guidance, not templates)",
    }


def _id_for(prefix: str, payload: object) -> str:
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(blob).hexdigest()[:12]}"


def _save_decision(review_dir: Path, decision: DirectorDecision) -> None:
    path = Path(review_dir) / "creative" / "decision.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(decision.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def run_creative_pass(
    review_dir: Path,
    project_dir: Path,
    edl: EDL,
    transcript: Transcript,
    *,
    generator: CreativeGenerator | None = None,
    library: InspirationLibrary | None = None,
    brand: dict | None = None,
    assets: Sequence[AssetRef] = (),
    style_references: Sequence[str] = (),
    stable_load: Callable[[float, float], float] | None = None,
    renderer: DynamicSceneRenderer | None = None,
    render_previews: bool = True,
    style_dna: dict | None = None,
    project_context: dict | None = None,
) -> CreativePassResult:
    review_dir, project_dir = Path(review_dir), Path(project_dir)
    gen = generator or resolve_generator(review_dir)
    if gen is None or not gen.is_available():
        return CreativePassResult(NO_GENERATOR, DirectorDecision(no_advanced_scene=True, no_scene_reason="no creative generator available"))

    lib = library or load_library()
    ctx = _digest(transcript, edl, review_dir)
    ctx["history"] = [d.model_dump(mode="json") for d in history.visual_history(review_dir)]
    if project_context:
        ctx["project_context"] = {**project_context, "brand": brand or {}, "style_dna": style_dna or {}}
    rid = _id_for("propose", ctx)
    sub = gen.collect(rid)
    if sub is None:
        gen.submit(GenerationRequest(request_id=rid, kind="propose", context=ctx))
        return CreativePassResult(AWAITING_PROPOSALS, notes=[f"proposal request {rid} submitted"])
    if not isinstance(sub, ProposalSubmission):
        return CreativePassResult(NO_ADVANCED_SCENE, notes=["unexpected submission type for a proposal request"])

    decision = director.review(
        sub.proposals,
        words=transcript.words,
        edl=edl,
        locked_windows=locks.load_locks(review_dir).owned_windows(),
        placed=history.placed_scenes(review_dir),
        history=history.visual_history(review_dir),
        stable_load=stable_load,
    )
    _save_decision(review_dir, decision)
    if decision.no_advanced_scene:
        return CreativePassResult(NO_ADVANCED_SCENE, decision, notes=list(decision.notes))

    result = CreativePassResult(SCENES_READY, decision, notes=list(decision.notes))
    store = dyn.SceneStore(review_dir)
    runtime: dict[str, str] = {}
    try:
        from video_edit_agent.creative.renderer import HyperFramesSceneRenderer

        r_info = renderer or HyperFramesSceneRenderer()
        runtime = r_info.runtime_info() if r_info.is_available() else {}
    except Exception:  # noqa: BLE001
        runtime = {}

    for p in decision.accepted:
        brief = builder.build_brief(
            p, canvas=ctx["canvas"], safe_zones=SafeZones(), brand=brand, style_references=style_references,
            assets=assets, library=lib, style_dna=style_dna,
            nearby_scenes=[{"start": q.start, "end": q.end} for q in history.placed_scenes(review_dir)],
        )
        bid = _id_for(f"build_{p.proposal_id}", brief.model_dump(mode="json"))
        scene_sub = gen.collect(bid)
        if scene_sub is None:
            gen.submit(GenerationRequest(request_id=bid, kind="build", brief=brief))
            result.status = AWAITING_SCENES
            result.notes.append(f"scene request {bid} submitted for {p.proposal_id}")
            continue
        if not isinstance(scene_sub, SceneSubmission):
            result.notes.append(f"{p.proposal_id}: unexpected submission type")
            continue
        problems = builder.lint_submission(scene_sub, brief)
        if problems:
            result.notes.append(f"{p.proposal_id}: scene rejected ({'; '.join(problems)})")
            continue
        try:
            window = timeline_to_source_window(edl, p.window_start, p.window_end)
        except MicroPreviewError as exc:
            result.notes.append(f"{p.proposal_id}: {exc}")
            continue
        scene = builder.scene_from_submission(
            scene_sub, brief, store, project_dir, scene_id=f"dyn_{round(p.window_start * 1000):07d}",
            timeline_window=(p.window_start, p.window_end), source_window=window, runtime=runtime,
        )
        existing = locks.load_locks(review_dir).get(dyn.treatment_id_for(scene))
        if existing is not None and existing.dynamic is not None and existing.dynamic.recipe_hash == scene.recipe_hash:
            lock = existing
        else:
            lock = dyn.register_scene(review_dir, scene)
        result.scene_ids.append(lock.treatment_id)
        if render_previews and dyn.current_preview(review_dir, lock) is None:  # resume: never re-render a current preview
            try:
                dyn.render_preview(review_dir, lock, edl, renderer=renderer)
            except (RendererUnavailable, MicroPreviewError) as exc:
                result.notes.append(f"{lock.treatment_id}: preview not rendered ({exc})")
    return result


# ---- orchestration: advance the state machine as far as the hand-off contract permits ---------------------------

STATUS_FILE = "status.json"
_WAITING = (AWAITING_PROPOSALS, AWAITING_SCENES)
DEFAULT_MAX_ROUNDS = 4


def status_path(review_dir: Path) -> Path:
    return Path(review_dir) / "creative" / STATUS_FILE


def load_status(review_dir: Path) -> dict | None:
    """What the last orchestrated pass ended on (None: the Director has not run for this project)."""
    path = status_path(review_dir)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None


def _save_status(review_dir: Path, result: CreativePassResult) -> None:
    if not isinstance(result, CreativePassResult):
        return
    path = status_path(review_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"status": result.status, "scene_ids": result.scene_ids, "notes": result.notes}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def run_creative_rounds(*args, max_rounds: int = DEFAULT_MAX_ROUNDS, **kwargs) -> CreativePassResult:
    """Runs the Director pass repeatedly while it makes progress.

    A generator that answers synchronously advances propose -> build -> preview inside one call; a file hand-off
    generator stops after the first round (the repeated pass changes nothing) and the next normal run resumes from
    the persisted requests. Scenes are only ever registered as PENDING: nothing is approved here."""
    review_dir = Path(args[0] if args else kwargs["review_dir"])
    last: tuple | None = None
    result = CreativePassResult(NO_GENERATOR)
    for _ in range(max(1, max_rounds)):
        result = run_creative_pass(*args, **kwargs)
        if not isinstance(result, CreativePassResult):
            return result
        signature = (result.status, tuple(result.notes), tuple(result.scene_ids))
        if result.status not in _WAITING or signature == last:
            break
        last = signature
    _save_status(review_dir, result)
    return result


def apply_revision_submissions(
    review_dir: Path, project_dir: Path, edl: EDL, *, generator: CreativeGenerator | None = None,
    renderer: DynamicSceneRenderer | None = None, render_previews: bool = True,
) -> list[str]:
    """Ingest generator answers to revision requests (`revise_*`). Idempotent: an answer is applied once, to the
    scene revision it was asked about; the revised scene is PENDING again and gets a new preview."""
    review_dir, project_dir = Path(review_dir), Path(project_dir)
    gen = generator or resolve_generator(review_dir)
    req_dir = review_dir / "creative" / "requests"
    if gen is None or not req_dir.is_dir():
        return []
    applied: list[str] = []
    for f in sorted(req_dir.glob("revise_*.json")):
        try:
            req = GenerationRequest.model_validate_json(f.read_text(encoding="utf-8"))
            sub = gen.collect(req.request_id)
        except ValueError:
            continue
        if req.brief is None or not isinstance(sub, SceneSubmission):
            continue
        lock = next(
            (lk for lk in history.dynamic_locks(review_dir)
             if lk.dynamic is not None and lk.dynamic.provenance.brief_id == req.brief.brief_id
             and lk.dynamic.source_sha256 == req.previous_source_sha256),
            None,
        )
        if lock is None or lock.approval_status == locks.REJECTED or builder.lint_submission(sub, req.brief):
            continue
        try:
            r_info = renderer
            if r_info is None:
                from video_edit_agent.creative.renderer import HyperFramesSceneRenderer

                r_info = HyperFramesSceneRenderer()
            runtime = r_info.runtime_info() if r_info.is_available() else {}
        except Exception:  # noqa: BLE001
            runtime = {}
        draft = dyn.revise(review_dir, lock.treatment_id, sub, req.brief, project_dir, runtime=runtime, change_note=req.instructions)
        applied.append(draft.treatment_id)
        if render_previews:
            try:
                dyn.render_preview(review_dir, draft, edl, renderer=renderer)
            except (RendererUnavailable, MicroPreviewError):
                pass
    return applied
