"""Review-first orchestration: a normal edit advances as far as it can, stops at ONE coherent review state, and the
final render stays blocked until every proposed creative scene has an explicit decision. Synthetic data only."""
# ruff: noqa: F811
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from tests.test_pipeline_review_mode import (  # noqa: F401
    pipeline_env,
    planned_specs,
    three_clip_edl,
)
from tests.test_v024_generic_product_fixes import (  # noqa: F401
    _brand_dir,
    _the_lock,
    _touch,
    draft_env,
)
from tests.test_v024_phase_c_creative import (  # noqa: F401
    _EchoGenerator,
    _edl,
    _FakeRenderer,
    _proposal,
    _submission,
    _transcript,
    world,
)
from video_edit_agent.cli import main as cli
from video_edit_agent.core import pipeline as pipeline_mod
from video_edit_agent.core.project import ProjectPaths
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.creative import auto
from video_edit_agent.creative import workflow as dyn
from video_edit_agent.creative.generation import ProposalSubmission
from video_edit_agent.review import locked_treatments as lt
from video_edit_agent.review import overview
from video_edit_agent.review import state as review_state

runner = CliRunner()


def _pending_with_preview(world):
    scene = world["make"]()
    lock = dyn.register_scene(world["review"], scene)
    dyn.render_preview(world["review"], lock, _edl(), renderer=_FakeRenderer(scene.renderer_runtime))
    return scene, lock


def _entry(world, tid):
    (e,) = [s for s in overview.build(world["project"])["creative"]["scenes"] if s["id"] == tid]
    return e


# ---- the journey: review first, no full video before it -------------------------------------------------------


def test_fresh_normal_edit_is_review_first_and_renders_no_full_video(pipeline_env, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("no full video may be rendered before the review is approved")

    monkeypatch.setattr(pipeline_mod, "render_ffmpeg", boom)
    res = pipeline_mod.run_pipeline(pipeline_env, enable_broll=False, enable_motion=False)
    assert res.final_output is None and res.draft_output is None and not res.ready_for_final_render
    assert (ProjectPaths.for_source(pipeline_env).edit_dir / "review" / "timeline_review.json").exists()


def test_normal_edit_runs_the_director_and_stops_at_the_unified_review(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v")
    paths = ProjectPaths.for_source(video)
    review = paths.edit_dir / "review"
    review.mkdir(parents=True)
    seen: dict = {"director": 0, "pipeline": 0}

    def fake_pipeline(*a, **kw):
        seen["pipeline"] += 1
        assert not kw.get("review_draft") and kw.get("review") is None  # no --yes, no --draft
        return SimpleNamespace(ready_for_final_render=False, review_dir=review, warnings=[], final_output=None, draft_output=None)

    def fake_creative(v, **kw):
        seen["director"] += 1
        return SimpleNamespace(stable_edit_only=True, status=auto.NO_ADVANCED_SCENE)

    monkeypatch.setattr(cli, "run_pipeline", fake_pipeline)
    monkeypatch.setattr(cli, "run_creative_for", fake_creative)
    out = runner.invoke(cli.app, ["edit", str(video), "--scope", "legacy"])
    assert out.exit_code == 0, out.output
    assert seen == {"director": 1, "pipeline": 1}
    assert "Ready for your review" in out.output and "Nothing has been rendered yet" in out.output
    assert (review / overview.OVERVIEW_MD).exists() and (review / overview.OVERVIEW_JSON).exists()


def test_reference_context_reaches_the_director_through_the_orchestrated_pass(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v")
    _touch(tmp_path / "references" / "look.png", b"\x89PNG-ref")
    _brand_dir(tmp_path / "brand", "local-brand")
    paths = ProjectPaths.for_source(video)
    (paths.edit_dir / "review").mkdir(parents=True)
    captured: dict = {}
    monkeypatch.setattr(cli, "_advanced_context_quiet", lambda v: (paths, paths.edit_dir / "review", _edl(), _transcript()))

    def fake_pass(review_dir, project_dir, edl, transcript, **kw):
        captured.update(kw, transcript=transcript, edl=edl)
        return auto.CreativePassResult(auto.NO_ADVANCED_SCENE)

    monkeypatch.setattr(auto, "run_creative_pass", fake_pass)
    res = cli.run_creative_for(video, render_previews=False)
    assert res.status == auto.NO_ADVANCED_SCENE
    assert captured["brand"] and any("look.png" in s for s in captured["style_references"]) and captured["style_dna"]
    assert captured["transcript"] is not None and captured["edl"] is not None  # clean transcript + clean timeline
    assert auto.load_status(paths.edit_dir / "review")["status"] == auto.NO_ADVANCED_SCENE


# ---- Director orchestration: advance without repeated commands, resume idempotently ---------------------------


def test_one_run_advances_through_every_round_the_provider_allows(tmp_path):
    review = tmp_path / "review"
    review.mkdir()
    gen = _EchoGenerator()

    class _Sync(_EchoGenerator):
        def submit(self, request):  # answers the proposal request immediately (a synchronous provider)
            if request.kind == "propose":
                self.ready[request.request_id] = ProposalSubmission(request_id=request.request_id, generator="echo", proposals=[_proposal()])
            return super().submit(request)

    gen = _Sync()
    res = auto.run_creative_rounds(review, tmp_path, _edl(), _transcript(), generator=gen, render_previews=False)
    assert [r.kind for r in gen.requests][:2] == ["propose", "build"]  # propose -> decide -> build in ONE call
    assert res.status == auto.AWAITING_SCENES  # the builder has not answered: persisted, reported, not auto-approved
    assert lt.load_locks(review).locks == []


def test_resume_after_a_provider_handoff_is_idempotent(tmp_path):
    review = tmp_path / "review"
    review.mkdir()
    gen = _EchoGenerator()
    first = auto.run_creative_rounds(review, tmp_path, _edl(), _transcript(), generator=gen, render_previews=False)
    assert first.status == auto.AWAITING_PROPOSALS
    saved = auto.load_status(review)
    assert saved["status"] == auto.AWAITING_PROPOSALS
    for _ in range(3):  # `edit` run again and again while the provider is silent
        again = auto.run_creative_rounds(review, tmp_path, _edl(), _transcript(), generator=gen, render_previews=False)
        assert again.status == auto.AWAITING_PROPOSALS
    assert len({r.request_id for r in gen.requests}) == 1  # one persisted request, never a duplicate
    assert auto.load_status(review) == saved


# ---- the unified review state ---------------------------------------------------------------------------------


def test_pending_scene_with_current_preview_is_reviewable(world):
    _, lock = _pending_with_preview(world)
    e = _entry(world, lock.treatment_id)
    assert e["status"] == overview.PENDING and e["preview"] and Path(e["preview"]).exists()
    assert overview.build(world["project"])["blocking"] == [lock.treatment_id]
    md = overview.render_markdown(overview.build(world["project"]))
    assert lock.treatment_id in md and "pending" in md and "Removed from the raw footage" in md


def test_a_missing_preview_is_needs_revision_and_never_an_approval(world):
    scene = world["make"]()
    lock = dyn.register_scene(world["review"], scene)
    assert _entry(world, lock.treatment_id)["status"] == overview.NEEDS_REVISION
    with pytest.raises(dyn.PreviewStale):
        dyn.approve(world["review"], lock.treatment_id)
    with pytest.raises(review_state.UnresolvedReviewItems):
        review_state.approve(world["review"])


def test_a_stale_preview_cannot_approve_and_shows_as_needs_revision(world):
    scene, lock = _pending_with_preview(world)
    changed = dyn.revise(world["review"], lock.treatment_id, _submission(_changed_html()), world["brief"],
                         world["project"], runtime=scene.renderer_runtime, change_note="again")
    assert dyn.current_preview(world["review"], changed) is None
    assert _entry(world, lock.treatment_id)["status"] == overview.NEEDS_REVISION
    with pytest.raises(dyn.PreviewStale):
        dyn.approve(world["review"], lock.treatment_id)


def _changed_html() -> str:
    from tests.test_v024_phase_c_creative import _html

    return _html(' style="opacity:1"')


# ---- approval safety --------------------------------------------------------------------------------------------


def test_unresolved_pending_scenes_block_final_readiness(world):
    _, lock = _pending_with_preview(world)
    with pytest.raises(review_state.UnresolvedCreativeScenes) as exc:
        review_state.approve(world["review"])
    assert lock.treatment_id in str(exc.value)
    assert not review_state.load_review_state(world["review"]).ready_for_final_render


def test_rejected_scene_no_longer_blocks(world):
    _, lock = _pending_with_preview(world)
    dyn.reject(world["review"], lock.treatment_id)
    assert _entry(world, lock.treatment_id)["status"] == overview.REJECTED  # still listed, never hidden
    assert overview.build(world["project"])["blocking"] == []
    assert review_state.approve(world["review"]).ready_for_final_render


def test_approved_current_preview_scene_can_lock(world):
    _, lock = _pending_with_preview(world)
    out = dyn.approve(world["review"], lock.treatment_id)
    assert out.approval_status == lt.APPROVED and lt.validate_lock(out) == []
    assert _entry(world, lock.treatment_id)["status"] == overview.APPROVED
    assert review_state.approve(world["review"]).ready_for_final_render


def test_final_render_still_needs_valid_approval_and_locks(draft_env, monkeypatch):
    for mod in (dyn,):
        monkeypatch.setattr(mod, "render_base_clip", lambda edl, window, out: _write(out, b"b"))
        monkeypatch.setattr(mod, "render_scene_clip", lambda scene, store, base, out, work, **kw: _write(out, b"c"))
    review = draft_env["review"]
    kw = {"enable_broll": False, "enable_motion": False, "scene_renderer": _FakeRenderer({"hyperframes_cli": "hyperframes@0.8.46"})}
    # an unresolved pending scene: a normal run stops for review and renders nothing
    res = pipeline_mod.run_pipeline(draft_env["video"], **kw)
    assert res.final_output is None and draft_env["rendered"].get("out") is None and not res.ready_for_final_render
    with pytest.raises(review_state.UnresolvedCreativeScenes):
        review_state.approve(review)
    # the lock's preview is made current, the user approves it: now (and only now) readiness can become true
    dyn.render_preview(review, _the_lock(draft_env), _edl(), renderer=_FakeRenderer(draft_env["scene"].renderer_runtime))
    dyn.approve(review, draft_env["lock"].treatment_id)
    # provenance broken (approved preview deleted) -> the lock no longer validates
    lock = _the_lock(draft_env)
    preview = Path(lock.locked_preview_path)
    assert lt.validate_lock(lock) == []
    preview.unlink()
    assert lt.validate_lock(lock)


def _write(out, data):
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(data)
    return Path(out)


# ---- --draft is a LATE review stage ---------------------------------------------------------------------------


def test_draft_before_creative_review_gives_a_clear_guard_message(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v")
    called = []
    monkeypatch.setattr(cli, "run_pipeline", lambda *a, **k: called.append(1))
    out = runner.invoke(cli.app, ["edit", str(video), "--draft", "--scope", "legacy"])
    assert out.exit_code == 1 and not called  # nothing rendered, no misleading stable-only draft
    assert "videoedit edit" in out.output and "not been prepared" in out.output

    review = ProjectPaths.for_source(video).edit_dir / "review"
    review.mkdir(parents=True, exist_ok=True)
    (review / "timeline_review.json").write_text("{}", encoding="utf-8")
    msg = overview.draft_readiness(review.parent)
    assert msg and "creative review has not run yet" in msg
    assert overview.draft_readiness(review.parent, creative_enabled=False) is None  # explicit --no-creative stable draft
    (review / "creative").mkdir()
    (review / "creative" / "status.json").write_text(json.dumps({"status": auto.AWAITING_PROPOSALS, "scene_ids": [], "notes": []}), encoding="utf-8")
    assert "still waiting" in overview.draft_readiness(review.parent)
    (review / "creative" / "status.json").write_text(json.dumps({"status": auto.NO_ADVANCED_SCENE, "scene_ids": [], "notes": []}), encoding="utf-8")
    assert overview.draft_readiness(review.parent) is None


def test_draft_after_treatment_preparation_renders_a_review_artifact(draft_env):
    kw = {"enable_broll": False, "enable_motion": False, "scene_renderer": _FakeRenderer({"hyperframes_cli": "hyperframes@0.8.46"})}
    first = pipeline_mod.run_pipeline(draft_env["video"], **kw)  # the normal first stop
    assert first.final_output is None and first.draft_output is None
    edit_dir = draft_env["review"].parent
    assert overview.draft_readiness(edit_dir) is None  # a proposed scene exists, so the draft is meaningful
    res = pipeline_mod.run_pipeline(draft_env["video"], review_draft=True, **kw)
    assert res.final_output is None and res.draft_output is not None and res.draft_output.name == "draft.mp4"
    assert not review_state.load_review_state(draft_env["review"]).ready_for_final_render  # a draft approves nothing
    assert _the_lock(draft_env).approval_status == lt.PENDING


# ---- cleanup summary and revision routing ---------------------------------------------------------------------


def test_overview_reports_what_was_removed_from_the_raw_footage():
    edl = EDL(width=1080, height=1920, clips=[
        EDLClip(source_file="a.mp4", source_in=1.0, source_out=5.0, timeline_in=0.0, timeline_out=4.0),
        EDLClip(source_file="a.mp4", source_in=7.0, source_out=10.0, timeline_in=4.0, timeline_out=7.0),
    ])
    removed = overview._removed(edl)
    assert removed["kept_seconds"] == 7.0 and removed["removed_seconds"] == 3.0
    assert [c["where"] for c in removed["cuts"]] == ["start", "between takes"]


def test_revision_request_is_routed_to_the_creative_scene_when_it_is_not_a_stable_treatment(tmp_path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"v")
    edit_dir = ProjectPaths.for_source(video).edit_dir
    (edit_dir / "review").mkdir(parents=True)
    from video_edit_agent.review import treatment_board as board

    monkeypatch.setattr(board, "revise", lambda *a, **k: (_ for _ in ()).throw(ValueError("not understood")))
    lock = SimpleNamespace(treatment_id="dyn_0000500", approval_status=lt.PENDING)
    monkeypatch.setattr(cli, "_dynamic_locks", lambda review_dir: [lock])
    routed = []
    monkeypatch.setattr(cli, "_revise_dynamic_scene", lambda v, request, tid: routed.append((request, tid)))
    monkeypatch.setattr(cli, "run_creative_for", lambda v, **k: None)
    monkeypatch.setattr(cli, "_show_review", lambda d: None)
    out = runner.invoke(cli.app, ["revise", str(video), "make the scene calmer"])
    assert out.exit_code == 0, out.output
    assert routed == [("make the scene calmer", "dyn_0000500")]
