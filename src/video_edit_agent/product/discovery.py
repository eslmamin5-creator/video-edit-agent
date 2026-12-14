"""Project discovery: look at a folder (or a video), say what is in it, never move or change anything.

Roles are decided by location and file kind only (no rigid layout is required). Previous output and generated
folders are excluded, and anything that cannot be decided is reported as an ambiguity instead of guessed.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
FONT_EXTS = {".ttf", ".otf", ".woff", ".woff2"}
DOC_EXTS = {".pdf", ".docx", ".doc"}
TEXT_EXTS = {".txt", ".md"}
REF_DIRS = {"refs", "references", "reference", "ريفرنس", "مراجع"}
BRAND_DIRS = {"brand", "branding", "assets", "logo", "logos", "fonts", "هوية"}
AUDIO_DIRS = {"sfx", "audio", "sound effect", "sound effects", "sound_effects", "music", "bgm"}
# Folders the agent (or tools) produced or that are never project material.
GENERATED_DIRS = {
    "edit", "output", "outputs", "export", "exports", "render", "renders", "cache", "node_modules", ".git",
    ".runtime", "__pycache__", ".venv", "venv", "review", "previews", "tmp", "temp",
}
_GENERATED_NAME = re.compile(r"(_edited|_final|_review|_preview|_export|_render|\.edited|^final|^preview)", re.IGNORECASE)
_SCRIPT_NAME = re.compile(r"script|سكربت|سكريبت|نص|scenario|copy|vo\b|voiceover", re.IGNORECASE)
_LOGO_NAME = re.compile(r"logo|لوجو|شعار|mark|brand", re.IGNORECASE)
_GUIDE_NAME = re.compile(r"guide|brand.?book|style|دليل|هوية|identity|guidelines", re.IGNORECASE)
_MAX_FILES = 4000


@dataclass
class Ambiguity:
    kind: str  # "multiple-sources" | "no-source" | "multiple-scripts" | "root-videos-vs-refs"
    candidates: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class ProjectInventory:
    folder: str
    sources: list[str] = field(default_factory=list)       # candidate source videos
    source: str | None = None                              # the unambiguous one (else None)
    references: list[str] = field(default_factory=list)
    logos: list[str] = field(default_factory=list)
    fonts: list[str] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    guides: list[str] = field(default_factory=list)        # PDF/DOCX brand or style guides
    audio: list[str] = field(default_factory=list)         # user SFX, music, and audio library files
    other_images: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)      # generated folders / earlier outputs that were skipped
    ambiguities: list[Ambiguity] = field(default_factory=list)
    has_edit_state: bool = False

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def needs_choice(self) -> bool:
        return self.source is None


def _rel(p: Path, root: Path) -> str:
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return str(p)


def _walk(root: Path, max_depth: int = 3):
    """Yields (path, parent_dir_names) for files, skipping generated dirs, bounded in depth and count."""
    count = 0
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        d, depth = stack.pop()
        try:
            entries = sorted(d.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for p in entries:
            if p.name.startswith("."):
                continue
            if p.is_dir():
                if depth + 1 <= max_depth and p.name.lower() not in GENERATED_DIRS:
                    stack.append((p, depth + 1))
                continue
            count += 1
            if count > _MAX_FILES:
                return
            yield p


def discover_project(target: Path | str) -> ProjectInventory:
    """Inventory of a project folder, or of the folder a video lives in. Read-only."""
    t = Path(target).expanduser()
    chosen = t if t.is_file() and t.suffix.lower() in VIDEO_EXTS else None
    root = t.parent if t.is_file() else t
    inv = ProjectInventory(folder=str(root))
    if not root.is_dir():
        return inv
    inv.has_edit_state = (root / "edit").is_dir() and any((root / "edit").iterdir())
    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if child.is_dir() and child.name.lower() in GENERATED_DIRS and child.name.lower() != "edit":
            inv.excluded.append(child.name + "/")
    if inv.has_edit_state:
        inv.excluded.append("edit/")

    root_videos: list[Path] = []
    for p in _walk(root):
        ext = p.suffix.lower()
        rel = _rel(p, root)
        parts = [x.lower() for x in p.relative_to(root).parts[:-1]]
        in_refs = any(x in REF_DIRS for x in parts)
        in_brand = any(x in BRAND_DIRS for x in parts)
        if ext in VIDEO_EXTS:
            if in_refs:
                inv.references.append(rel)
            elif _GENERATED_NAME.search(p.stem):
                inv.excluded.append(rel)
            elif not parts:
                root_videos.append(p)
            elif not in_brand:
                inv.excluded.append(rel)  # nested video outside refs/brand: not guessed to be the source
        elif ext in AUDIO_EXTS:
            inv.audio.append(rel)
        elif ext in IMAGE_EXTS:
            if in_refs:
                inv.references.append(rel)
            elif in_brand or _LOGO_NAME.search(p.stem):
                inv.logos.append(rel)
            else:
                inv.other_images.append(rel)
        elif ext in FONT_EXTS:
            inv.fonts.append(rel)
        elif ext == ".svg":
            inv.logos.append(rel)
        elif ext in DOC_EXTS:
            (inv.guides if (in_brand or _GUIDE_NAME.search(p.stem)) and not _SCRIPT_NAME.search(p.stem)
             else inv.scripts).append(rel)
        elif ext in TEXT_EXTS and (_SCRIPT_NAME.search(p.stem) or not parts):
            inv.scripts.append(rel)

    inv.sources = [_rel(p, root) for p in root_videos]
    if chosen is not None:
        inv.source = _rel(chosen, root)
        if inv.source not in inv.sources:
            inv.sources.append(inv.source)
    elif len(root_videos) == 1:
        inv.source = _rel(root_videos[0], root)
    elif not root_videos:
        inv.ambiguities.append(Ambiguity("no-source", [], "No source video was found in this folder."))
    else:
        inv.ambiguities.append(Ambiguity(
            "multiple-sources", list(inv.sources),
            "More than one video could be the one to edit; say which one (nothing was guessed).",
        ))
    if len(inv.scripts) > 1:
        inv.ambiguities.append(Ambiguity(
            "multiple-scripts", list(inv.scripts), "More than one document could be the script.",
        ))
    return inv


__all__ = ["Ambiguity", "ProjectInventory", "discover_project"]
