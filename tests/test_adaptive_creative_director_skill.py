"""Lightweight structural checks for the Adaptive Visual Creative Director skill.

These verify that the product-owned skill exists, encodes its non-negotiable
principles, stays free of project-specific terms, introduces no code-facing
taxonomy, and that routing loads it before Remotion only for creative intent.
They do not (and cannot) test creativity.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / ".claude" / "skills" / "adaptive-visual-creative-director"
REFS = SKILL_DIR / "references"
REF_FILES = [
    "creative-method.md",
    "reference-analysis.md",
    "visual-vocabulary.md",
    "taste-and-quality.md",
    "asset-planning.md",
    "sound-and-rhythm.md",
    "treatment-output.md",
]


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _all_skill_text() -> str:
    return "\n".join(_read(p) for p in SKILL_DIR.rglob("*.md"))


def test_skill_and_references_exist():
    assert (SKILL_DIR / "SKILL.md").is_file()
    for name in REF_FILES:
        assert (REFS / name).is_file(), name
    assert "version: 1.0.0" in _read(SKILL_DIR / "SKILL.md")


def test_north_star_near_top():
    text = _read(SKILL_DIR / "SKILL.md")
    assert "## North Star" in text
    assert "Create the strongest version of the video inside the visual world" in text
    assert "Know many visual languages." in text
    assert "Prefer none of them." in text
    assert text.index("## North Star") < text.index("## Core principles")


def test_reference_use_adapt_do_not_use():
    text = _read(REFS / "reference-analysis.md")
    for token in ("USE", "ADAPT", "DO NOT USE", "Contradiction audit"):
        assert token in text


def test_caption_decision_is_explicit():
    text = _read(REFS / "treatment-output.md")
    assert "## Caption Decision" in text
    assert "INCLUDE / EXCLUDE / ASK_USER" in text
    assert "ASK USER" not in _all_skill_text()


def test_medium_before_technique():
    skill = _read(SKILL_DIR / "SKILL.md")
    method = _read(REFS / "creative-method.md")
    assert "Visual medium before technique" in skill
    assert method.index("VISUAL MEDIUM") < method.index("TECHNIQUE")


def test_3d_available_not_preferred():
    vocab = _read(REFS / "visual-vocabulary.md")
    assert "Full 3D" in vocab
    assert "capability, NOT a default sign of quality" in vocab
    assert "capability, not a default sign of quality" in _read(SKILL_DIR / "SKILL.md")


def test_collage_available_not_preferred():
    vocab = _read(REFS / "visual-vocabulary.md")
    assert "Collage / cutout" in vocab
    assert "NO permission to use collage on the next project" in vocab


def test_stronger_idea_gate():
    text = _read(SKILL_DIR / "SKILL.md")
    assert "Stronger-Idea Gate" in text
    assert "Feasibility is NOT first" in text


def test_model_qa_is_not_user_approval():
    text = _read(SKILL_DIR / "SKILL.md")
    assert "Model QA is not user approval" in text
    assert "Only the actual user can approve" in text


def test_no_project_specific_terms():
    text = _all_skill_text().lower()
    assert not re.search(r"\bbrand a\b|\bvideo ?[34]\b", text)


def test_no_style_enum_or_schema_introduced():
    # No code-facing taxonomy inside the skill...
    assert not re.search(r"\bstyle\s*=\s*\w+", _all_skill_text(), re.IGNORECASE)
    # ...and no new Python creative-schema module in the package.
    src = ROOT / "src" / "video_edit_agent"
    offenders = [
        p.name
        for p in src.rglob("*.py")
        if re.search(r"adaptive_visual|visual_style|creative_treatment", p.name)
    ]
    assert offenders == []


def test_creative_routing_loads_skill_before_remotion():
    text = _read(ROOT / "agent" / "core_instructions.md")
    section = text[text.index("## Creative-intent routing") :]
    section = section[: section.index("\n## ", 5)]
    assert ".claude/skills/adaptive-visual-creative-director/" in section
    assert section.index("Creative Director") < section.index("Remotion")
    assert section.index("**first**") < section.index("Only then use the Motion Graphics")


def test_surgical_routing_does_not_load_it():
    text = _read(ROOT / "agent" / "core_instructions.md")
    assert "Surgical edits never invoke the Creative Director" in text
    assert "قص اول 5 ثواني" in text
    assert "Do NOT run for surgical edits" in _read(SKILL_DIR / "SKILL.md")


def test_existing_review_and_approval_architecture_untouched_by_routing():
    text = _read(ROOT / "agent" / "core_instructions.md")
    section = text[text.index("## Creative-intent routing") :]
    section = section[: section.index("\n## ", 5)]
    assert "only the user approves" in section
    assert "Remotion Studio review" in section
    assert "existing" in section and "approval gates" in section
