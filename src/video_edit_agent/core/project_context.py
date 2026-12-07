"""Project-root-aware resolution of references and brand.

One place decides where a project's reference material and brand live, so the
editor, the Creative Director and the advanced workflow never disagree and none
of them assumes a fixed folder layout beside the source video.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from video_edit_agent.advanced.refs import REFS_DIRNAMES, RefsInventory, discover_refs
from video_edit_agent.brand.loader import BrandSource, resolve_brand_source
from video_edit_agent.brand.schema import Brand

_MARKER_DIRS = (*REFS_DIRNAMES, "brand")
_MAX_ASCENT = 3


def find_project_root(source: Path | str, explicit: Path | str | None = None) -> Path:
    """The project root for a source video.

    An explicit project path wins. Otherwise walk up from the video's folder
    (a few levels) to the nearest folder that carries `references/`, `refs/` or
    `brand/`; with none found the video's own folder is the root."""
    if explicit:
        return Path(os.path.abspath(explicit))
    src = Path(os.path.abspath(source))  # absolute, so the walk up never depends on how the path was typed
    start = src if src.is_dir() else src.parent
    for i, candidate in enumerate([start, *start.parents]):
        if i > _MAX_ASCENT:
            break
        if any((candidate / m).is_dir() for m in _MARKER_DIRS):
            return candidate
    return start


@dataclass
class ProjectContext:
    project_root: Path
    refs: RefsInventory
    brand: Brand
    brand_source: BrandSource
    notes: list[str] = field(default_factory=list)

    @property
    def refs_files(self) -> list[Path]:
        return self.refs.all_files


def resolve_project_context(
    source: Path | str,
    *,
    project_root: Path | str | None = None,
    refs_path: Path | str | list | None = None,
    brand_path: Path | str | None = None,
    brand_name: str | None = None,
    state_dir: Path | str | None = None,
    cache_dir: Path | str | None = None,
    brand_resolver=None,
) -> ProjectContext:
    root = find_project_root(source, project_root)
    refs = discover_refs(root, refs_path)
    if state_dir is None:
        from video_edit_agent.core.project import ProjectPaths

        paths = ProjectPaths.for_source(Path(source))
        state_dir, cache_dir = paths.edit_dir, cache_dir or paths.cache_dir
    brand_source = resolve_brand_source(
        brand_name, brand_path=brand_path, project_root=root,
        state_dir=state_dir, cache_dir=cache_dir, resolver=brand_resolver,
    )
    notes = [f"project root: {root.name}", f"brand source: {brand_source.source}", *brand_source.notes]
    if not refs.empty:
        notes.append(f"{len(refs.all_files)} reference file(s) from {len(refs.folders)} folder(s)")
    return ProjectContext(project_root=root, refs=refs, brand=brand_source.brand, brand_source=brand_source, notes=notes)
