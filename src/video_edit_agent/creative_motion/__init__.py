"""Product-owned creative motion guidance and the thin direct-Remotion workspace tools.

The guidance (`guidance/*.md`) is original text shipped as package data; the model reads it and does the
creative thinking. The Python here only stages inputs, runs Remotion, extracts frames and checks technical
validity. There is deliberately no style/effect/scene schema in this package.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

# Bump when guidance or the starter template changes materially; each workspace records the version that wrote it.
VERSION = "1.3.0"
PRIORITY_ORDER = ("user direction", "content meaning", "reference grammar", "brand identity")


def package_dir() -> Path:
    return Path(__file__).resolve().parent


def guidance_dir() -> Path:
    return package_dir() / "guidance"


def template_dir() -> Path:
    return package_dir() / "template"


def guidance_files() -> list[Path]:
    return sorted(p for p in guidance_dir().glob("*.md") if p.is_file())


def guidance_digest() -> str:
    h = hashlib.sha256(VERSION.encode())
    for p in guidance_files():
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def manifest() -> dict:
    return {
        "creative_motion_version": VERSION,
        "guidance_digest": guidance_digest(),
        "guidance": [p.name for p in guidance_files()],
    }


from video_edit_agent.creative_motion.arabic_typography import (
    BehindSubjectTextLayout,
    apply_behind_subject_kashida,
    behind_subject_typography_layout,
)
from video_edit_agent.creative_motion.production_brief import (
    compile_production_brief,
    load_production_brief,
    render_production_brief_markdown,
    save_production_brief,
    validate_production_brief,
)
from video_edit_agent.creative_motion.reference_analysis import (
    load_reference_analysis,
    prepare_reference_analysis,
    save_reference_analysis,
    validate_reference_analysis,
)

__all__ = [
    "PRIORITY_ORDER",
    "VERSION",
    "BehindSubjectTextLayout",
    "apply_behind_subject_kashida",
    "behind_subject_typography_layout",
    "compile_production_brief",
    "guidance_files",
    "load_production_brief",
    "load_reference_analysis",
    "manifest",
    "package_dir",
    "prepare_reference_analysis",
    "render_production_brief_markdown",
    "save_production_brief",
    "save_reference_analysis",
    "template_dir",
    "validate_production_brief",
    "validate_reference_analysis",
]
