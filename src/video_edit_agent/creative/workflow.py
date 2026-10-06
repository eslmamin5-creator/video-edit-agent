"""Dynamic scene lifecycle (pre-approval design -> preview -> revise -> approve/lock).

Generation happens only here and only BEFORE approval. A preview is bound to the scene's full recipe hash through a
`.recipe` sidecar; a revision changes the hash, so its preview lands on a new path (older previews stay untouched) and
an earlier preview can never be approved for a changed scene.
"""
from __future__ import annotations

from pathlib import Path

from video_edit_agent.advanced.workflow import render_base_clip
from video_edit_agent.core.schemas import EDL
from video_edit_agent.creative.builder import scene_from_submission
from video_edit_agent.creative.generation import SceneSubmission
from video_edit_agent.creative.models import CreativeSceneBrief, DynamicCreativeScene
from video_edit_agent.creative.renderer import DynamicSceneRenderer, render_scene_clip
from video_edit_agent.creative.scene_store import SceneStore
from video_edit_agent.review import locked_treatments as locks


class PreviewStale(ValueError):
    """The preview on disk does not show the scene's current recipe; render a new one before approving."""


def treatment_id_for(scene: DynamicCreativeScene) -> str:
    return f"dyn_{round(scene.timeline_start * 1000):07d}"


def _lock_text(scene: DynamicCreativeScene) -> str:
    return " / ".join(a.text for a in scene.allowed_text) or scene.description[:80] or scene.scene_id


def preview_path(review_dir: Path, scene: DynamicCreativeScene) -> Path:
    return Path(review_dir) / "micro_previews" / f"dynamic_{scene.scene_id}_{scene.recipe_hash[:12]}.mp4"


def current_preview(review_dir: Path, lock: locks.LockedTreatment) -> Path | None:
    scene = lock.dynamic
    if scene is None:
        return None
    path = preview_path(review_dir, scene)
    side = path.with_suffix(".recipe")
    if path.exists() and side.exists() and side.read_text(encoding="utf-8") == scene.compute_recipe_hash() == scene.recipe_hash:
        return path
    return None


def register_scene(review_dir: Path, scene: DynamicCreativeScene) -> locks.LockedTreatment:
    """A PENDING lock for a freshly generated scene (nothing is rendered or approved)."""
    store = locks.load_locks(review_dir)
    tid = treatment_id_for(scene)
    lock = locks.LockedTreatment(
        treatment_id=tid, treatment_type=locks.TREATMENT_DYNAMIC, approval_status=locks.PENDING, text=_lock_text(scene),
        start=scene.timeline_start, end=scene.timeline_end, dynamic=scene, locked_from_preview=False,
        notes=[f"generator:{scene.provenance.generator}"] if scene.provenance.generator else [],
    )
    store.locks = [lk for lk in store.locks if lk.treatment_id != tid] + [lock]
    locks.save_locks(review_dir, store)
    return lock


def render_preview(
    review_dir: Path, lock: locks.LockedTreatment, edl: EDL, *, renderer: DynamicSceneRenderer | None = None,
) -> Path:
    """Micro-preview of the scene window from the PERSISTED source (never regenerated)."""
    scene = lock.dynamic
    if scene is None:
        raise KeyError(lock.treatment_id)
    out = preview_path(review_dir, scene)
    out.parent.mkdir(parents=True, exist_ok=True)
    side = out.with_suffix(".recipe")
    if side.exists():
        side.unlink()
    work = out.parent / f"_work_{lock.treatment_id}"
    base = render_base_clip(edl, (scene.timeline_start, scene.timeline_end), work / "base.mp4")
    render_scene_clip(scene, SceneStore(review_dir), base, out, work, renderer=renderer, treatment_id=lock.treatment_id)
    side.write_text(scene.compute_recipe_hash(), encoding="utf-8")
    return out


def revise(
    review_dir: Path, treatment_id: str, submission: SceneSubmission, brief: CreativeSceneBrief, project_dir: Path,
    *, runtime: dict[str, str], change_note: str = "",
) -> locks.LockedTreatment:
    """Apply a freshly generated revision (pre-approval only). The approval stops counting; a new preview and a new OK
    are required. The previous source stays in the store and the previous preview stays on disk."""
    store = locks.load_locks(review_dir)
    current = store.get(treatment_id)
    if current is None or current.dynamic is None:
        raise KeyError(treatment_id)
    old = current.dynamic
    new = scene_from_submission(
        submission, brief, SceneStore(review_dir), project_dir, scene_id=old.scene_id,
        timeline_window=(old.timeline_start, old.timeline_end), source_window=(old.source_start, old.source_end),
        runtime=runtime, revision=old.revision + 1, parent_recipe_hash=old.recipe_hash, change_note=change_note,
    )

    def mutate(lk: locks.LockedTreatment) -> None:
        lk.dynamic, lk.text = new, _lock_text(new)

    draft = locks.edit_lock(store, treatment_id, mutate)
    locks.save_locks(review_dir, store)
    return draft


def approve(review_dir: Path, treatment_id: str) -> locks.LockedTreatment:
    """Locks exactly the recipe the current preview shows. Refuses a missing or stale preview and a damaged store."""
    store = locks.load_locks(review_dir)
    lk = store.get(treatment_id)
    if lk is None or lk.dynamic is None:
        raise KeyError(treatment_id)
    prev = current_preview(review_dir, lk)
    if prev is None:
        raise PreviewStale(f"{treatment_id}: no preview of the current recipe; render a new preview first")
    SceneStore(review_dir).verify(lk.dynamic, treatment_id)
    out = locks.approve_from_preview(store, lk, prev)
    out.preview_timeline_start = lk.dynamic.timeline_start
    locks.save_locks(review_dir, store)
    return out


def reject(review_dir: Path, treatment_id: str) -> locks.LockedTreatment:
    store = locks.load_locks(review_dir)
    out = locks.reject(store, treatment_id)
    locks.save_locks(review_dir, store)
    return out
