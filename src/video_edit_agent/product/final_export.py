"""Final export: validate the approved render, then place it as the project's one clearly named final MP4.

Rules: the original is never a destination; an earlier final is archived (never overwritten); full-review
revisions stay where they are; a render that is not playable, has no video stream, silently lost its audio or has
the wrong duration is refused BEFORE the approval is recorded. No social publishing happens here.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

FINAL_NAME = "final.mp4"
FINAL_RECORD = "final.json"
FINAL_HISTORY = "final_history"


@dataclass
class Validation:
    ok: bool
    duration_s: float | None = None
    has_video: bool = False
    has_audio: bool = False
    problems: list[str] = field(default_factory=list)


def validate_render(
    path: Path, *, expected_duration: float | None = None, expect_audio: bool = True, tolerance_s: float = 0.5,
) -> Validation:
    """Playable video stream, audio when expected, duration close to what was reviewed."""
    from video_edit_agent.core.media import MediaError, probe

    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return Validation(False, problems=[f"{p.name} does not exist or is empty"])
    try:
        info = probe(p)
    except (MediaError, OSError, ValueError, KeyError) as exc:
        return Validation(False, problems=[f"{p.name} is not a playable video ({exc})"])
    v = Validation(True, duration_s=round(info.duration, 2), has_video=True, has_audio=bool(info.has_audio))
    if not info.duration or info.duration <= 0:
        v.problems.append("the video has no duration")
    if info.width <= 0 or info.height <= 0:
        v.problems.append("the video stream has no picture size")
    if expect_audio and not info.has_audio:
        v.problems.append("the audio is missing")
    if expected_duration and abs(info.duration - expected_duration) > max(tolerance_s, expected_duration * 0.05):
        v.problems.append(f"duration {info.duration:.1f}s differs from the reviewed {expected_duration:.1f}s")
    v.ok = not v.problems
    return v


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def record_path(edit_dir: Path) -> Path:
    return Path(edit_dir) / FINAL_RECORD


def load_final(edit_dir: Path) -> dict | None:
    try:
        data = json.loads(record_path(edit_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("file") else None


def export_final(
    edit_dir: Path, rendered: Path, *, original: Path | None = None, review_version: int | None = None,
    expected_duration: float | None = None, expect_audio: bool = True,
) -> dict:
    """Copies the validated render to `<edit>/final.mp4` and writes `<edit>/final.json`. Raises ValueError with the
    reasons when the render does not validate; nothing is written then."""
    edit = Path(edit_dir)
    rendered = Path(rendered)
    dest = edit / FINAL_NAME
    if original is not None and dest.resolve() == Path(original).resolve():
        raise ValueError("refusing to overwrite the original video")
    val = validate_render(rendered, expected_duration=expected_duration, expect_audio=expect_audio)
    if not val.ok:
        raise ValueError("; ".join(val.problems))
    digest = _sha256(rendered)
    edit.mkdir(parents=True, exist_ok=True)
    if dest.exists() and _sha256(dest) != digest:
        hist = edit / FINAL_HISTORY
        hist.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        shutil.move(str(dest), str(hist / f"final_{stamp}.mp4"))
    if not dest.exists():
        shutil.copy2(rendered, dest)
    rec = {
        "file": FINAL_NAME, "sha256": digest, "duration_s": val.duration_s, "has_audio": val.has_audio,
        "review_version": review_version, "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "from": rendered.name, "validated": True,
    }
    record_path(edit).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


__all__ = ["FINAL_NAME", "Validation", "export_final", "load_final", "record_path", "validate_render"]
