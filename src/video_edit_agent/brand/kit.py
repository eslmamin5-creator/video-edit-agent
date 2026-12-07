"""Unstructured brand kit discovery.

A normal user drops brand assets (logos, fonts or font archives, a brand-guide PDF, background pictures) into a
project `brand/` folder and does not write a machine-readable profile. This module INVENTORIES such a folder,
generically: nothing here knows a brand, a filename or a layout. It never infers a palette or a typeface (that is the
profile resolver's job), never renders a PDF, and never copies anything into the repository.

Font archives are unpacked only into a caller-supplied runtime/project cache, deterministically (content-addressed by
the archive hash), and only after every entry passed a path-safety check.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".svg")
FONT_EXTENSIONS = (".ttf", ".otf", ".ttc")
ARCHIVE_EXTENSIONS = (".zip",)
GUIDE_EXTENSIONS = (".pdf",)

ROLE_LOGO = "logo"
ROLE_VISUAL = "visual_reference"
ROLE_FONT = "font"
ROLE_FONT_ARCHIVE = "font_archive"
ROLE_GUIDE = "brand_guide"

_LOGO_WORDS = re.compile(r"(logo|logotype|wordmark|brandmark|monogram|emblem|icon|شعار|لوجو)", re.IGNORECASE)
_LOGO_DIRS = {"logo", "logos", "marks", "identity"}
_MAX_MEMBER_BYTES = 25 * 1024 * 1024
_MAX_TOTAL_BYTES = 120 * 1024 * 1024
_MAX_MEMBERS = 400
_REPO_ROOT = Path(__file__).resolve().parents[3]


class UnsafeArchiveError(ValueError):
    """A font archive holds an entry that could escape its destination or is implausibly large."""


class UnsafeDestinationError(ValueError):
    """Refused: extracted brand material must never be written inside the source repository."""


@dataclass(frozen=True)
class KitAsset:
    role: str
    rel_path: str      # POSIX path relative to the brand folder (never absolute)
    sha256: str
    size: int
    path: Path         # local location, used only to read the file

    def to_dict(self) -> dict:
        return {"role": self.role, "name": self.rel_path, "sha256": self.sha256, "size": self.size}


@dataclass
class BrandKit:
    folder: Path
    assets: list[KitAsset] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    origin: str = "brand_folder"  # "brand_folder" | "project_root_files" (assets lying loose beside the video)

    def of(self, *roles: str) -> list[KitAsset]:
        return [a for a in self.assets if a.role in roles]

    @property
    def logos(self) -> list[KitAsset]:
        return self.of(ROLE_LOGO)

    @property
    def fonts(self) -> list[KitAsset]:
        return self.of(ROLE_FONT)

    @property
    def font_archives(self) -> list[KitAsset]:
        return self.of(ROLE_FONT_ARCHIVE)

    @property
    def guides(self) -> list[KitAsset]:
        return self.of(ROLE_GUIDE)

    @property
    def visual_references(self) -> list[KitAsset]:
        return self.of(ROLE_VISUAL)

    @property
    def empty(self) -> bool:
        return not self.assets

    @property
    def fingerprint(self) -> str:
        """Identity of the kit's CONTENT (names + hashes): a changed, added or removed asset changes it."""
        blob = "\n".join(f"{a.role}|{a.rel_path}|{a.sha256}" for a in self.assets)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def summary(self) -> dict:
        return {
            "logos": len(self.logos), "fonts": len(self.fonts), "font_archives": len(self.font_archives),
            "brand_guides": len(self.guides), "visual_references": len(self.visual_references),
        }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_logo_candidate(rel: PurePosixPath) -> bool:
    if _LOGO_WORDS.search(rel.stem):
        return True
    return any(part.lower() in _LOGO_DIRS for part in rel.parts[:-1])


def classify(rel: PurePosixPath) -> str | None:
    ext = rel.suffix.lower()
    if ext in FONT_EXTENSIONS:
        return ROLE_FONT
    if ext in ARCHIVE_EXTENSIONS:
        return ROLE_FONT_ARCHIVE
    if ext in GUIDE_EXTENSIONS:
        return ROLE_GUIDE
    if ext in IMAGE_EXTENSIONS:
        return ROLE_LOGO if _is_logo_candidate(rel) else ROLE_VISUAL
    return None


def discover_brand_kit(folder: Path | str) -> BrandKit:
    """Inventory a brand folder recursively. Safe on a missing/empty folder (returns an empty kit)."""
    folder = Path(folder)
    kit = BrandKit(folder=folder)
    if not folder.is_dir():
        return kit
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = PurePosixPath(path.relative_to(folder).as_posix())
        role = classify(rel)
        if role is None:
            continue
        try:
            kit.assets.append(KitAsset(role, str(rel), _sha256(path), path.stat().st_size, path))
        except OSError as exc:
            kit.warnings.append(f"unreadable brand asset skipped: {rel} ({exc.__class__.__name__})")
    return kit


def kit_from_files(folder: Path | str, files: list[tuple[Path, str]], *, origin: str = "project_root_files") -> BrandKit:
    """A kit made of explicitly classified loose files (role per file) instead of a whole folder walk. Same
    inventory, same fingerprint rules, so the profile resolver treats it exactly like a `brand/` folder."""
    folder = Path(folder)
    kit = BrandKit(folder=folder, origin=origin)
    for path, role in sorted(files, key=lambda t: str(t[0]).lower()):
        try:
            rel = PurePosixPath(Path(path).relative_to(folder).as_posix())
        except ValueError:
            rel = PurePosixPath(Path(path).name)
        try:
            kit.assets.append(KitAsset(role, str(rel), _sha256(path), path.stat().st_size, Path(path)))
        except OSError as exc:
            kit.warnings.append(f"unreadable brand asset skipped: {rel} ({exc.__class__.__name__})")
    return kit


# --------------------------------------------------------------------------------------------- fonts


def _assert_outside_repo(dest: Path) -> None:
    resolved = dest.resolve()
    if resolved == _REPO_ROOT or _REPO_ROOT in resolved.parents:
        raise UnsafeDestinationError(f"refusing to write brand material inside the repository: {dest}")


def _safe_member_name(raw: str) -> str:
    """The flat file name of a safe archive entry; raises on anything that could escape the destination."""
    if "\x00" in raw or "\\" in raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise UnsafeArchiveError(f"unsafe archive entry: {raw!r}")
    parts = PurePosixPath(raw).parts
    if any(p in ("..", "") for p in parts):
        raise UnsafeArchiveError(f"unsafe archive entry: {raw!r}")
    return parts[-1]


def extract_font_archive(archive: Path, dest_root: Path) -> list[Path]:
    """Unpack the fonts of a ZIP into `<dest_root>/<archive hash>/`, flat and deterministic.

    Every entry is vetted BEFORE anything is written, so a hostile archive leaves nothing behind. Only font members
    are extracted; other members are ignored. The source archive is never modified."""
    _assert_outside_repo(dest_root)
    digest = _sha256(archive)[:16]
    out_dir = Path(dest_root) / digest
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise UnsafeArchiveError(f"not a readable zip archive: {archive.name}") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > _MAX_MEMBERS:
            raise UnsafeArchiveError("archive holds too many entries")
        plan: list[tuple[zipfile.ZipInfo, str]] = []
        total = 0
        for info in infos:
            name = _safe_member_name(info.filename.rstrip("/") or info.filename) if not info.is_dir() else None
            if info.is_dir() or name is None:
                continue
            if Path(name).suffix.lower() not in FONT_EXTENSIONS or name.startswith("."):
                continue
            if info.file_size > _MAX_MEMBER_BYTES:
                raise UnsafeArchiveError(f"archive entry too large: {name}")
            total += info.file_size
            if total > _MAX_TOTAL_BYTES:
                raise UnsafeArchiveError("archive expands beyond the allowed size")
            plan.append((info, name))
        out_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for info, name in sorted(plan, key=lambda t: t[1]):
            target = out_dir / name
            if target.resolve().parent != out_dir.resolve():
                raise UnsafeArchiveError(f"unsafe archive entry: {name!r}")
            if not target.exists():
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            written.append(target)
    return written


def materialize_fonts(kit: BrandKit, cache_root: Path | str) -> Path | None:
    """One flat folder holding every usable TTF/OTF of the kit (loose files and fonts unpacked from archives),
    content-addressed by the kit's fingerprint under `cache_root`. None when the kit has no usable font.

    A bad archive is skipped with a warning on the kit; the other fonts still work."""
    cache_root = Path(cache_root)
    _assert_outside_repo(cache_root)
    target = cache_root / "fonts" / kit.fingerprint[:16]
    sources: list[Path] = [a.path for a in kit.fonts]
    for archive in kit.font_archives:
        try:
            sources.extend(extract_font_archive(archive.path, cache_root / "font_archives"))
        except UnsafeArchiveError as exc:
            kit.warnings.append(f"font archive rejected: {archive.rel_path} ({exc})")
    if not sources:
        return None
    target.mkdir(parents=True, exist_ok=True)
    for src in sources:
        dest = target / src.name
        if not dest.exists():
            shutil.copyfile(src, dest)
    return target
