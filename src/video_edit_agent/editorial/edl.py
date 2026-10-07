"""EDL persistence + validation (spec section 12)."""
from __future__ import annotations

import json
from pathlib import Path

from video_edit_agent.core.schemas import EDL
from video_edit_agent.core.stable_paths import persist_path, resolve_persisted


class EDLValidationError(RuntimeError):
    pass


def validate(edl: EDL) -> None:
    if not edl.clips:
        raise EDLValidationError("EDL has no clips")
    for i, c in enumerate(edl.clips):
        if c.source_out <= c.source_in:
            raise EDLValidationError(f"clip {i}: source_out <= source_in")
        if c.timeline_out <= c.timeline_in:
            raise EDLValidationError(f"clip {i}: timeline_out <= timeline_in")
        if not Path(c.source_file).exists():
            raise EDLValidationError(f"clip {i}: source file missing: {c.source_file}")


def save(edl: EDL, path: Path) -> None:
    """Writes the EDL with every source path stable: project-relative (to the folder holding `edit/`) when the media
    lives there, else a normalized absolute path -- never relative to the current directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = edl.model_dump(mode="json")
    base = Path(path).parent.parent
    for clip in data.get("clips", []):
        clip["source_file"] = persist_path(clip["source_file"], base)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def rebase_sources(data: dict, edl_path: Path) -> dict:
    """Anchors the stored source paths of a loaded EDL document at the project, not at the current directory."""
    base = Path(edl_path).parent.parent
    for clip in data.get("clips", []):
        clip["source_file"] = str(resolve_persisted(clip["source_file"], base))
    return data


def load(path: Path) -> EDL:
    return EDL.model_validate(rebase_sources(json.loads(path.read_text(encoding="utf-8")), path))
