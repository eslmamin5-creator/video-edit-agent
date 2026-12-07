"""Pass 2.3: art-direction guidance, practical subject isolation, script text provenance. Synthetic only."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from video_edit_agent import creative_motion as cm
from video_edit_agent.creative_motion import tools

GUIDANCE = Path(cm.__file__).parent / "guidance"
ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / ".claude" / "skills" / "adaptive-visual-creative-director"


def _all_guidance() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(GUIDANCE.glob("*.md")))


def _all_skill() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(SKILL_DIR.rglob("*.md")))


def test_guidance_has_subject_treatment_as_a_system():
    # WHAT/WHY art-direction system lives in the Creative Director skill; guidance/ delegates to it.
    skill = _all_skill().lower()
    assert "subject-treatment system" in skill
    assert "speaker alone" in skill
    assert "coherent" in skill
    guidance = _all_guidance()
    assert ".claude/skills/adaptive-visual-creative-director/SKILL.md" in guidance
    assert "subject treatment" in guidance.lower()


def test_reference_moves_are_tied_to_meaning_without_becoming_a_mapping():
    skill = _all_skill().lower()
    assert "signature moves" in skill
    assert "reference connection" in skill and "meaning" in skill
    assert "use | adapt | do not use" in skill
    # reasoning only: no code-facing style mapping or effect id in the skill or guidance
    ref_doc = (SKILL_DIR / "references" / "reference-analysis.md").read_text(encoding="utf-8").lower()
    assert "style=" not in ref_doc and "effect_id" not in ref_doc
    assert ".claude/skills/adaptive-visual-creative-director/SKILL.md" in (
        GUIDANCE / "03_brief_and_qa.md"
    ).read_text(encoding="utf-8")


def test_rests_rewards_color_roles_and_material_language_present_and_unquantified():
    skill = _all_skill().lower()
    assert "rests and rewards" in skill
    assert "no numeric quotas" in skill
    assert "colour-role system" in skill and "colour roles" in skill
    assert "material language" in skill and "motion life-cycle" in skill
    assert "do not force it" in " ".join(skill.split())
    # guidance/ references these as Creative Director outputs without re-teaching a second methodology
    g = _all_guidance().lower()
    assert "rests and rewards" in g and "colour roles" in g and "material" in g


def test_text_fit_qa_is_visual_and_not_a_scoring_engine():
    # Frame QA (HOW) remains owned by guidance/03_brief_and_qa.md.
    text = (GUIDANCE / "03_brief_and_qa.md").read_text(encoding="utf-8").lower()
    assert "text fit" in text and "accidentally clipped" in text
    assert "no tool scores this" in text


def test_guidance_contains_no_private_or_brand_specific_material():
    text = _all_guidance()
    for banned in ("Brand A", "video 3", "behind-subject", "Behind Subject"):
        assert banned not in text


def test_guidance_version_changes_with_content():
    assert cm.VERSION != "1.1.0"


# ---- script text provenance ----------------------------------------------------------------------------------


def _ws(tmp_path: Path) -> tuple[Path, Path]:
    cdir = tmp_path / "creative"
    ws = cdir / "workspace"
    (ws / "public").mkdir(parents=True)
    (ws / "public" / "transcript.json").write_text(
        json.dumps({"segments": [{"text": "يا جماعة"}]}), encoding="utf-8"
    )
    return cdir, ws


def test_user_supplied_script_is_approved_text_and_transcript_is_untouched(tmp_path):
    cdir, ws = _ws(tmp_path)
    tp = ws / "public" / "transcript.json"
    before = tp.read_bytes()
    assert "من السكريبت" not in tools._allowed_text(cdir, ws)
    (cdir / "script.txt").write_text("عنوان من السكريبت", encoding="utf-8")
    allowed = tools._allowed_text(cdir, ws)
    assert "من السكريبت" in allowed and "يا جماعة" in allowed
    assert tp.read_bytes() == before


def test_generated_arabic_is_still_flagged(tmp_path):
    cdir, ws = _ws(tmp_path)
    (cdir / "script.txt").write_text("عنوان من السكريبت", encoding="utf-8")
    assert "كلمة مولدة" not in tools._allowed_text(cdir, ws)


# ---- matte practicality --------------------------------------------------------------------------------------


def test_matte_size_follows_aspect_is_even_and_never_exceeds_canvas():
    assert tools._matte_size(2160, 3840, 1080) == (1080, 1920)
    assert tools._matte_size(2160, 3840, None) == (2160, 3840)
    assert tools._matte_size(2160, 3840, 4000) == (2160, 3840)
    w, h = tools._matte_size(1080, 1920, 541)
    assert w % 2 == 0 and h % 2 == 0 and w <= 541


def _matte_env(tmp_path, monkeypatch, calls):
    ws = tmp_path / "ws"
    (ws / "public").mkdir(parents=True)
    (ws / "public" / "meta.json").write_text(
        json.dumps({"fps": 24, "width": 2160, "height": 3840, "durationInFrames": 48}), encoding="utf-8"
    )
    clean = ws / "public" / "clean.mp4"
    clean.write_bytes(b"x")
    import video_edit_agent.subject.compositor as comp
    from video_edit_agent.core import media
    from video_edit_agent.subject import detect

    monkeypatch.setattr(detect, "is_available", lambda: True)

    def fake_cutout(src, start, end, cache, **kw):
        calls.append(kw["output_size"])
        p = tmp_path / "cut.mov"
        p.write_bytes(b"c")
        return p

    monkeypatch.setattr(comp, "render_subject_cutout", fake_cutout)

    class P:
        returncode = 0
        stderr = ""

    def fake_run(cmd, **kw):
        Path(cmd[-1]).write_bytes(b"webm")
        return P()

    monkeypatch.setattr(media, "run", fake_run)
    return ws, clean


def test_matte_defaults_to_practical_size_and_identical_requests_are_reused(tmp_path, monkeypatch):
    calls: list = []
    ws, clean = _matte_env(tmp_path, monkeypatch, calls)
    r1 = tools.make_matte(ws, clean, tmp_path / "cache", start=1.0, end=3.0, name="a")
    assert calls == [(1080, 1920)]
    r2 = tools.make_matte(ws, clean, tmp_path / "cache", start=1.0, end=3.0, name="a")
    assert calls == [(1080, 1920)], "an identical window and size must not be recomputed"
    assert r1.path == r2.path
    tools.make_matte(ws, clean, tmp_path / "cache", start=1.0, end=3.5, name="a")
    assert len(calls) == 2, "a different window is a different matte"
    tools.make_matte(ws, clean, tmp_path / "cache", start=1.0, end=3.5, name="a", width=None)
    assert calls[-1] == (2160, 3840), "full canvas resolution stays available"


def test_no_new_scene_or_effect_schema_was_added():
    names = {n.lower() for n in dir(tools)}
    assert not {n for n in names if "scene_schema" in n or "effect" in n or "score" in n}
    with pytest.raises(AttributeError):
        tools.EffectCatalog  # noqa: B018
