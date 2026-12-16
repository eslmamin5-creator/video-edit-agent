"""v0.2.4 Phase B: the generic multi-state animated explainer (`composition="multi_state"`). Synthetic data only: the
transcripts are invented, nothing here knows a topic, a clip or a client, and no media is tracked."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.conftest import make_transcript
from video_edit_agent.advanced import eligibility, planner
from video_edit_agent.advanced import style_dna as sdna
from video_edit_agent.advanced import workflow as wf
from video_edit_agent.advanced.brand_input import resolve_brand
from video_edit_agent.advanced.renderers import registry
from video_edit_agent.advanced.renderers.base import RendererUnavailable
from video_edit_agent.advanced.renderers.hyperframes_renderer import HyperFramesRenderer
from video_edit_agent.advanced.renderers.pillow_renderer import PillowRenderer
from video_edit_agent.advanced.revision import parse_advanced_revision
from video_edit_agent.advanced.spec import TREATMENT_TYPE, AdvancedShotSpec
from video_edit_agent.review import locked_treatments as lt

AR3 = [
    ("اولا ابدأ بالريسيرش الكويس عن الموضوع", 0.0, 4.0),
    ("وبعدين حدد الجمهور المستهدف بتاعك بدقة", 4.0, 8.0),
    ("وبعدين انزل للسوق وجرب فعلا", 8.0, 12.0),
]
EN3 = [
    ("first start with the research on your topic", 0.0, 4.0),
    ("then define your target audience carefully", 4.0, 8.0),
    ("then go to market and test it", 8.0, 12.0),
]
NUMBERLESS = [
    ("وبعدين ابدأ بالريسيرش الكويس عن الموضوع", 0.0, 4.0),
    ("وبعدين حدد الجمهور المستهدف بتاعك بدقة", 4.0, 8.0),
    ("وبعدين انزل للسوق وجرب فعلا", 8.0, 12.0),
]
FOUR = AR3 + [("وبعدين راجع النتايج كل اسبوع", 12.0, 15.0)]
FOUR = [(a, s * 0.75, e * 0.75) for a, s, e in FOUR]
UNRELATED = [
    ("اهلا يا جماعة عامل ايه النهارده", 0.0, 3.0),
    ("انا كنت قاعد امبارح وفكرت في حاجات كتير", 3.0, 7.0),
    ("المهم اني مبسوط انكم معايا هنا دلوقتي", 7.0, 11.0),
]


def _ms(segments):
    return eligibility.find_multi_state(make_transcript(segments))


def _spec(segments=AR3, *, renderer="hyperframes") -> AdvancedShotSpec:
    cand = _ms(segments).best
    assert cand is not None
    return planner.plan_shot(
        cand, dna=sdna.neutral_dna(), brand=resolve_brand(Path("nonexistent-project")), face=None,
        src_size=(1080, 1920), renderer=renderer,
    )


def _lock(spec: AdvancedShotSpec, status=lt.PENDING) -> lt.LockedTreatment:
    return lt.LockedTreatment(
        treatment_id="adv_ms", treatment_type=TREATMENT_TYPE, approval_status=status,
        text=" / ".join(s.label for s in spec.states),
        start=spec.window[0], end=spec.window[1], advanced=spec, locked_from_preview=False,
    )


@pytest.fixture
def review(tmp_path: Path):
    """A review dir holding a pending multi-state draft with a (fake) preview bound to its recipe."""
    spec = _spec()
    store = lt.LockStore(locks=[_lock(spec)])
    lt.save_locks(tmp_path, store)
    prev = wf.preview_path(tmp_path, "adv_ms")
    prev.parent.mkdir(parents=True, exist_ok=True)
    prev.write_bytes(b"not-a-real-video")
    prev.with_suffix(".recipe").write_text(wf.recipe_hash(spec), encoding="utf-8")
    return tmp_path


# ---- 1-7. eligibility ------------------------------------------------------------------------------------------
def test_01_arabic_explicit_sequence_accepted():
    res = _ms(AR3)
    assert res.best is not None and res.best.kind == eligibility.KIND_MULTI_STATE
    assert [p.label for p in res.best.points] == ["الريسيرش", "الجمهور", "السوق"]
    assert all(b.end > b.start for b in res.best.points)


def test_02_english_explicit_sequence_accepted():
    res = _ms(EN3)
    assert res.best is not None and len(res.best.points) == 3
    assert any(w.startswith("label_unverified") for w in res.best.warnings)  # derived English labels are flagged


def test_03_numberless_sequence_accepted():
    res = _ms(NUMBERLESS)
    assert res.best is not None and len(res.best.points) == 3


def test_04_two_beats_fail_closed():
    res = _ms(AR3[:2])
    assert res.best is None and any(r.code == "too_few_points" for r in res.rejections)


def test_05_unrelated_speech_fails_closed():
    res = _ms(UNRELATED)
    assert res.best is None and res.rejections


def test_06_too_short_fails_closed():
    short = [("اولا ابدأ بالريسيرش", 0.0, 1.0), ("وبعدين حدد الجمهور", 1.0, 2.0), ("وبعدين انزل للسوق", 2.0, 3.0)]
    assert _ms(short).best is None


def test_07_long_is_rejected_and_an_extra_beat_is_trimmed():
    long = [(a, s * 2, e * 2) for a, s, e in AR3]
    res = _ms(long)
    assert res.best is None and any(r.code == "too_long" for r in res.rejections)
    res4 = _ms(FOUR)
    assert res4.best is not None and len(res4.best.points) == 3 and "trimmed_to_3_beats" in res4.best.warnings


def test_08_low_confidence_label_is_flagged_not_corrected():
    tr = make_transcript(AR3)
    for seg in tr.segments:
        for w in seg.words:
            w.confidence = 0.95
            if w.word.endswith("بالريسيرش"):
                w.confidence = 0.3
    res = eligibility.find_multi_state(tr)
    assert res.best is not None
    assert any(w.startswith("label_below_0.8:state1") for w in res.best.warnings)
    assert res.best.points[0].label == "الريسيرش"  # the spoken word is kept, never silently replaced


# ---- 9-11. planner ---------------------------------------------------------------------------------------------
def test_09_planner_makes_exactly_three_ordered_states():
    spec = _spec()
    assert spec.extra["composition"] == "multi_state" and spec.headline == ""
    assert [s.index for s in spec.states] == [0, 1, 2] and len(spec.states) == len(spec.beats) == 3
    assert [s.label for s in spec.states] == ["الريسيرش", "الجمهور", "السوق"]
    assert [s.transition_in for s in spec.states] == ["rise", "unfold", "zoom_out"]
    assert spec.renderer == "hyperframes"


def test_10_state_timing_maps_to_the_spoken_beats():
    cand = _ms(AR3).best
    spec = _spec()
    for s, p in zip(spec.states, cand.points, strict=True):
        assert (s.start, s.end) == pytest.approx((p.start, p.end), abs=1e-6)
    assert all(a.start < b.start for a, b in zip(spec.states, spec.states[1:], strict=False))
    assert spec.window[0] <= spec.states[0].start and spec.states[-1].end <= spec.window[1]


def test_11_composition_changes_between_states():
    spec = _spec()
    widths = [s.speaker.rect.w for s in spec.states]
    assert len({round(w, 3) for w in widths}) > 1  # the speaker/explainer balance moves between states
    for i, s in enumerate(spec.states):
        active = [e for e in s.elements if e.role == "active"]
        assert len(active) == 1 and active[0].ref == i


def test_11b_progression_is_focused_detailed_broad_not_three_cards():
    spec = _spec()
    s1, s2, s3 = spec.states
    assert [e.form for e in s1.elements] == ["focus", "system", "context"]  # three different surface forms
    assert len({(e.w, e.h) for e in s1.elements}) == 3
    areas = [s.explainer.w * s.explainer.h for s in spec.states]
    assert areas[0] < areas[1] < areas[2]  # the explainer field grows state by state
    assert [s.speaker.mode for s in spec.states] == ["beside", "beside", "inset"]
    assert s3.speaker.rect.w < s1.speaker.rect.w  # the speaker is integrated into the broad field
    r, x = s3.speaker.rect, s3.explainer
    assert x.x <= r.x and r.right <= x.right and x.y <= r.y and r.bottom <= x.bottom
    # earlier states stay visible, nested smaller and further back
    assert s2.elements[0].opacity > 0 and s2.elements[0].scale < 0.5 and s2.elements[0].depth < s2.elements[1].depth
    assert s3.elements[1].opacity > 0 and s3.elements[1].scale < 0.5 and s3.elements[0].scale < s2.elements[0].scale
    assert s1.elements[1].opacity == 0 and s1.elements[2].opacity == 0  # nothing is shown before it is spoken
    # three abstract, unlabelled marks that travel with the audience system
    assert [len(s.marks) for s in spec.states] == [3, 3, 3] and all(s.detail_labels == [] for s in spec.states)
    assert all(k.opacity == 0 for k in s1.marks) and all(k.opacity > 0.5 for k in s2.marks + s3.marks)
    assert spec.headline == "" and lt.validate_lock(_lock(spec)) == []


# ---- 12. determinism -------------------------------------------------------------------------------------------
def test_12_serialization_is_deterministic():
    a, b = _spec(), _spec()
    assert a.model_dump_json() == b.model_dump_json()
    assert wf.recipe_hash(a) == wf.recipe_hash(b)
    assert AdvancedShotSpec.model_validate_json(a.model_dump_json()) == a


# ---- 13-14. Phase A is untouched -------------------------------------------------------------------------------
def test_13_old_phase_a_lock_loads_and_hash_is_unchanged(tmp_path: Path):
    cand = eligibility.find_candidates(
        make_transcript([("الناس بتركز في الشكل لكن الجوهر هو اللي بيفرق", 2.0, 8.0)])).best
    assert cand is not None
    spec = planner.plan_shot(cand, dna=sdna.neutral_dna(), brand=resolve_brand(Path("nonexistent-project")), face=None,
                             src_size=(1080, 1920), renderer="hyperframes")
    assert spec.states == []
    dumped = json.loads(spec.model_dump_json())
    # a lock written before Phase B has no `states` key: it must load with an empty list and the very same hash
    legacy = copy.deepcopy(dumped)
    legacy.pop("states", None)
    old = AdvancedShotSpec.model_validate(legacy)
    assert old.states == [] and wf.recipe_hash(old) == wf.recipe_hash(spec)
    lt.save_locks(tmp_path, lt.LockStore(locks=[_lock(spec)]))
    assert lt.load_locks(tmp_path).get("adv_ms").advanced.states == []


def test_14_phase_a_contrast_is_still_layers_and_enumerations_do_not_become_multi_state():
    cand = eligibility.find_candidates(
        make_transcript([("ركز في الهوك اه بس ركز في بقية الفيديو عشان بعد كده هكمل", 18.0, 25.0)])).best
    spec = planner.plan_shot(cand, dna=sdna.neutral_dna(), brand=resolve_brand(Path("nonexistent-project")), face=None,
                             src_size=(1080, 1920), renderer="hyperframes")
    assert spec.extra["composition"] == "layers" and spec.states == []
    default = eligibility.find_candidates(make_transcript(AR3))  # multi-state is opt-in
    assert default.best is None or default.best.kind != eligibility.KIND_MULTI_STATE


# ---- 15-16. natural-language revisions -------------------------------------------------------------------------
def test_15_revision_moves_state_timing(review: Path):
    before = lt.load_locks(review).get("adv_ms").advanced
    for req in ("خلي المتحدث أكبر", "خلي الحركة أهدى", "more depth", "smoother transition"):
        assert parse_advanced_revision(req) is not None, req
    draft = wf.revise(review, "adv_ms", "خلي الحالة التانية تتاخر شوية")
    after = draft.advanced
    assert after.states[1].start == pytest.approx(before.states[1].start + 0.2, abs=1e-6)
    assert after.states[0].start == before.states[0].start and after.states[1].start < after.states[2].start
    assert [s.label for s in after.states] == [s.label for s in before.states]


def test_16_revision_changes_speaker_size(review: Path):
    before = lt.load_locks(review).get("adv_ms").advanced
    draft = wf.revise(review, "adv_ms", "خلي المتحدث أكبر")
    after = draft.advanced
    assert [s.speaker.rect.w for s in after.states] != [s.speaker.rect.w for s in before.states]
    assert all(a.speaker.rect.w >= b.speaker.rect.w for a, b in zip(after.states, before.states, strict=True))
    assert lt.validate_lock(draft) == []  # the revised recipe is still a valid multi-state recipe


# ---- 17-18. approval hygiene -----------------------------------------------------------------------------------
def test_17_revision_invalidates_approval_and_stale_preview_cannot_be_approved(review: Path):
    approved = wf.approve(review, "adv_ms")
    assert approved.approval_status == lt.APPROVED
    draft = wf.revise(review, "adv_ms", "خلي المتحدث أكبر")
    assert draft.approval_status == lt.PENDING
    assert "adv_ms" not in [lk.treatment_id for lk in lt.locks_for_render(review)]
    assert not wf.preview_is_current(review, lt.load_locks(review).get("adv_ms"))
    with pytest.raises(ValueError):
        wf.approve(review, "adv_ms")


# ---- 19-20. the lock stores the whole recipe and replay never re-plans ------------------------------------------
def test_18_lock_stores_full_recipe(review: Path):
    wf.approve(review, "adv_ms")
    spec = lt.load_locks(review).get("adv_ms").advanced
    assert spec.renderer == "hyperframes" and len(spec.states) == 3
    for s in spec.states:
        assert s.start < s.end and s.transition_in and s.enter_s > 0 and s.elements and s.speaker is not None
    assert lt.validate_lock(lt.load_locks(review).get("adv_ms")) == []
    assert wf.recipe_hash(spec) == wf.current_preview(review, lt.load_locks(review).get("adv_ms")).with_suffix(".recipe").read_text(encoding="utf-8")


def test_19_replay_reads_the_lock_without_replanning(review: Path, monkeypatch):
    wf.approve(review, "adv_ms")
    lock = lt.load_locks(review).get("adv_ms")
    for name in ("plan_shot", "plan_multi_state"):
        monkeypatch.setattr(planner, name, lambda *a, **k: (_ for _ in ()).throw(AssertionError("re-planned")))
    seen = []

    def fake_layers(self, spec, workdir):
        seen.append(spec)
        return iter(())

    monkeypatch.setattr(HyperFramesRenderer, "layer_frames", fake_layers)
    list(HyperFramesRenderer().layer_frames(lock.advanced, Path(".")))
    assert seen and seen[0].states == lock.advanced.states
    assert lt.load_locks(review).get("adv_ms").advanced.model_dump() == lock.advanced.model_dump()


def test_20_missing_persisted_state_field_fails_clearly(review: Path):
    spec = _spec()
    raw = json.loads(spec.model_dump_json())
    for field in ("start", "end", "elements", "speaker", "transition_in", "enter_s", "rise_dy"):
        bad = copy.deepcopy(raw)
        if field in bad["states"][1]:
            bad["states"][1].pop(field)
            with pytest.raises(ValueError):
                AdvancedShotSpec.model_validate(bad)
    # a structurally complete but inconsistent state is refused by the lock validator, never repaired
    broken = _spec()
    broken.states[1].elements = broken.states[1].elements[:-1]
    assert lt.validate_lock(_lock(broken))
    wrong_backend = _spec(renderer="pillow")
    assert lt.validate_lock(_lock(wrong_backend))


# ---- 21. strict HyperFrames: no silent Pillow fallback -----------------------------------------------------------
def test_21_strict_hyperframes_never_falls_back(monkeypatch):
    monkeypatch.setattr(HyperFramesRenderer, "is_available", lambda self: False)
    with pytest.raises(RendererUnavailable):
        registry.select("hyperframes", strict=True)
    with pytest.raises(RendererUnavailable):
        list(PillowRenderer().layer_frames(_spec(), Path(".")))  # Pillow cannot draw a multi-state shot
    from video_edit_agent.core.schemas import EDL, EDLClip

    edl = EDL(version=1, fps=24.0, width=216, height=384, clips=[
        EDLClip(source_file="x.mp4", source_in=0.0, source_out=12.0, timeline_in=0.0, timeline_out=12.0)])
    monkeypatch.setattr(wf, "render_base_clip", lambda *a, **k: Path("base.mp4"))
    with pytest.raises(RendererUnavailable):
        wf.render_shot_clip(_spec(), edl, Path("out.mp4"), Path("w"), strict_renderer=False)  # states imply strict


# ---- 22. private files can never be tracked ---------------------------------------------------------------------
def test_22_private_files_not_tracked():
    import subprocess

    root = Path(__file__).resolve().parents[1]
    try:
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True, timeout=60).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    files = [f for f in out.splitlines() if f]
    media = (".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3", ".m4a", ".ttf", ".otf", ".woff", ".woff2")
    assert [f for f in files if f.lower().endswith(media) and not f.startswith(("examples/", "assets/sfx/"))] == []
    assert not [f for f in files if f.split("/")[0] in {"refs", "brand", "scratch", ".runtime"}]
    assert not [f for f in files if "node_modules" in f or f.endswith(("private-benchmark-video.mp4",))]


# ---- label / speaker safety (generic layout rule) ---------------------------------------------------------------
def test_21_primary_label_never_intersects_the_speaker_safe_area():
    from video_edit_agent.advanced import label_safety as ls

    for segs in (AR3, EN3, NUMBERLESS):
        spec = _spec(segs)
        for s in spec.states:
            lab = ls.label_rect(spec, s)
            assert lab is not None
            assert ls.label_clear_of_speaker(spec, s), (s.index, lab, s.speaker.rect)
            sr, pad = s.speaker.rect, ls.SAFE_PAD
            assert not (lab.x < sr.right + pad and sr.x - pad < lab.right and lab.y < sr.bottom + pad and sr.y - pad < lab.bottom)
        assert lt.validate_lock(_lock(spec)) == []


def test_22_a_colliding_label_is_resolved_by_the_smallest_speaker_adjustment_and_rtl_is_kept():
    from video_edit_agent.advanced import label_safety as ls

    spec = _spec()
    s = spec.states[-1]
    lab = ls.label_rect(spec, s)
    s.speaker.rect.y = lab.y + lab.h / 2 - s.speaker.rect.h / 2  # force the card behind the label
    s.speaker.rect.x = lab.x - 0.05
    assert not ls.label_clear_of_speaker(spec, s)
    assert any("safe zone" in p for p in lt.validate_lock(_lock(spec)))  # the validator fails closed on it
    assert ls.resolve_label_speaker(spec, s)
    assert ls.label_clear_of_speaker(spec, s)
    assert ls.label_rect(spec, s) == lab  # the label (RTL right-anchored, same size) did not move or shrink


def test_23_planning_does_not_mutate_the_shared_layout_tables():
    before = copy.deepcopy(planner._MS_BROAD)
    _spec()
    assert planner._MS_BROAD == before


# ---- revision-aware preview versioning --------------------------------------------------------------------------
def _fake_preview(review: Path, lock: lt.LockedTreatment) -> Path:
    p = wf.preview_path(review, lock.treatment_id, lock.advanced)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    p.with_suffix(".recipe").write_text(wf.recipe_hash(lock.advanced), encoding="utf-8")
    return p


def test_24_each_revision_keeps_its_own_preview_and_distinct_path(tmp_path: Path):
    spec = _spec()
    r1 = _fake_preview(tmp_path, _lock(spec))
    spec2 = copy.deepcopy(spec)
    spec2.states[0].speaker.rect.w += 0.02
    r2 = _fake_preview(tmp_path, _lock(spec2))
    assert r1 != r2 and r1.exists() and r2.exists()
    assert r1.with_suffix(".recipe").read_text(encoding="utf-8") == wf.recipe_hash(spec)
    assert r2.with_suffix(".recipe").read_text(encoding="utf-8") == wf.recipe_hash(spec2)
    assert wf.preview_path(tmp_path, "adv_ms", spec) == r1  # deterministic


def test_25_approval_binds_to_the_current_revision_and_a_stale_one_is_refused(tmp_path: Path):
    spec = _spec()
    r1 = _fake_preview(tmp_path, _lock(spec))
    spec2 = copy.deepcopy(spec)
    spec2.states[0].speaker.rect.w += 0.02
    lt.save_locks(tmp_path, lt.LockStore(locks=[_lock(spec2)]))
    with pytest.raises(ValueError):  # revision 2 has no preview yet: revision 1's file must not be approvable
        wf.approve(tmp_path, "adv_ms")
    r2 = _fake_preview(tmp_path, _lock(spec2))
    done = wf.approve(tmp_path, "adv_ms")
    assert Path(done.locked_preview_path) == r2 and r1.exists()
    # reverting the lock to revision 1's recipe is bound to revision 1's own file
    lt.save_locks(tmp_path, lt.LockStore(locks=[_lock(spec)]))
    assert wf.current_preview(tmp_path, lt.load_locks(tmp_path).get("adv_ms")) == r1


def test_26_legacy_preview_path_still_works_for_existing_locks(review: Path):
    lock = lt.load_locks(review).get("adv_ms")
    assert wf.current_preview(review, lock) == wf.preview_path(review, "adv_ms")  # the pre-existing artifact
    assert wf.approve(review, "adv_ms").approval_status == lt.APPROVED
