"""Discovery of the optional project-level `refs/` and `brand/` folders.

Both folders are optional and live next to the source video (`ProjectPaths.root`). Discovery never raises on a
missing folder: an absent folder is simply an empty inventory.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

REFS_DIRNAME = "refs"
REFS_DIRNAMES = ("references", "refs")  # both project-local spellings are honoured
BRAND_DIRNAME = "brand"

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".m4v")
GIF_EXTS = (".gif",)
FONT_EXTS = (".ttf", ".otf")
LOGO_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".svg")
DOC_EXTS = (".pdf",)


@dataclass
class RefsInventory:
    folder: Path
    folders: list[Path] = field(default_factory=list)  # every folder the references were read from
    images: list[Path] = field(default_factory=list)
    videos: list[Path] = field(default_factory=list)
    gifs: list[Path] = field(default_factory=list)
    ignored: list[Path] = field(default_factory=list)

    @property
    def exists(self) -> bool:
        return self.folder.is_dir()

    @property
    def all_files(self) -> list[Path]:
        return [*self.images, *self.videos, *self.gifs]

    @property
    def empty(self) -> bool:
        return not self.all_files

    def fingerprint(self) -> str:
        """Content-derived id: the same reference set always yields the same StyleDNA id."""
        h = hashlib.sha256()
        for p in sorted(self.all_files, key=lambda q: q.name.lower()):
            h.update(p.name.lower().encode("utf-8"))
            try:
                h.update(hashlib.sha256(p.read_bytes()).digest())
            except OSError:
                h.update(b"?")
        return h.hexdigest()[:16]


def _sort_into(inv: RefsInventory, p: Path) -> None:
    ext = p.suffix.lower()
    if ext in IMAGE_EXTS:
        inv.images.append(p)
    elif ext in VIDEO_EXTS:
        inv.videos.append(p)
    elif ext in GIF_EXTS:
        inv.gifs.append(p)
    else:
        inv.ignored.append(p)


def discover_refs(project_root: Path | str, explicit: Path | str | list | tuple | None = None) -> RefsInventory:
    """Reference inventory for a project.

    Sources, merged in this order: an explicitly supplied path (a folder or a
    single file; may be a list), then `<project_root>/references/`, then
    `<project_root>/refs/`. Missing folders are an empty inventory, never an
    error. The same file is never counted twice."""
    root = Path(project_root)
    explicit_items = [] if explicit is None else (list(explicit) if isinstance(explicit, (list, tuple)) else [explicit])
    folders: list[Path] = []
    files: list[Path] = []
    for item in explicit_items:
        p = Path(item)
        if p.is_dir():
            folders.append(p)
        elif p.is_file():
            files.append(p)
    for name in REFS_DIRNAMES:
        d = root / name
        if d.is_dir():
            folders.append(d)

    inv = RefsInventory(folder=folders[0] if folders else root / REFS_DIRNAME, folders=folders)
    seen: set[Path] = set()

    def add(p: Path) -> None:
        if not p.is_file() or p.name.startswith("."):
            return
        key = p.resolve()
        if key in seen:
            return
        seen.add(key)
        _sort_into(inv, p)

    for f in files:
        add(f)
    for d in folders:
        for p in sorted(d.iterdir(), key=lambda q: q.name.lower()):
            add(p)
    return inv


@dataclass
class BrandInventory:
    folder: Path
    logos: list[Path] = field(default_factory=list)
    fonts: list[Path] = field(default_factory=list)
    guides: list[Path] = field(default_factory=list)
    color_refs: list[Path] = field(default_factory=list)
    profile_yaml: Path | None = None
    ignored: list[Path] = field(default_factory=list)

    @property
    def exists(self) -> bool:
        return self.folder.is_dir()

    @property
    def has_assets(self) -> bool:
        return bool(self.logos or self.fonts or self.guides or self.color_refs)


def discover_brand_assets(project_root: Path | str) -> BrandInventory:
    folder = Path(project_root) / BRAND_DIRNAME
    inv = BrandInventory(folder=folder)
    if not folder.is_dir():
        return inv
    for p in sorted(folder.rglob("*"), key=lambda q: str(q).lower()):
        if not p.is_file() or p.name.startswith("."):
            continue
        ext, name = p.suffix.lower(), p.name.lower()
        if name == "brand.yaml":
            inv.profile_yaml = p
        elif name.endswith(".draft.yaml"):
            inv.ignored.append(p)  # a previously derived draft is never mistaken for an approved profile
        elif ext in FONT_EXTS:
            inv.fonts.append(p)
        elif ext in DOC_EXTS:
            inv.guides.append(p)
        elif ext in LOGO_EXTS and "logo" in name:
            inv.logos.append(p)
        elif ext in IMAGE_EXTS:
            inv.color_refs.append(p)
        else:
            inv.ignored.append(p)
    return inv


# --- loose project-root assets ---------------------------------------------------------------------------------
# A simple project folder is just files side by side: the source video, a few reference clips or pictures, a logo, a
# palette image, fonts, a brand-guide PDF, a script. Nothing here needs a `refs/` or `brand/` folder or a filename
# convention beyond generic words ("logo", "palette"). Only the TOP LEVEL of a folder is read, never its
# sub-folders, so generated output (`edit/`, renders, exports, caches) is never mistaken for a reference.

GENERATED_DIRNAMES = frozenset({
    "edit", "output", "outputs", "export", "exports", "render", "renders", "cache", "tmp", "temp", "node_modules",
    "build", "dist", "__pycache__",
})
SCRIPT_EXTS = (".txt", ".md", ".docx", ".rtf")
_PALETTE_WORDS = ("palette", "colors", "colours", "colour", "swatch", "ألوان", "الوان")
_LOGO_WORDS = ("logo", "wordmark", "brandmark", "monogram", "emblem", "شعار", "لوجو")


@dataclass
class RootAssets:
    """What was found loose in a project folder, by role. Paths are local (read-only use); persist names only."""
    folder: Path
    reference_videos: list[Path] = field(default_factory=list)
    reference_images: list[Path] = field(default_factory=list)
    reference_gifs: list[Path] = field(default_factory=list)
    logos: list[Path] = field(default_factory=list)
    palettes: list[Path] = field(default_factory=list)
    fonts: list[Path] = field(default_factory=list)
    guides: list[Path] = field(default_factory=list)
    scripts: list[Path] = field(default_factory=list)
    ignored: list[Path] = field(default_factory=list)

    @property
    def references(self) -> list[Path]:
        return [*self.reference_images, *self.reference_videos, *self.reference_gifs]

    @property
    def brand_files(self) -> list[Path]:
        return [*self.logos, *self.palettes, *self.fonts, *self.guides]

    @property
    def empty(self) -> bool:
        return not (self.references or self.brand_files or self.scripts)


def discover_root_assets(
    folder: Path | str, *, exclude: list[Path | str] | tuple[Path | str, ...] = (),
) -> RootAssets:
    """Classify the files lying loose at the top of `folder`. `exclude` lists files that must not be counted (the
    source video itself); folders are never entered. Safe on a missing folder."""
    folder = Path(folder)
    out = RootAssets(folder=folder)
    if not folder.is_dir() or folder.name.lower() in GENERATED_DIRNAMES:
        return out  # a generated-output folder is never a source of references
    skip = set()
    for item in exclude:
        try:
            skip.add(Path(item).resolve())
        except OSError:
            continue
    for p in sorted(folder.iterdir(), key=lambda q: q.name.lower()):
        if not p.is_file() or p.name.startswith("."):
            continue
        try:
            if p.resolve() in skip:
                continue
        except OSError:
            continue
        ext, name = p.suffix.lower(), p.name.lower()
        if ext in FONT_EXTS or ext == ".ttc":
            out.fonts.append(p)
        elif ext in DOC_EXTS:
            out.guides.append(p)
        elif ext in IMAGE_EXTS or ext == ".svg":
            if any(w in name for w in _LOGO_WORDS):
                out.logos.append(p)
            elif any(w in name for w in _PALETTE_WORDS):
                out.palettes.append(p)
            elif ext == ".svg":
                out.logos.append(p)
            else:
                out.reference_images.append(p)
        elif ext in VIDEO_EXTS:
            out.reference_videos.append(p)
        elif ext in GIF_EXTS:
            out.reference_gifs.append(p)
        elif ext in SCRIPT_EXTS:
            if any(w in name for w in _PALETTE_WORDS):
                out.palettes.append(p)
            else:
                out.scripts.append(p)
        else:
            out.ignored.append(p)
    return out
