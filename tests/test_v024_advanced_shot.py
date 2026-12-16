"""v0.2.4 Phase A: the reference-driven `advanced_explainer_shot`. Synthetic data only (no project media, no refs/brand
assets from any real project): every image/video here is generated at test time under tmp_path."""
from __future__ import annotations

import dataclasses
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from tests.conftest import make_transcript, requires_ffmpeg
from video_edit_agent.advanced import brand_input, eligibility, refs
from video_edit_agent.advanced import style_dna as sdna
from video_edit_agent.advanced import workflow as wf
from video_edit_agent.advanced.renderers import registry
from video_edit_agent.advanced.renderers.base import AdvancedShotRenderer, RendererUnavailable
from video_edit_agent.advanced.renderers.hyperframes_renderer import HyperFramesRenderer
from video_edit_agent.advanced.revision import parse_advanced_revision
from video_edit_agent.advanced.spec import TREATMENT_TYPE
from video_edit_agent.core import pipeline
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.review import locked_treatments as lt

FW, FH = 216, 384  # small frames keep the end-to-end checks fast
DURATION = 16.0

TRANSCRIPT_SEGMENTS = [
    ("فيه تلات طرق تبني بيها ثقة مع عملائك", 0.0, 3.0),
    ("اولا اظهر قدام الكاميرا كل يوم بانتظام", 3.0, 6.5),
    ("ثانيا اشرح شغلك بوضوح وبساطة للناس", 6.5, 10.0),
    ("ثالثا رد على كل تعليق في نفس اليوم", 10.0, 13.5),
]
SMALL_TALK = [
    ("اهلا يا جماعة عامل ايه النهارده", 0.0, 3.0),
    ("انا كنت قاعد امبارح وفكرت في حاجات كتير", 3.0, 7.0),
    ("المهم اني مبسوط انكم معايا هنا دلوقتي", 7.0, 11.0),
]


def _transcript(segments=None):
    return make_transcript(segments or TRANSCRIPT_SEGMENTS)


def _png(path: Path, color, *, size=(320, 568), box=True) -> Path:
    img = Image.new("RGB", size, color)
    if box:
        ImageDraw.Draw(img).rectangle((20, 40, size[0] // 2, size[1] // 3), fill=(240, 240, 240))
    img.save(path)
    return path


@pytest.fixture
def refs_project(tmp_path: Path) -> Path:
    (tmp_path / "refs").mkdir()
    _png(tmp_path / "refs" / "a.png", (20, 30, 60))
    _png(tmp_path / "refs" / "b.jpg", (30, 40, 90))
    return tmp_path


def _make_video(path: Path, seconds: float = DURATION) -> Path:
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc=s={FW}x{FH}:d={seconds}:r=24",
         "-f", "lavfi", "-i", f"sine=frequency=330:sample_rate=48000:duration={seconds}",
         "-ac", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
        capture_output=True, check=True, timeout=120,
    )
    return path


def _edl(video: Path, seconds: float = DURATION) -> EDL:
    return EDL(version=1, fps=24.0, width=FW, height=FH, clips=[
        EDLClip(source_file=str(video), source_in=0.0, source_out=seconds, timeline_in=0.0, timeline_out=seconds),
    ])


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A proposed, previewed and approved advanced shot on synthetic media (neutral style, no refs/brand)."""
    from tests.conftest import HAS_FFMPEG

    if not HAS_FFMPEG:
        pytest.skip("ffmpeg not on PATH")
    root = tmp_path_factory.mktemp("adv_world")
    video = _make_video(root / "source.mp4")
    edl = _edl(video)
    review = root / "review"
    prop = wf.propose(root, review, edl, _transcript(), renderer="hyperframes")
    tid = prop.lock.treatment_id
    store = lt.load_locks(review)
    wf.render_preview(review, store.get(tid), edl)
    wf.approve(review, tid)
    return {"root": root, "video": video, "edl": edl, "review": review, "tid": tid}


# ---- 1. refs discovery ------------------------------------------------------------------------------------------
def test_01_refs_discovery(tmp_path: Path):
    (tmp_path / "refs").mkdir()
    _png(tmp_path / "refs" / "x.png", (10, 10, 10))
    _png(tmp_path / "refs" / "y.JPG", (10, 10, 10))
    (tmp_path / "refs" / "clip.mp4").write_bytes(b"\x00")
    (tmp_path / "refs" / "anim.gif").write_bytes(b"GIF89a")
    (tmp_path / "refs" / "notes.txt").write_text("x")
    inv = refs.discover_refs(tmp_path)
    assert inv.exists and not inv.empty
    assert len(inv.images) == 2 and len(inv.videos) == 1 and len(inv.gifs) == 1
    assert all(p.name != "notes.txt" for p in inv.all_files)
    assert inv.fingerprint() == refs.discover_refs(tmp_path).fingerprint()


# ---- 2. StyleDNA schema -----------------------------------------------------------------------------------------
def test_02_style_dna_schema(refs_project: Path):
    dna = sdna.extract_style_dna(refs.discover_refs(refs_project))
    assert dna.source == "refs" and dna.dna_id.startswith("refs-")
    assert dna.composition_density in {"airy", "balanced", "dense"}
    assert dna.typography_scale in {"medium", "large", "xlarge"}
    assert dna.motion_speed in {"calm", "medium", "fast"}
    assert dna.primary_placement in {"left", "right"} and dna.secondary_placement in {"left", "right"}
    assert dna.evidence  # measured traits are recorded
    assert not dna.approved and sdna.needs_approval(dna)  # must be approved before the first shot is built
    again = sdna.StyleDNA.model_validate_json(dna.model_dump_json())
    assert again == dna
    review = refs_project / "review"
    approved = sdna.approve(review, dna)
    assert approved.approved and not sdna.needs_approval(sdna.load_style(review))


# ---- 3. brand discovery -----------------------------------------------------------------------------------------
def test_03_brand_discovery(tmp_path: Path):
    (tmp_path / "brand").mkdir()
    _png(tmp_path / "brand" / "company_logo.png", (200, 30, 30), size=(120, 60), box=False)
    inv = refs.discover_brand_assets(tmp_path)
    assert inv.exists and inv.has_assets and inv.logos
    res = brand_input.resolve_brand(tmp_path)
    assert res.source == "draft" and res.needs_review  # a draft for review, never silently final
    assert res.draft_path is not None and res.draft_path.exists()
    (tmp_path / "brand" / "brand.yaml").write_text("name: demo\ncolors:\n  primary: '#112233'\n", encoding="utf-8")
    assert brand_input.resolve_brand(tmp_path).source == "profile"  # an existing Brand Profile wins over a draft


# ---- 4. neutral fallback ----------------------------------------------------------------------------------------
def test_04_neutral_fallback(tmp_path: Path):
    res = brand_input.resolve_brand(tmp_path)
    assert res.source == "neutral" and not res.needs_review
    dna = sdna.resolve_style(tmp_path, tmp_path / "review")
    assert dna.source == "neutral" and not sdna.needs_approval(dna)


# ---- 5. eligibility ---------------------------------------------------------------------------------------------
def test_05_eligibility_accepts_enumeration():
    res = eligibility.find_candidates(_transcript())
    assert res.best is not None
    assert 2 <= len(res.best.points) <= 4
    assert res.best.kind
    assert all(p.end > p.start for p in res.best.points)


# ---- 6. weak speech fails closed ---------------------------------------------------------------------------------
def test_06_weak_speech_fails_closed():
    res = eligibility.find_candidates(_transcript(SMALL_TALK))
    assert res.best is None and not res.candidates
    assert res.rejections


# ---- 6b. contrast_comparison ------------------------------------------------------------------------------------
def _best(segments):
    return eligibility.find_candidates(_transcript(segments))


def test_06b_contrast_arabic():
    res = _best([("الناس بتركز في الشكل لكن الجوهر هو اللي بيفرق", 2.0, 8.0)])
    assert res.best is not None and res.best.kind == "contrast_comparison"
    a, b = res.best.points
    assert "الشكل" in a.label and "الجوهر" in b.label
    res2 = _best([("ركز في الاول بس ركز في التاني كمان", 0.0, 5.0)])  # weak pivot, accepted only when parallel
    assert res2.best is not None and "parallel_structure" in res2.best.reasons


def test_06c_contrast_english():
    res = _best([("most teams chase volume but the winners focus on quality every single week", 1.0, 7.0)])
    assert res.best is not None and res.best.kind == "contrast_comparison"
    assert "volume" in res.best.points[0].label and "quality" in res.best.points[1].label


def test_06d_rhetorical_speech_fails_closed():
    res = _best([("يعني اه بس مش عارف بصراحة ايه رايك في الموضوع ده كله", 0.0, 6.0)])
    assert res.best is None


def test_06e_single_sided_claim_fails_closed():
    res = _best([("this approach works well for every team that tries it honestly", 0.0, 6.0)])
    assert res.best is None
    res = _best([("لكن", 0.0, 6.0)])
    assert res.best is None


def test_06f_contrast_too_short_fails_closed():
    res = _best([("الشكل الخارجي لكن الجوهر الداخلي.", 0.0, 2.0), ("وبعدين كلام تاني كتير هنا للتعبئة", 2.0, 8.0)])
    assert res.best is None
    assert any(r.code in {"too_short"} for r in res.rejections)


def test_06g_low_confidence_words_flagged_for_verification():
    tr = _transcript([("الناس بتركز في الشكل لكن الجوهر هو اللي بيفرق", 2.0, 8.0)])
    for seg in tr.segments:
        for w in seg.words:
            if w.word == "الجوهر":
                w.confidence = 0.2
            else:
                w.confidence = 0.95
    res = eligibility.find_candidates(tr)
    assert res.best is not None and res.best.needs_verification
    assert res.best.uncertain[0]["word"] == "الجوهر"
    assert "verify_low_confidence_words" in res.best.warnings


# ---- 6h. contrast plans a headline-less, un-numbered layered composition ---------------------------------------------
def test_06h_contrast_plan_is_layered_without_headline_or_numbers():
    from video_edit_agent.advanced import planner
    from video_edit_agent.advanced.brand_input import resolve_brand
    from video_edit_agent.advanced.renderers.hyperframes_renderer import _layers_composition

    res = _best([("ركز في الهوك اه بس ركز في بقية الفيديو عشان بعد كده هكمل", 18.0, 25.0)])
    cand = res.best
    assert cand is not None and cand.kind == "contrast_comparison"
    assert [p.label for p in cand.points] == ["الهوك", "بقية الفيديو"]  # shared verb + preposition stay off the label
    spec = planner.plan_shot(cand, dna=sdna.neutral_dna(), brand=resolve_brand(Path("nonexistent-project")), face=None,
                             src_size=(1080, 1920), renderer="hyperframes")
    assert spec.headline == "" and spec.style.icon_style == "none" and spec.extra["composition"] == "layers"
    page = _layers_composition(spec, [{"h": [1, 0], "b": [[1, 0, 1], [1, 0, 0]]}], None)
    assert "VS" not in page and 'class="n"' not in page and "letter-spacing:0" in page
    assert "الهوك" in page and "بقية<br>الفيديو" in page and 'data-composition-id="main"' in page


# ---- 7. reviewable treatment -------------------------------------------------------------------------------------
@requires_ffmpeg
def test_07_treatment_is_reviewable(world):
    store = lt.load_locks(world["review"])
    lock = store.get(world["tid"])
    assert lock is not None and lock.treatment_type == TREATMENT_TYPE == "advanced_explainer_shot"
    spec = lock.advanced
    assert spec.headline and 2 <= len(spec.beats) <= 4
    assert spec.provenance.reasons and len(spec.provenance.reasons) == 2  # why this moment / why this treatment
    assert spec.layout.side == "right"
    assert spec.layout.rect.x > spec.explainer.x  # speaker right, explainer left
    assert spec.window[1] > spec.window[0]
    assert lock.locked_from_preview and Path(lock.locked_preview_path).exists()
    assert lt.validate_lock(lock, total_duration=DURATION, frame_size=(FW, FH)) == []


# ---- 8. natural-language revision updates the layout ------------------------------------------------------------
@requires_ffmpeg
def test_08_nl_revision_updates_layout(world, tmp_path: Path):
    review = tmp_path / "review"
    review.mkdir()
    src = lt.load_locks(world["review"])
    lt.save_locks(review, src)
    before = lt.load_locks(review).get(world["tid"]).advanced
    w0, h0 = before.layout.rect.w, before.typography.headline_px
    draft = wf.revise(review, world["tid"], "خلي المتحدث أكبر")
    assert draft.advanced.layout.rect.w > w0
    draft = wf.revise(review, world["tid"], "كبر العنوان")
    assert draft.advanced.typography.headline_px > h0
    draft = wf.revise(review, world["tid"], "وسع مساحة الشرح")
    assert draft.advanced.explainer.w > 0 and draft.advanced.layout.rect.w <= w0 + 0.0001 + 0.06
    for req in ("خلي الحركة أهدى", "النقطة التانية تظهر أسرع", "رجعني fullscreen أسرع", "شيل الأيقونة"):
        assert parse_advanced_revision(req) is not None, req
    with pytest.raises(ValueError):
        wf.revise(review, world["tid"], "اعمل حاجه غريبه خالص")


# ---- 9. a revision invalidates the approval ----------------------------------------------------------------------
@requires_ffmpeg
def test_09_revision_invalidates_approval(world, tmp_path: Path):
    review = tmp_path / "review"
    review.mkdir()
    lt.save_locks(review, lt.load_locks(world["review"]))
    assert lt.load_locks(review).get(world["tid"]).approval_status == lt.APPROVED
    draft = wf.revise(review, world["tid"], "كبر العنوان")
    assert draft.approval_status == lt.PENDING
    store = lt.load_locks(review)
    assert world["tid"] not in [lk.treatment_id for lk in lt.locks_for_render(review)]
    assert not wf.preview_is_current(review, store.get(world["tid"]))  # the old preview shows the OLD recipe
    with pytest.raises(ValueError):
        wf.approve(review, world["tid"])  # a stale preview cannot be approved


# ---- 10. re-approval makes a new lock ----------------------------------------------------------------------------
@requires_ffmpeg
def test_10_reapproval_makes_new_lock(world, tmp_path: Path):
    import shutil

    review = tmp_path / "review"
    shutil.copytree(world["review"], review)
    old = lt.load_locks(review).get(world["tid"])
    # the sidecar/preview paths are absolute inside the lock; approve against the copy's own preview file
    wf.revise(review, world["tid"], "كبر العنوان")
    lock = lt.load_locks(review).get(world["tid"])
    wf.render_preview(review, lock, world["edl"])
    new = wf.approve(review, world["tid"])
    store = lt.load_locks(review)
    assert new.approval_status == lt.APPROVED and new.revision > old.revision
    assert any(h.revision == old.revision for h in store.history)
    assert new.advanced.typography.headline_px > lt.load_locks(world["review"]).get(world["tid"]).advanced.typography.headline_px


# ---- 11. the final renderer consumes the locked shot -------------------------------------------------------------
@requires_ffmpeg
def test_11_final_renderer_consumes_locked_shot(world, tmp_path: Path):
    locks = lt.locks_for_render(world["review"], total_duration=DURATION, frame_size=(FW, FH))
    shots = [lk for lk in locks if lk.treatment_type == TREATMENT_TYPE]
    assert len(shots) == 1
    overlays = pipeline._advanced_shot_overlays(shots, world["edl"], tmp_path)
    assert len(overlays) == 1
    ov = overlays[0]
    assert Path(ov.path).exists() and (ov.start, ov.end) == shots[0].advanced.window
    report = wf.verify_lock_replay(shots[0], final=Path(ov.path))
    assert report  # replaying the recipe reproduces the approved preview (else a fidelity error is raised)


# ---- 12. the renderer adapter is generic -------------------------------------------------------------------------
def test_12_renderer_adapter_is_generic():
    assert issubclass(registry.get("pillow").__class__, AdvancedShotRenderer)
    assert issubclass(HyperFramesRenderer, AdvancedShotRenderer)
    assert {"pillow", "hyperframes"} <= set(registry.names())

    @registry.register
    class _Dummy(AdvancedShotRenderer):
        name = "dummy_test_backend"

        def is_available(self) -> bool:
            return True

        def layer_frames(self, spec, workdir):
            yield np.zeros((spec.frame[1], spec.frame[0], 3), np.uint8)

    try:
        assert registry.select("dummy_test_backend").name == "dummy_test_backend"
    finally:
        registry._REGISTRY.pop("dummy_test_backend", None)


# ---- 13. HyperFrames is optional ---------------------------------------------------------------------------------
def test_13_hyperframes_optional(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("VEA_GSAP_PATH", str(tmp_path / "missing.js"))
    hf = HyperFramesRenderer()
    if not hf.is_available():
        assert registry.select("hyperframes").name == "pillow"  # falls back, never raises
    with pytest.raises(RendererUnavailable):
        monkeypatch.setattr(HyperFramesRenderer, "is_available", lambda self: False)
        registry.select("hyperframes", strict=True)  # replaying a locked backend never substitutes
    assert registry.select("hyperframes").name == "pillow"
    assert registry.select(None).name == "pillow"


# ---- 13b. HyperFrames composition contract + project-local runtime paths ------------------------------------------
def test_13b_hyperframes_contract_and_paths(world, monkeypatch, tmp_path: Path):
    from video_edit_agent.advanced.renderers import hyperframes_renderer as hfr

    spec = lt.load_locks(world["review"]).get(world["tid"]).advanced
    html = hfr._composition(spec, [{"h": [1.0, 0.0], "b": [[1.0, 0.0, 1]] * len(spec.beats)}], None)
    assert 'data-composition-id="main"' in html and 'window.__timelines["main"]' in html
    assert 'id="bg"' in html and "linear-gradient" in html  # opaque background is its own painted element
    gs = tmp_path / "gsap.min.js"
    gs.write_text("//", encoding="utf-8")
    monkeypatch.setenv("VEA_GSAP_PATH", str(gs))
    assert hfr._gsap_path() == gs
    monkeypatch.setenv("VEA_HF_CACHE", str(tmp_path / "cache"))
    assert hfr._npm_cache(tmp_path) == tmp_path / "cache"


# ---- 14. no refs still works -------------------------------------------------------------------------------------
@requires_ffmpeg
def test_14_no_refs_still_works(world):
    # the `world` project has no refs/ folder at all and still produced an approved shot (neutral style)
    assert not (world["root"] / "refs").exists()
    assert lt.load_locks(world["review"]).get(world["tid"]).approval_status == lt.APPROVED


# ---- 15. no brand still works ------------------------------------------------------------------------------------
@requires_ffmpeg
def test_15_no_brand_still_works(world):
    assert not (world["root"] / "brand").exists()
    spec = lt.load_locks(world["review"]).get(world["tid"]).advanced
    assert spec.style.accent.startswith("#") and spec.typography.headline_px > 0
    assert brand_input.resolve_brand(world["root"]).source == "neutral"


def test_15b_refs_require_style_approval_first(refs_project: Path, tmp_path: Path):
    video = _make_video(tmp_path / "v.mp4", 14.0)
    with pytest.raises(wf.StyleApprovalRequired):
        wf.propose(refs_project, refs_project / "review", _edl(video, 14.0), _transcript())


# ---- 16. the v0.2.3 normal path is unchanged ---------------------------------------------------------------------
def test_16_v023_path_unchanged():
    store = lt.LockStore()
    text = lt.serialize(store)
    assert "advanced" not in text
    headline = lt.LockedTreatment(treatment_id="h1", treatment_type=lt.TREATMENT_HEADLINE, text="x", start=1.0, end=2.0)
    assert "advanced" not in json.loads(lt.serialize(lt.LockStore(locks=[headline])))["locks"][0]
    assert lt.LOCKABLE_TREATMENTS[:2] == (lt.TREATMENT_HEADLINE, lt.TREATMENT_BEHIND)


# ---- 17. never overrides approved treatments ---------------------------------------------------------------------
@requires_ffmpeg
def test_17_never_overrides_approved_treatments(tmp_path: Path):
    video = _make_video(tmp_path / "v.mp4")
    review = tmp_path / "review"
    owner = lt.LockedTreatment(
        treatment_id="h_owner", treatment_type=lt.TREATMENT_HEADLINE, approval_status=lt.APPROVED, text="x",
        start=0.0, end=14.0,
    )
    lt.save_locks(review, lt.LockStore(locks=[owner]))
    with pytest.raises(wf.NoEligibleMoment):
        wf.propose(tmp_path, review, _edl(video), _transcript())
    after = lt.load_locks(review)
    assert [lk.treatment_id for lk in after.locks] == ["h_owner"] and after.get("h_owner").approval_status == lt.APPROVED


# ---- 18. Windows-safe export is valid ----------------------------------------------------------------------------
@requires_ffmpeg
def test_18_windows_safe_export_valid(world, tmp_path: Path):
    from video_edit_agent.render.export import PRESETS
    from video_edit_agent.render.export_validation import assert_export_compatible

    shot = lt.load_locks(world["review"]).get(world["tid"])
    clip = tmp_path / "shot.mp4"
    wf.render_shot_clip(shot.advanced, world["edl"], clip, tmp_path / "w", strict_renderer=True)
    out = tmp_path / "export.mp4"
    preset = dataclasses.replace(PRESETS["reel"], width=FW, height=FH, fps=24)
    cmd = ["ffmpeg", "-y", "-i", str(clip), "-vf", f"scale={FW}:{FH},format=yuv420p", "-c:v", "libx264", "-profile:v", "high",
           "-level", "4.1", "-tag:v", "avc1", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, capture_output=True, check=True, timeout=120)
    assert_export_compatible(out, preset)


# ---- 19. resume preserves the lock -------------------------------------------------------------------------------
@requires_ffmpeg
def test_19_resume_preserves_lock(world):
    first = lt.load_locks(world["review"])
    again = lt.load_locks(world["review"])  # a later session reads the same file
    a, b = first.get(world["tid"]), again.get(world["tid"])
    assert a.model_dump() == b.model_dump() and a.approval_status == lt.APPROVED
    assert wf.recipe_hash(a.advanced) == wf.recipe_hash(b.advanced)
    assert lt.serialize(first) == lt.serialize(again)
    # proposing again on the same stretch does not touch the approved lock
    with pytest.raises(wf.NoEligibleMoment):
        wf.propose(world["root"], world["review"], world["edl"], _transcript())
    assert lt.load_locks(world["review"]).get(world["tid"]).revision == a.revision


# ---- 20. no test/client assets in git ----------------------------------------------------------------------------
def test_20_no_test_or_client_assets_in_git():
    root = Path(__file__).resolve().parents[1]
    try:
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True, timeout=60).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    files = [f for f in out.splitlines() if f]
    media = (".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3", ".m4a")
    allowed = [f for f in files if f.lower().endswith(media) and not f.startswith(("examples/", "assets/sfx/"))]
    assert allowed == []
    assert not [f for f in files if f.split("/")[0] in {"refs", "brand", "scratch"}]
