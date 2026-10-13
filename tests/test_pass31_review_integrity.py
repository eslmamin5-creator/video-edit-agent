"""Pass 3.1: review integrity. Caption overrides reach the render artifact; moment approvals go stale only for the
moment whose own dependencies changed. Synthetic fixtures only."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import human_gate as hg
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import review as rv

SHA = "cleansha0001"

SCENES = """import React from "react";
import {Sequence} from "remotion";
import {Matte, Ink} from "./kit";

const shared = {fontSize: 100};

/** moment A: a plain headline */
export const MomA: React.FC = () => <div style={{...shared}}><Matte name="pic_a" /></div>;

/* moment B: a strike */
export const MomB: React.FC = () => <div style={{fontSize: 40}}><Matte name="pic_b" /><Ink /></div>;

export const MomC: React.FC = () => <div>third</div>;
"""

KIT = """export const Matte = ({name}: {name: string}) => <video src={`matte/${name}.webm`} />;
export const Ink = () => <svg />;
"""

MAIN = """import React from "react";
import {Sequence} from "remotion";
import {MomA, MomB, MomC} from "./scenes";

export const Unrelated = () => <div>chrome</div>;

export const Main: React.FC = () => (
  <>
    <Sequence from={0} durationInFrames={120}><MomA /></Sequence>
    <Sequence from={300} durationInFrames={120}><MomB /></Sequence>
    <Sequence from={600} durationInFrames={120}><MomC /></Sequence>
  </>
);
"""


def _env(tmp_path: Path, *, preview: bool = True):
    cdir = tmp_path / "creative"
    ws = cdir / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "public" / "matte").mkdir(parents=True)
    (ws / "src" / "scenes.tsx").write_text(SCENES, encoding="utf-8")
    (ws / "src" / "kit.tsx").write_text(KIT, encoding="utf-8")
    (ws / "src" / "Main.tsx").write_text(MAIN, encoding="utf-8")
    (ws / "public" / "matte" / "pic_a.webm").write_bytes(b"matte-a-v1")
    (ws / "public" / "matte" / "pic_b.webm").write_bytes(b"matte-b-v1")
    ms = [
        {"id": "mom-a", "start": 0.0, "end": 4.0, "concept": "a", "why": "wa"},
        {"id": "mom-b", "start": 10.0, "end": 14.0, "concept": "b", "why": "wb"},
        {"id": "mom-c", "start": 20.0, "end": 24.0, "concept": "c", "why": "wc"},
    ]
    moments_mod.save(cdir, {"version": 1, "moments": ms})
    hg.decide_captions(cdir)
    if preview:
        for m in ms:
            _preview(cdir, ws, m["id"])
    return cdir, ws


def _preview(cdir: Path, ws: Path, mid: str) -> None:
    m = moments_mod.find(moments_mod.load(cdir), mid)
    (cdir / "previews").mkdir(exist_ok=True)
    (cdir / "previews" / f"moment-{mid}.mp4").write_bytes(b"mp4")
    moments_mod.record_preview(
        cdir, mid, preview=f"previews/moment-{mid}.mp4", screenshots=[],
        current_hash=rv.moment_hash(cdir, ws, SHA, m),
    )


def _status(cdir, ws):
    return {v.id: v for v in rv.sync(cdir, ws, SHA)}


def _approve_all(cdir, ws):
    for mid in ("mom-a", "mom-b", "mom-c"):
        hg.user_approve(cdir, ws, SHA, mid)


def _edit(ws: Path, rel: str, old: str, new: str) -> None:
    p = ws / rel
    text = p.read_text(encoding="utf-8")
    assert old in text
    p.write_text(text.replace(old, new, 1), encoding="utf-8")


def _transcript(ws: Path) -> Path:
    p = ws / "public" / "transcript.json"
    p.write_text(json.dumps({"segments": [
        {"id": "s0", "start": 1.0, "end": 3.0, "text": "كلام واضح"},
        {"id": "s1", "start": 11.0, "end": 13.0, "text": "اتكلم بالمصري"},
        {"id": "s2", "start": 30.0, "end": 32.0, "text": "بره كل المشاهد"},
    ]}, ensure_ascii=False), encoding="utf-8")
    return p


# ---- dependency-scoped invalidation ---------------------------------------------------------------------------


def test_editing_one_moments_source_leaves_the_others_approved(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    _edit(ws, "src/scenes.tsx", '<div style={{fontSize: 40}}>', '<div style={{fontSize: 36}}>')  # moment B only
    v = _status(cdir, ws)
    assert v["mom-b"].status == rv.PENDING and v["mom-b"].stale and "changed since approval" in v["mom-b"].invalidated
    assert v["mom-a"].status == rv.APPROVED and not v["mom-a"].stale
    assert v["mom-c"].status == rv.APPROVED and not v["mom-c"].stale


def test_rerendering_one_moment_does_not_touch_other_approvals(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    _edit(ws, "src/scenes.tsx", "<div>third</div>", "<div>third, revised</div>")
    _preview(cdir, ws, "mom-c")
    v = _status(cdir, ws)
    assert v["mom-c"].status == rv.PENDING and v["mom-c"].revision == 2 and not v["mom-c"].stale
    assert v["mom-a"].status == rv.APPROVED and v["mom-b"].status == rv.APPROVED
    s = rv.summary(cdir, ws, SHA)
    assert len(s.blockers) == 1 and "mom-c" in s.blockers[0]


def test_shared_helper_invalidates_only_the_moments_that_use_it(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    _edit(ws, "src/scenes.tsx", "{fontSize: 100}", "{fontSize: 120}")  # `shared` is referenced by MomA only
    v = _status(cdir, ws)
    assert v["mom-a"].status == rv.PENDING
    assert v["mom-b"].status == rv.APPROVED and v["mom-c"].status == rv.APPROVED


def test_shared_kit_component_invalidates_the_moments_that_render_it(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    _edit(ws, "src/kit.tsx", "export const Ink = () => <svg />;", "export const Ink = () => <svg id='x' />;")
    v = _status(cdir, ws)
    assert v["mom-b"].status == rv.PENDING  # the only moment using Ink
    assert v["mom-a"].status == rv.APPROVED and v["mom-c"].status == rv.APPROVED


def test_relevant_asset_edit_invalidates_only_dependent_moments(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    (ws / "public" / "matte" / "pic_a.webm").write_bytes(b"matte-a-v2")
    v = _status(cdir, ws)
    assert v["mom-a"].status == rv.PENDING and v["mom-a"].stale
    assert v["mom-b"].status == rv.APPROVED and v["mom-c"].status == rv.APPROVED
    (ws / "public" / "matte" / "unrelated.webm").write_bytes(b"x")
    assert _status(cdir, ws)["mom-b"].status == rv.APPROVED


def test_timeline_placement_of_a_moment_is_part_of_its_dependency(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    _edit(ws, "src/Main.tsx", "<Sequence from={300} durationInFrames={120}>", "<Sequence from={310} durationInFrames={120}>")
    v = _status(cdir, ws)
    assert v["mom-b"].status == rv.PENDING
    assert v["mom-a"].status == rv.APPROVED and v["mom-c"].status == rv.APPROVED
    _preview(cdir, ws, "mom-b")
    hg.user_approve(cdir, ws, SHA, "mom-b")  # an unrelated declaration in the same file touches nobody
    _edit(ws, "src/Main.tsx", "<div>chrome</div>", "<div>chrome v2</div>")
    assert all(x.status == rv.APPROVED for x in _status(cdir, ws).values())


def test_registered_files_replace_automatic_discovery(tmp_path):
    cdir, ws = _env(tmp_path)
    data = moments_mod.load(cdir)
    data["moments"][0]["files"] = ["src/kit.tsx"]
    moments_mod.save(cdir, data)
    _preview(cdir, ws, "mom-a")
    _approve_all(cdir, ws)
    _edit(ws, "src/scenes.tsx", "{fontSize: 100}", "{fontSize: 120}")  # not a registered file of mom-a
    v = _status(cdir, ws)
    assert v["mom-a"].status == rv.APPROVED
    _edit(ws, "src/kit.tsx", "<svg />", "<svg id='k' />")
    assert _status(cdir, ws)["mom-a"].status == rv.PENDING


def test_unlocatable_moment_falls_back_to_all_sources(tmp_path):
    cdir, ws = _env(tmp_path)
    data = moments_mod.load(cdir)
    data["moments"].append({"id": "mystery", "start": 40.0, "end": 44.0})
    moments_mod.save(cdir, data)
    _preview(cdir, ws, "mystery")
    hg.user_approve(cdir, ws, SHA, "mystery")
    _edit(ws, "src/scenes.tsx", "<div>third</div>", "<div>third!</div>")
    assert _status(cdir, ws)["mystery"].status == rv.PENDING  # broad, but never wrong


def test_time_range_and_clean_video_are_part_of_the_hash(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    v = {x.id: x for x in rv.sync(cdir, ws, "another-clean")}
    assert all(x.status == rv.PENDING and x.stale for x in v.values())


def test_legacy_whole_src_records_are_adopted_when_still_current(tmp_path):
    cdir, ws = _env(tmp_path, preview=False)
    for mid in ("mom-a", "mom-b"):
        (cdir / "previews").mkdir(exist_ok=True)
        (cdir / "previews" / f"moment-{mid}.mp4").write_bytes(b"mp4")
        moments_mod.record_preview(
            cdir, mid, preview=f"previews/moment-{mid}.mp4", screenshots=[],
            current_hash=moments_mod.source_hash(ws, SHA),
        )
    state = rv._state(cdir)  # an approval recorded by the previous version
    state["moments"]["mom-a"] = {
        "status": rv.APPROVED, "note": "", "revision": 1, "last_hash": moments_mod.source_hash(ws, SHA),
        "approved_hash": moments_mod.source_hash(ws, SHA), "approved_assets": rv.assets_hash(ws),
        "invalidated": None, "approval": {"actor": "user", "quote": "fine", "at": "2026-01-01T00:00:00+00:00"},
    }
    rv._save(cdir, state)
    v = _status(cdir, ws)
    assert v["mom-a"].status == rv.APPROVED and not v["mom-a"].stale and v["mom-a"].revision == 1
    assert not v["mom-b"].stale
    # a legacy preview that was already out of date stays stale: no decision is invented
    _edit(ws, "src/scenes.tsx", "<div>third</div>", "<div>third?</div>")
    moments_mod.record_preview(
        cdir, "mom-b", preview="previews/moment-mom-b.mp4", screenshots=[], current_hash="legacy-old-hash",
    )
    assert _status(cdir, ws)["mom-b"].stale
    # and only the moment that changed lost its approval afterwards
    _edit(ws, "src/scenes.tsx", "<Ink />", "<Ink />{/* x */}")
    assert _status(cdir, ws)["mom-a"].status == rv.APPROVED


# ---- caption display integration ------------------------------------------------------------------------------


def test_caption_artifact_carries_the_displayed_text_and_follows_resets(tmp_path):
    cdir, ws = _env(tmp_path)
    tp = _transcript(ws)
    transcript_before = tp.read_bytes()
    rv.build_caption_blocks(cdir, tp)
    art = ws / "public" / rv.DISPLAYED_CAPTIONS_FILE
    doc = json.loads(art.read_text(encoding="utf-8"))
    assert [c["text"] for c in doc["captions"]] == ["كلام واضح", "اتكلم بالمصري", "بره كل المشاهد"]
    blocks_before = (cdir / rv.CAPTION_BLOCKS_FILE).read_bytes()
    hg.caption_action(cdir, "00:11", "revise", text="اتكلم بالمصري تمام")
    doc = json.loads(art.read_text(encoding="utf-8"))
    row = next(c for c in doc["captions"] if c["id"] == 2)
    assert row["text"] == "اتكلم بالمصري تمام" and row["verbatim"] == "اتكلم بالمصري" and row["edited"]
    assert tp.read_bytes() == transcript_before and (cdir / rv.CAPTION_BLOCKS_FILE).read_bytes() == blocks_before
    hg.caption_action(cdir, "2", "reset")
    doc = json.loads(art.read_text(encoding="utf-8"))
    assert next(c for c in doc["captions"] if c["id"] == 2)["text"] == "اتكلم بالمصري"
    assert not any(c["edited"] for c in doc["captions"])


def test_stale_override_is_ignored_in_the_artifact(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.build_caption_blocks(cdir, _transcript(ws))
    hg.caption_action(cdir, "1", "revise", text="edit")
    blocks = json.loads((cdir / rv.CAPTION_BLOCKS_FILE).read_text(encoding="utf-8"))
    blocks["blocks"][0]["text"] = "نص جديد"
    (cdir / rv.CAPTION_BLOCKS_FILE).write_text(json.dumps(blocks, ensure_ascii=False), encoding="utf-8")
    assert rv.write_displayed_captions(cdir) is not None
    doc = json.loads((ws / "public" / rv.DISPLAYED_CAPTIONS_FILE).read_text(encoding="utf-8"))
    assert doc["captions"][0]["text"] == "نص جديد" and not doc["captions"][0]["edited"]


def test_no_artifact_when_captions_are_not_active(tmp_path):
    cdir, ws = _env(tmp_path)
    assert rv.write_displayed_captions(cdir) is None
    assert not (ws / "public" / rv.DISPLAYED_CAPTIONS_FILE).exists()


def test_caption_edit_stales_only_the_moment_whose_range_it_is_in(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.build_caption_blocks(cdir, _transcript(ws))
    _approve_all(cdir, ws)
    # building captions changes nothing that is displayed: nothing may go stale
    assert all(x.status == rv.APPROVED and not x.stale for x in _status(cdir, ws).values())
    hg.caption_action(cdir, "00:12", "revise", text="جملة بتحسين العرض")  # inside mom-b (10..14)
    v = _status(cdir, ws)
    assert v["mom-b"].status == rv.PENDING and v["mom-b"].stale and "captions in its range" in v["mom-b"].invalidated
    assert v["mom-a"].status == rv.APPROVED and not v["mom-a"].stale
    assert v["mom-c"].status == rv.APPROVED and not v["mom-c"].stale
    # a caption outside every moment's range changes none of them
    hg.caption_action(cdir, "00:31", "revise", text="برا")
    v = _status(cdir, ws)
    assert v["mom-a"].status == rv.APPROVED and v["mom-c"].status == rv.APPROVED


def test_reset_caption_restores_the_moment_when_nobody_looked_in_between(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.build_caption_blocks(cdir, _transcript(ws))
    _approve_all(cdir, ws)
    hg.caption_action(cdir, "2", "revise", text="تعديل")
    hg.caption_action(cdir, "2", "reset")  # same displayed state as when it was approved
    v = _status(cdir, ws)
    assert v["mom-b"].status == rv.APPROVED and not v["mom-b"].stale


def test_preview_rendered_with_the_edit_is_current_and_reset_makes_it_stale(tmp_path):
    cdir, ws = _env(tmp_path)
    rv.build_caption_blocks(cdir, _transcript(ws))
    hg.caption_action(cdir, "2", "revise", text="تعديل")
    assert _status(cdir, ws)["mom-b"].stale
    _preview(cdir, ws, "mom-b")  # the targeted render includes the displayed edit
    assert not _status(cdir, ws)["mom-b"].stale
    hg.caption_action(cdir, "2", "reset")
    assert _status(cdir, ws)["mom-b"].stale


# ---- removed vs rejected ---------------------------------------------------------------------------------------


def test_removed_moment_is_not_a_blocker_but_rejected_is(tmp_path):
    cdir, ws = _env(tmp_path)
    hg.user_approve(cdir, ws, SHA, "mom-a")
    hg.user_approve(cdir, ws, SHA, "mom-c")
    rv.moment_action(cdir, ws, SHA, "mom-b", "reject")
    s = rv.summary(cdir, ws, SHA)
    assert s.blockers == [f"moment mom-b ({rv.fmt_time(10)}-{rv.fmt_time(14)}): rejected"]
    with pytest.raises(rv.ReviewError):
        hg.user_grant(cdir, ws, SHA)
    rv.moment_action(cdir, ws, SHA, "00:12", "remove")  # "شيل المشهد عند 00:12"
    assert [m["id"] for m in moments_mod.load(cdir)["moments"]] == ["mom-a", "mom-c"]
    s = rv.summary(cdir, ws, SHA)
    assert s.blockers == []
    assert [m.id for m in s.moments] == ["mom-a", "mom-c"]
    assert hg.user_grant(cdir, ws, SHA)["fingerprint"]
    state = json.loads((cdir / rv.REVIEW_FILE).read_text(encoding="utf-8"))
    assert state["removed"][0]["id"] == "mom-b" and "mom-b" not in state["moments"]


def test_gate_still_needs_zero_real_blockers_after_a_targeted_revision(tmp_path):
    cdir, ws = _env(tmp_path)
    _approve_all(cdir, ws)
    hg.user_grant(cdir, ws, SHA)
    _edit(ws, "src/scenes.tsx", "<div>third</div>", "<div>third again</div>")
    with pytest.raises(rv.ReviewError, match="blocker"):
        rv.require_full_review_permission(cdir, ws, SHA)
    _preview(cdir, ws, "mom-c")
    with pytest.raises(rv.ReviewError):  # the new revision has to be approved again
        rv.require_full_review_permission(cdir, ws, SHA)
    hg.user_approve(cdir, ws, SHA, "mom-c")
    with pytest.raises(rv.ReviewError, match="permission|changed"):
        rv.require_full_review_permission(cdir, ws, SHA)  # permission was voided by the change
    assert len(rv.summary(cdir, ws, SHA).blockers) == 0


# ---- CLI wiring ------------------------------------------------------------------------------------------------


def test_cli_caption_revise_writes_the_displayed_artifact(tmp_path):
    from typer.testing import CliRunner

    from video_edit_agent.cli.main import app

    cdir, ws = _env(tmp_path)
    (cdir / "manifest.json").write_text(json.dumps({"clean": {"sha": SHA}}), encoding="utf-8")
    rv.build_caption_blocks(cdir, _transcript(ws))
    edit_dir = cdir.parent
    r = CliRunner()
    res = r.invoke(app, ["caption", "revise", str(edit_dir), "00:12", "نص جديد", "--user-quote", "ok (test user)"])
    assert res.exit_code == 0, res.output
    doc = json.loads((ws / "public" / rv.DISPLAYED_CAPTIONS_FILE).read_text(encoding="utf-8"))
    assert doc["captions"][1]["text"] == "نص جديد"
    res = r.invoke(app, ["caption", "reset", str(edit_dir), "00:12"])
    assert res.exit_code == 0, res.output
    doc = json.loads((ws / "public" / rv.DISPLAYED_CAPTIONS_FILE).read_text(encoding="utf-8"))
    assert doc["captions"][1]["text"] == "اتكلم بالمصري"
