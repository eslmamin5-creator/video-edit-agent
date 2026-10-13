"""Pass 3: chat-first review state. Synthetic fixtures only."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import review as rv

SHA = "cleansha0001"


def _env(tmp_path: Path, n: int = 3, *, preview: bool = True):
    cdir = tmp_path / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "public" / "matte").mkdir(parents=True)
    (ws / "src" / "a.tsx").write_text("export const A = 1; // matte pic", encoding="utf-8")
    (ws / "public" / "matte" / "pic.webm").write_bytes(b"matte-v1")
    ms = []
    for i in range(n):
        ms.append({"id": f"m{i + 1}", "start": 10.0 * i, "end": 10.0 * i + 4, "concept": f"c{i + 1}", "why": f"w{i + 1}"})
    moments_mod.save(cdir, {"version": 1, "moments": ms})
    if preview:
        for m in ms:
            _preview(cdir, ws, m["id"])
    return cdir, ws


def _preview(cdir: Path, ws: Path, mid: str) -> None:
    h = rv.moment_hash(cdir, ws, SHA, moments_mod.find(moments_mod.load(cdir), mid))
    (cdir / "previews").mkdir(exist_ok=True)
    (cdir / "previews" / f"moment-{mid}.mp4").write_bytes(b"mp4")
    moments_mod.record_preview(cdir, mid, preview=f"previews/moment-{mid}.mp4", screenshots=[], current_hash=h)


def _status(cdir, ws, ref):
    return rv.resolve_moment(rv.sync(cdir, ws, SHA), ref)


# ---- moments -------------------------------------------------------------------------------------------------


def test_approve_reject_reopen_and_note(tmp_path):
    cdir, ws = _env(tmp_path)
    assert rv.moment_action(cdir, ws, SHA, "m1", "approve").status == rv.APPROVED
    assert rv.moment_action(cdir, ws, SHA, "m2", "reject").status == rv.REJECTED
    v = rv.moment_action(cdir, ws, SHA, "m3", "note", note="text too big")
    assert v.status == rv.NEEDS_REVISION and v.note == "text too big"
    assert rv.moment_action(cdir, ws, SHA, "m3", "reopen").status == rv.PENDING
    assert rv.moment_action(cdir, ws, SHA, "m3", "reopen").note == "text too big"  # reopen keeps the note
    kept = rv.moment_action(cdir, ws, SHA, "m1", "note", note="fine", keep_status=True)
    assert kept.status == rv.APPROVED


def test_lookup_by_id_ordinal_first_last_and_timestamp(tmp_path):
    cdir, ws = _env(tmp_path)
    views = rv.sync(cdir, ws, SHA)
    assert rv.resolve_moment(views, "m2").id == "m2"
    assert rv.resolve_moment(views, "1").id == "m1"
    assert rv.resolve_moment(views, "#3").id == "m3"
    assert rv.resolve_moment(views, "first").id == "m1" and rv.resolve_moment(views, "last").id == "m3"
    assert rv.resolve_moment(views, "00:11").id == "m2"
    assert rv.resolve_moment(views, "@21.5").id == "m3"
    assert rv.resolve_moment(views, "00:15").id == "m2"  # 1s after the end of m2: nearest
    with pytest.raises(rv.ReviewError):
        rv.resolve_moment(views, "00:58")
    with pytest.raises(rv.ReviewError):
        rv.resolve_moment(views, "9")


def test_ordinal_follows_time_order_not_file_order(tmp_path):
    cdir, ws = _env(tmp_path, preview=False)
    data = moments_mod.load(cdir)
    data["moments"].reverse()
    moments_mod.save(cdir, data)
    assert [v.id for v in rv.sync(cdir, ws, SHA)] == ["m1", "m2", "m3"]


def test_approval_needs_a_current_preview(tmp_path):
    cdir, ws = _env(tmp_path, preview=False)
    with pytest.raises(rv.ReviewError):
        rv.moment_action(cdir, ws, SHA, "m1", "approve")
    _preview(cdir, ws, "m1")
    (ws / "src" / "a.tsx").write_text("changed", encoding="utf-8")
    with pytest.raises(rv.ReviewError, match="stale"):
        rv.moment_action(cdir, ws, SHA, "m1", "approve")


def test_stale_tsx_clean_video_and_asset_changes_invalidate_approval(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.moment_action(cdir, ws, SHA, "m1", "approve")
    assert _status(cdir, ws, "m1").status == rv.APPROVED
    (ws / "public" / "matte" / "pic.webm").write_bytes(b"matte-v2")  # referenced asset changed
    v = _status(cdir, ws, "m1")
    assert v.status == rv.PENDING and "changed since approval" in v.invalidated
    # the preview was rendered with the old asset: it is stale until it is rendered again
    with pytest.raises(rv.ReviewError):
        rv.moment_action(cdir, ws, SHA, "m1", "approve")
    _preview(cdir, ws, "m1")
    rv.moment_action(cdir, ws, SHA, "m1", "approve")
    assert _status(cdir, ws, "m1").status == rv.APPROVED
    (ws / "src" / "a.tsx").write_text("edited", encoding="utf-8")
    v = _status(cdir, ws, "m1")
    assert v.status == rv.PENDING and v.stale
    v = rv.sync(cdir, ws, "another-clean-sha")[0]
    assert v.status == rv.PENDING


def test_unreferenced_asset_does_not_invalidate(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.moment_action(cdir, ws, SHA, "m1", "approve")
    (ws / "public" / "matte" / "other.webm").write_bytes(b"x")
    assert _status(cdir, ws, "m1").status == rv.APPROVED


def test_new_preview_increments_revision_and_needs_fresh_review(tmp_path):
    cdir, ws = _env(tmp_path)
    assert _status(cdir, ws, "m1").revision == 1
    rv.moment_action(cdir, ws, SHA, "m1", "note", note="make it calmer")
    (ws / "src" / "a.tsx").write_text("revised", encoding="utf-8")
    _preview(cdir, ws, "m1")  # the model re-rendered only this moment
    v = _status(cdir, ws, "m1")
    assert v.revision == 2 and v.status == rv.PENDING and v.note == "make it calmer"
    assert _status(cdir, ws, "m1").revision == 2  # idempotent


def test_remove_drops_registry_entry_and_records_it(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.moment_action(cdir, ws, SHA, "00:12", "remove")
    assert [m["id"] for m in moments_mod.load(cdir)["moments"]] == ["m1", "m3"]
    assert json.loads((cdir / rv.REVIEW_FILE).read_text(encoding="utf-8"))["removed"][0]["id"] == "m2"


def test_review_state_is_separate_from_the_moments_registry(tmp_path):
    cdir, ws = _env(tmp_path)
    before = (cdir / "moments.json").read_bytes()
    rv.moment_action(cdir, ws, SHA, "m1", "approve")
    assert (cdir / "moments.json").read_bytes() == before
    assert (cdir / rv.REVIEW_FILE).is_file()


# ---- representative frames -----------------------------------------------------------------------------------


def test_pick_times_start_peak_end_and_collapse_static():
    t = [float(i) for i in range(9)]
    flat = [[10] * 8 for _ in t]
    assert rv.pick_review_times(t, flat) == [0.0]
    sigs = [[0] * 8] * 4 + [[255] * 8] * 5  # a visible change midway
    got = rv.pick_review_times(t, sigs)
    assert got == [0.0, 4.0]  # the identical second half adds nothing
    ramp = [[i * 20] * 8 for i in range(9)]
    r = rv.pick_review_times(t, ramp)
    assert r[0] == 0.0 and r[-1] == 8.0 and len(r) >= 2


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_review_frames_extracts_cached_stills(tmp_path):
    cdir, ws = _env(tmp_path, n=1, preview=False)
    mp4 = cdir / "previews" / "moment-m1.mp4"
    mp4.parent.mkdir(parents=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x284:rate=10:duration=2",
         "-pix_fmt", "yuv420p", str(mp4)], check=True,
    )
    h = rv.moment_hash(cdir, ws, SHA, moments_mod.find(moments_mod.load(cdir), "m1"))
    moments_mod.record_preview(cdir, "m1", preview="previews/moment-m1.mp4", screenshots=[], current_hash=h)
    v = rv.sync(cdir, ws, SHA)[0]
    shots = rv.review_frames(cdir, v)
    assert 1 <= len(shots) <= 5 and all((cdir / s).is_file() for s in shots)
    mtimes = [(cdir / s).stat().st_mtime_ns for s in shots]
    assert rv.review_frames(cdir, v) == shots
    assert [(cdir / s).stat().st_mtime_ns for s in shots] == mtimes  # cached, not re-extracted


# ---- captions ------------------------------------------------------------------------------------------------


def _transcript(ws: Path) -> Path:
    p = ws / "public" / "transcript.json"
    p.write_text(json.dumps({"segments": [
        {"id": "s0", "start": 0.0, "end": 2.9, "text": "كلام واضح", "words": [
            {"word": "كلام", "confidence": 0.9}, {"word": "واضح", "confidence": 0.8}]},
        {"id": "s1", "start": 21.4, "end": 24.1, "text": "كلمة مشكوك", "words": [
            {"word": "كلمة", "confidence": 0.9}, {"word": "مشكوك", "confidence": 0.2}]},
        {"id": "s2", "start": 25.0, "end": 27.0, "text": "بدون ثقة"},
    ]}, ensure_ascii=False), encoding="utf-8")
    return p


def test_captions_not_active_means_nothing_is_invented(tmp_path):
    cdir, ws = _env(tmp_path)
    assert not rv.captions_active(cdir)
    assert rv.caption_views(cdir) == []
    with pytest.raises(rv.ReviewError):
        rv.caption_action(cdir, "1", "approve")
    assert rv.summary(cdir, ws, SHA).captions is None


def test_caption_override_never_touches_the_transcript_and_reset_restores(tmp_path):
    cdir, ws = _env(tmp_path)
    tp = _transcript(ws)
    before = tp.read_bytes()
    rv.build_caption_blocks(cdir, tp)
    blocks_before = (cdir / rv.CAPTION_BLOCKS_FILE).read_bytes()
    c = rv.caption_action(cdir, "1", "revise", text="نص معدل")[0]
    assert c.displayed == "نص معدل" and c.verbatim == "كلام واضح" and c.edited and c.status == rv.APPROVED
    assert tp.read_bytes() == before and (cdir / rv.CAPTION_BLOCKS_FILE).read_bytes() == blocks_before
    # persists across a fresh load
    assert rv.displayed_captions(cdir)[0]["text"] == "نص معدل"
    assert rv.caption_action(cdir, "1", "reset")[0].displayed == "كلام واضح"
    assert rv.caption_views(cdir)[0].edited is False and rv.caption_views(cdir)[0].status == rv.PENDING


def test_override_ignored_when_the_source_text_changed(tmp_path):
    cdir, ws = _env(tmp_path)
    tp = _transcript(ws)
    rv.build_caption_blocks(cdir, tp)
    rv.caption_action(cdir, "1", "revise", text="edit")
    blocks = json.loads((cdir / rv.CAPTION_BLOCKS_FILE).read_text(encoding="utf-8"))
    blocks["blocks"][0]["text"] = "كلام مختلف"
    (cdir / rv.CAPTION_BLOCKS_FILE).write_text(json.dumps(blocks, ensure_ascii=False), encoding="utf-8")
    c = rv.caption_views(cdir)[0]
    assert c.displayed == "كلام مختلف" and c.override_stale and c.status == rv.PENDING


def test_caption_timestamp_lookup_and_status_actions(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.build_caption_blocks(cdir, _transcript(ws))
    views = rv.caption_views(cdir)
    assert rv.resolve_caption(views, "00:23").id == 2
    assert rv.resolve_caption(views, "00:21.4").id == 2
    assert rv.resolve_caption(views, "00:24.5").id == 2  # within the near window
    with pytest.raises(rv.ReviewError):
        rv.resolve_caption(views, "00:50")
    assert rv.caption_action(cdir, "00:23", "approve")[0].status == rv.APPROVED
    done = rv.caption_action(cdir, None, "approve-all")
    assert len(done) == 3 and all(c.status == rv.APPROVED for c in rv.caption_views(cdir))


def test_low_confidence_only_where_known(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.build_caption_blocks(cdir, _transcript(ws))
    low = {c.id: c.low_confidence for c in rv.caption_views(cdir)}
    assert low == {1: False, 2: True, 3: False}  # no confidences -> not marked
    s = rv.summary(cdir, ws, SHA)
    assert any("caption 2" in b for b in s.blockers)
    rv.caption_action(cdir, "2", "approve")
    assert not any("caption" in b for b in rv.summary(cdir, ws, SHA).blockers)


# ---- summary, blockers and the gate --------------------------------------------------------------------------


def _approve_all(cdir, ws):
    for v in rv.sync(cdir, ws, SHA):
        rv.moment_action(cdir, ws, SHA, v.id, "approve")


def test_blocker_calculation_and_gate_refuses_with_blockers(tmp_path):
    cdir, ws = _env(tmp_path)
    s = rv.summary(cdir, ws, SHA)
    assert len(s.blockers) == 3 and s.counts()[rv.PENDING] == 3
    with pytest.raises(rv.ReviewError, match="blocker"):
        rv.grant_full_review(cdir, ws, SHA)
    with pytest.raises(rv.ReviewError):
        rv.require_full_review_permission(cdir, ws, SHA)
    rv.moment_action(cdir, ws, SHA, "m1", "approve")
    rv.moment_action(cdir, ws, SHA, "m2", "note", note="x")
    rv.moment_action(cdir, ws, SHA, "m3", "reject")
    c = rv.summary(cdir, ws, SHA).counts()
    assert (c[rv.APPROVED], c[rv.NEEDS_REVISION], c[rv.REJECTED]) == (1, 1, 1)
    assert len(rv.summary(cdir, ws, SHA).blockers) == 2


def test_unrendered_moment_is_a_blocker(tmp_path):
    cdir, ws = _env(tmp_path, preview=False)
    assert any("no preview" in b for b in rv.summary(cdir, ws, SHA).blockers)


def test_full_review_needs_explicit_permission_that_later_changes_void(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    assert not rv.summary(cdir, ws, SHA).blockers
    with pytest.raises(rv.ReviewError, match="permission"):
        rv.require_full_review_permission(cdir, ws, SHA)  # blockers 0 is not consent
    rv.grant_full_review(cdir, ws, SHA)
    rv.require_full_review_permission(cdir, ws, SHA)  # now allowed
    rv.moment_action(cdir, ws, SHA, "m2", "reopen")  # the review state moved on
    with pytest.raises(rv.ReviewError):
        rv.require_full_review_permission(cdir, ws, SHA)


def test_full_review_versions_are_revisioned_and_never_overwrite(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    prev = cdir / "previews"
    rv.grant_full_review(cdir, ws, SHA)
    assert rv.next_full_version(cdir) == 1
    (prev / "full_review_v001.mp4").write_bytes(b"one")
    rec = rv.record_full_review(
        cdir, ws, SHA, version=1, rel_path="previews/full_review_v001.mp4", duration_s=30.0,
        audio={"ok": True}, expected_duration_s=30.0,
    )
    assert rec["source_hash"] and (cdir / rec["sources_archive"] / "a.tsx").is_file()
    assert rv.full_state(cdir)["permission"] is None  # consumed: the next render asks again
    assert rv.next_full_version(cdir) == 2
    with pytest.raises(rv.ReviewError):
        rv.record_full_review(cdir, ws, SHA, version=1, rel_path="x", duration_s=1, audio={}, expected_duration_s=1)
    assert (prev / "full_review_v001.mp4").read_bytes() == b"one"


def test_moment_approval_is_not_whole_video_approval(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    assert rv.full_state(cdir)["final"] is None
    with pytest.raises(rv.ReviewError):
        rv.approve_full_review(cdir, ws, SHA)
    rv.grant_full_review(cdir, ws, SHA)
    (cdir / "previews" / "full_review_v001.mp4").write_bytes(b"one")
    rv.record_full_review(
        cdir, ws, SHA, version=1, rel_path="previews/full_review_v001.mp4", duration_s=1, audio={},
        expected_duration_s=1,
    )
    assert rv.full_state(cdir)["final"] is None
    assert rv.approve_full_review(cdir, ws, SHA)["approved"] is True
    assert rv.full_state(cdir)["final"]["version"] == 1


def test_whole_video_approval_refuses_when_sources_moved_on(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    rv.grant_full_review(cdir, ws, SHA)
    (cdir / "previews" / "full_review_v001.mp4").write_bytes(b"one")
    rv.record_full_review(
        cdir, ws, SHA, version=1, rel_path="previews/full_review_v001.mp4", duration_s=1, audio={},
        expected_duration_s=1,
    )
    (ws / "src" / "a.tsx").write_text("after the review", encoding="utf-8")
    with pytest.raises(rv.ReviewError, match="sources changed"):
        rv.approve_full_review(cdir, ws, SHA)


# ---- CLI wiring and boundaries ---------------------------------------------------------------------------------


def test_cli_registers_review_commands():
    from typer.testing import CliRunner

    from video_edit_agent.cli.main import app

    r = CliRunner()
    for group, cmds in {
        "review": ["summary", "moments", "moment", "captions"],
        "caption": ["approve", "revise", "reset", "approve-all", "build"],
        "moment": ["approve", "reject", "remove", "note", "status", "reopen"],
        "full-review": ["status", "allow", "render", "approve", "revoke"],
    }.items():
        out = r.invoke(app, [group, "--help"]).output
        for c in cmds:
            assert c in out, (group, c)


def test_review_module_has_no_effect_taxonomy_or_legacy_dependencies():
    import video_edit_agent.creative_motion.review as mod

    src = Path(mod.__file__).read_text(encoding="utf-8")
    for banned in ("DynamicCreativeScene", "StyleDNA", "HyperFrames", "Brand A", "video 3", "effect"):
        assert banned not in src, banned
    assert not any(n for n in dir(mod) if "effect" in n.lower())
