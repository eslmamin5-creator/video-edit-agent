"""A thin registry of the moments the model chose to design.

Fields are bookkeeping only: id, start, end, concept, why, status, preview, screenshots and the source hash the
preview was made from. There is deliberately no visual-effect, style or composition field: what a moment looks
like is the TSX, not data. The registry exists for preview, approval, revision and stale detection.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

FILENAME = "moments.json"
# Plain bookkeeping keys a moment may carry; anything else the model writes is preserved untouched.
CORE_KEYS = ("id", "start", "end", "concept", "why", "status", "preview", "screenshots", "source_hash")


def registry_path(creative_dir: Path) -> Path:
    return Path(creative_dir) / FILENAME


def load(creative_dir: Path) -> dict:
    p = registry_path(creative_dir)
    if not p.is_file():
        return {"version": 1, "moments": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": 1, "moments": []}
    if isinstance(data, list):  # a bare list is fine too
        data = {"version": 1, "moments": data}
    data.setdefault("version", 1)
    data.setdefault("moments", [])
    return data


def save(creative_dir: Path, data: dict) -> None:
    p = registry_path(creative_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def find(data: dict, moment_id: str) -> dict | None:
    return next((m for m in data["moments"] if str(m.get("id")) == str(moment_id)), None)


def source_hash(workspace: Path, clean_sha: str, files: list[str] | None = None) -> str:
    """Hash of everything a preview depends on: the clean video and the TSX sources (all of `src/`, or just
    the listed workspace-relative files)."""
    ws = Path(workspace)
    h = hashlib.sha256(clean_sha.encode())
    paths = [ws / f for f in files] if files else sorted((ws / "src").rglob("*")) if (ws / "src").is_dir() else []
    for p in sorted(paths):
        if p.is_file():
            h.update(p.relative_to(ws).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def is_stale(moment: dict, current_hash: str) -> bool:
    """A preview is stale when it was made from different sources than the workspace has now (or is missing)."""
    if not moment.get("preview"):
        return False  # nothing was rendered yet, so there is nothing to be stale
    return moment.get("source_hash") != current_hash


def record_preview(
    creative_dir: Path, moment_id: str, *, preview: str, screenshots: list[str], current_hash: str,
) -> dict:
    data = load(creative_dir)
    m = find(data, moment_id)
    if m is None:
        raise KeyError(f"unknown moment id: {moment_id}")
    m["preview"], m["screenshots"], m["source_hash"] = preview, screenshots, current_hash
    m["status"] = "previewed"
    save(creative_dir, data)
    return m


__all__ = [
    "CORE_KEYS", "FILENAME", "find", "is_stale", "load", "record_preview", "registry_path",
    "save", "source_hash",
]
