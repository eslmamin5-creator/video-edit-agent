"""Locked replay of approved dynamic scenes: strictly NON-GENERATIVE.

This module must never import or call the Director or any generator. Everything it draws comes from the lock: the
persisted source and assets (hash-verified in the content store), persisted geometry and timing, and the recorded
renderer/runtime. If anything locked is missing or has changed it fails clearly with a
`LockedTreatmentFidelityError`; it never regenerates, substitutes or falls back.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from video_edit_agent.advanced.renderers.base import RendererUnavailable
from video_edit_agent.advanced.workflow import render_base_clip
from video_edit_agent.core.schemas import EDL
from video_edit_agent.creative.renderer import (
    DynamicSceneRenderer,
    render_scene_clip,
    select_scene_renderer,
)
from video_edit_agent.creative.scene_store import SceneStore
from video_edit_agent.render.composition import Overlay
from video_edit_agent.review import locked_treatments as locks


def _check_runtime(lk: locks.LockedTreatment, renderer: DynamicSceneRenderer) -> None:
    scene = lk.dynamic
    assert scene is not None
    now = renderer.runtime_info()
    changed = [f"{k}: locked {v[:16]!r}, now {now.get(k, '')[:16]!r}" for k, v in scene.renderer_runtime.items() if v and now.get(k, "") != v]
    if changed:
        raise locks.LockedTreatmentFidelityError(lk.treatment_id, ["renderer runtime differs from the approved one (" + "; ".join(changed) + ")"])


def dynamic_scene_overlays(
    shots: list[locks.LockedTreatment], edl: EDL, review_dir: Path, workdir: Path, *,
    renderer: DynamicSceneRenderer | None = None,
) -> list[Overlay]:
    """Full-frame overlays for approved dynamic scenes, replayed from their persisted source."""
    store = SceneStore(review_dir)
    out: list[Overlay] = []
    for lk in shots:
        scene = lk.dynamic
        if scene is None:
            raise locks.LockedTreatmentFidelityError(lk.treatment_id, ["locked dynamic scene is missing"])
        store.verify(scene, lk.treatment_id)  # LockedSceneMissing / LockedSceneMismatch: never regenerated
        try:
            r = renderer or select_scene_renderer(scene.backend, strict=True)
            _check_runtime(lk, r)
            work = Path(workdir) / lk.treatment_id
            base = render_base_clip(edl, (scene.timeline_start, scene.timeline_end), work / "base.mp4")
            clip = Path(workdir) / f"{lk.treatment_id}.mp4"
            render_scene_clip(scene, store, base, clip, work, renderer=r, treatment_id=lk.treatment_id)
        except RendererUnavailable as exc:
            raise locks.LockedTreatmentFidelityError(lk.treatment_id, [f"locked renderer unavailable: {exc}"]) from exc
        except locks.LockedTreatmentFidelityError:
            raise
        except Exception as exc:
            raise locks.LockedTreatmentFidelityError(lk.treatment_id, [f"dynamic scene replay failed: {exc}"]) from exc
        out.append(Overlay(path=clip, start=scene.timeline_start, end=scene.timeline_end, x="0", y="0"))
    return out


def verify_lock_replay(lock: locks.LockedTreatment, *, final: Path | None, final_offset: float = 0.0) -> dict:
    """The final render reproduces the approved preview: same recipe hash, intact preview, matching pictures."""
    from video_edit_agent.qa import locked_fidelity as fid

    rep = fid.FidelityReport(lock.treatment_id)
    scene = lock.dynamic
    prev = Path(lock.locked_preview_path)
    side = prev.with_suffix(".recipe")
    rep.record(
        "recipe_hash",
        scene is not None and side.exists() and side.read_text(encoding="utf-8") == scene.compute_recipe_hash() == scene.recipe_hash,
    )
    rep.record("preview_file", prev.exists(), path=str(prev))
    if scene is not None and prev.exists() and final is not None:
        a0, b0 = scene.timeline_start, scene.timeline_end
        with tempfile.TemporaryDirectory() as tmp:
            for i, frac in enumerate((0.15, 0.5, 0.85)):
                tt = (b0 - a0) * frac
                a = fid.extract_frame(prev, tt, Path(tmp) / f"p{i}.png")
                b = fid.extract_frame(final, a0 + tt + final_offset, Path(tmp) / f"f{i}.png")
                mad = fid.region_mad(a, b, (0.0, 0.0, 1.0, 0.65))
                rep.record(f"frame_{frac}", mad <= fid.FRAME_MAD_TOL, mad=round(mad, 2))
    rep.assert_ok()
    return {"ok": rep.ok, "checks": rep.checks}
