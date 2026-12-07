"""Immutable, content-addressed storage of generated scene sources and their assets.

Layout under `<review_dir>/creative/store/`:

    sources/<sha256>.html     the scene source, named by the hash of its (LF-normalised) text
    assets/<sha256>           each supplied asset, named by its bytes' hash

Nothing is ever overwritten with different content (same name == same bytes), so an approved scene's source cannot
drift. Reads verify the hash; a missing or altered artifact raises a `LockedTreatmentFidelityError` subclass instead
of being regenerated.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from video_edit_agent.creative.models import (
    AssetRef,
    DynamicCreativeScene,
    sha256_bytes,
    sha256_text,
)
from video_edit_agent.review.locked_treatments import LockedTreatmentFidelityError

STORE_DIRNAME = Path("creative") / "store"


class LockedSceneMissing(LockedTreatmentFidelityError):
    """A persisted source or asset of an approved scene is gone. It is NEVER regenerated."""


class LockedSceneMismatch(LockedTreatmentFidelityError):
    """A persisted source or asset no longer matches its recorded hash."""


def _safe_name(name: str) -> bool:
    p = Path(name.replace("\\", "/"))
    return bool(name) and not p.is_absolute() and ".." not in p.parts and ":" not in name


class SceneStore:
    def __init__(self, review_dir: Path | str):
        self.root = Path(review_dir) / STORE_DIRNAME

    # ---- writes (idempotent) ---------------------------------------------------------------------------------

    def put_source(self, text: str) -> str:
        sha = sha256_text(text)
        path = self.root / "sources" / f"{sha}.html"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))
        return sha

    def put_asset(self, data: bytes) -> str:
        sha = sha256_bytes(data)
        path = self.root / "assets" / sha
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return sha

    # ---- verified reads --------------------------------------------------------------------------------------

    def get_source(self, sha: str, treatment_id: str = "scene") -> str:
        path = self.root / "sources" / f"{sha}.html"
        if not sha or not path.exists():
            raise LockedSceneMissing(treatment_id, [f"persisted scene source {sha[:12] or '<none>'} is missing (it is never regenerated)"])
        text = path.read_bytes().decode("utf-8")
        if sha256_text(text) != sha:
            raise LockedSceneMismatch(treatment_id, [f"persisted scene source {sha[:12]} no longer matches its hash"])
        return text

    def get_asset(self, ref: AssetRef, treatment_id: str = "scene") -> bytes:
        path = self.root / "assets" / ref.sha256
        if not ref.sha256 or not path.exists():
            raise LockedSceneMissing(treatment_id, [f"persisted asset {ref.path!r} ({ref.sha256[:12] or '<no hash>'}) is missing"])
        data = path.read_bytes()
        if sha256_bytes(data) != ref.sha256:
            raise LockedSceneMismatch(treatment_id, [f"persisted asset {ref.path!r} no longer matches its hash"])
        return data

    def verify(self, scene: DynamicCreativeScene, treatment_id: str | None = None) -> None:
        """Every artifact of the scene exists and matches its hash (raises otherwise). Reads only."""
        tid = treatment_id or scene.scene_id
        self.get_source(scene.source_sha256, tid)
        for ref in scene.asset_manifest:
            self.get_asset(ref, tid)

    def materialize(self, scene: DynamicCreativeScene, dest: Path, treatment_id: str | None = None) -> Path:
        """Writes the verified source + assets into `dest` (a render work directory) and returns the entry file."""
        tid = treatment_id or scene.scene_id
        text = self.get_source(scene.source_sha256, tid)
        dest = Path(dest)
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        entry = dest / scene.source_entry
        entry.write_bytes(text.encode("utf-8"))
        for ref in scene.asset_manifest:
            if not _safe_name(ref.path):
                raise LockedSceneMismatch(tid, [f"asset path {ref.path!r} is not a safe relative name"])
            target = dest / ref.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.get_asset(ref, tid))
        return entry


__all__ = ["STORE_DIRNAME", "LockedSceneMismatch", "LockedSceneMissing", "SceneStore"]
