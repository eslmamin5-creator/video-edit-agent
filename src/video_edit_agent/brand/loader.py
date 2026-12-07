"""Brand Profile loading (spec section 23) — users add brands as plain
folders under `brands/<name>/`, no core source edits required."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from video_edit_agent.brand.defaults import DEFAULT_BRAND
from video_edit_agent.brand.schema import Brand

DEFAULT_BRANDS_ROOT = Path(__file__).resolve().parents[3] / "brands"


class BrandNotFoundError(RuntimeError):
    pass


def brands_root() -> Path:
    return DEFAULT_BRANDS_ROOT


def brand_dir(name: str, root: Path | None = None) -> Path:
    return (root or brands_root()) / name


def _folder(target: str | Brand, root: Path | None = None) -> Path:
    """Where a brand's assets live: its recorded private source folder when it
    was loaded from outside the built-in tree, else `brands/<name>/`."""
    if isinstance(target, Brand):
        if target.source_dir:
            return Path(target.source_dir)
        return brand_dir(target.name, root)
    return brand_dir(target, root)


def load_brand_from_dir(folder: Path | str, name: str | None = None) -> Brand:
    """Load a Brand Profile from an arbitrary folder holding `brand.yaml` --
    e.g. a private brand kept outside the repository. Nothing is copied; the
    folder is recorded on the Brand so logo and fonts resolve from it."""
    folder = Path(folder)
    yaml_path = folder / "brand.yaml"
    if not yaml_path.is_file():
        raise BrandNotFoundError(f"No brand.yaml in {folder}")
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    data.setdefault("name", name or folder.name)
    brand = Brand.model_validate(data)
    return brand.model_copy(update={"source_dir": str(folder)})


SOURCE_EXPLICIT = "explicit"
SOURCE_PROJECT = "project"
SOURCE_KIT = "project_kit"            # unstructured project brand/ folder, profile resolved + persisted
SOURCE_KIT_PENDING = "project_kit_unresolved"  # a real kit exists but no profile could be produced (yet)
SOURCE_BUILTIN = "builtin"
SOURCE_DEFAULT = "default"


@dataclass(frozen=True)
class BrandSource:
    brand: Brand
    source: str            # explicit | project | project_kit | project_kit_unresolved | builtin | default
    folder: Path | None    # where it was loaded from (None for the neutral default)
    kit: object | None = None          # the discovered BrandKit (kit tiers only)
    profile_id: str = ""               # id of the persisted resolved profile (kit tier)
    profile_path: Path | None = None
    status: str = "ready"              # ready | awaiting_brand_profile | no_brand_resolver | invalid_brand_profile
    notes: tuple[str, ...] = ()

    @property
    def blocked(self) -> bool:
        """True when a real brand kit exists but no profile was resolved: the neutral default must NOT stand in."""
        return self.source == SOURCE_KIT_PENDING


def resolve_brand_source(
    name: str | None = None,
    *,
    brand_path: Path | str | None = None,
    project_root: Path | str | None = None,
    builtin_root: Path | None = None,
    state_dir: Path | str | None = None,
    cache_dir: Path | str | None = None,
    resolver=None,
    loose_kit=None,
) -> BrandSource:
    """Brand precedence: (1) an explicitly supplied brand path, (2) the
    project-local `brand/brand.yaml`, (3) the project-local unstructured brand
    kit (profile resolved by a provider and persisted in the project; needs
    `state_dir`), (4) the built-in repo brand profile, (5) the neutral default.
    An explicit path that holds no profile is an error -- the user pointed at
    it -- while the other tiers fall through. A real kit whose profile cannot
    be produced blocks (`BrandSource.blocked`) instead of silently using the
    neutral default. `loose_kit` is a kit assembled from brand files lying loose in the project folder (no `brand/`
    folder); it takes the kit tier only when the project has no `brand/` kit of its own."""
    if brand_path:
        base = Path(brand_path)
        for candidate in ([base] + ([base / name] if name else [])):
            if (candidate / "brand.yaml").is_file():
                return BrandSource(load_brand_from_dir(candidate, name), SOURCE_EXPLICIT, candidate)
        raise BrandNotFoundError(f"No brand.yaml found at or under the supplied brand path {base}")
    if project_root:
        local = Path(project_root) / "brand"
        if (local / "brand.yaml").is_file():
            return BrandSource(load_brand_from_dir(local, name), SOURCE_PROJECT, local)
        if state_dir is not None and (local.is_dir() or (loose_kit is not None and not loose_kit.empty)):
            from video_edit_agent.brand.kit import discover_brand_kit
            from video_edit_agent.brand.resolver import STATUS_READY, resolve_kit_brand

            kit = discover_brand_kit(local)
            if kit.empty and loose_kit is not None:
                kit = loose_kit
            if not kit.empty:
                res = resolve_kit_brand(kit, state_dir, cache_dir or Path(state_dir) / "cache", resolver=resolver)
                if res.status == STATUS_READY and res.brand is not None:
                    return BrandSource(res.brand, SOURCE_KIT, kit.folder, kit, res.profile_id, res.profile_path,
                                       res.status, tuple(res.notes))
                return BrandSource(DEFAULT_BRAND, SOURCE_KIT_PENDING, kit.folder, kit, "", res.request_path,
                                   res.status, tuple(res.notes))
    if name and name != DEFAULT_BRAND.name:
        return BrandSource(load_brand(name, builtin_root), SOURCE_BUILTIN, brand_dir(name, builtin_root))
    return BrandSource(DEFAULT_BRAND, SOURCE_DEFAULT, None)


def load_brand(name: str | None, root: Path | None = None) -> Brand:
    if not name:
        return DEFAULT_BRAND
    d = brand_dir(name, root)
    yaml_path = d / "brand.yaml"
    if not yaml_path.exists():
        if name == DEFAULT_BRAND.name:  # the built-in neutral profile works without any brands folder
            return DEFAULT_BRAND
        raise BrandNotFoundError(f"Brand '{name}' not found at {yaml_path}")
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    data.setdefault("name", name)
    return Brand.model_validate(data)


_LOGO_EXTENSIONS = (".png", ".webp", ".jpg", ".jpeg")


def resolve_logo_path(name: str | Brand | None, root: Path | None = None) -> Path | None:
    """Returns the brand's logo image file (spec section 23: users "drop a
    logo into brands/<name>/logos/", per `examples/README.md`), or None if
    the brand has no name, no `logos/` directory, or no image file in it.

    The first match (by sorted filename) among the supported extensions
    wins; brands are expected to keep exactly one logo file in this folder."""
    if not name:
        return None
    logos_dir = _folder(name, root) / "logos"
    if not logos_dir.is_dir():
        return None
    candidates = sorted(
        p for p in logos_dir.iterdir() if p.is_file() and p.suffix.lower() in _LOGO_EXTENSIONS
    )
    return candidates[0] if candidates else None


def resolve_brand_logo(brand: Brand, root: Path | None = None) -> Path | None:
    """The logo file the active Brand Profile points at: its explicit
    `logo.asset` (relative to `brands/<name>/`, or absolute) when set and
    present, otherwise the first image in `brands/<name>/logos/`."""
    if brand.logo.asset:
        candidate = Path(brand.logo.asset)
        if not candidate.is_absolute():
            candidate = _folder(brand, root) / candidate
        return candidate if candidate.is_file() else None
    return resolve_logo_path(brand, root)


_FONT_EXTENSIONS = (".ttf", ".otf", ".ttc")


def resolve_fonts_dir(name: str | Brand | None, root: Path | None = None) -> Path | None:
    """Returns the brand's `fonts/` directory (spec section 23: brands drop
    font files into `brands/<name>/fonts/`) so libass can be pointed at it
    via `fontsdir=` instead of requiring a system-wide font install (Review-
    First Editing Workflow spec section 9/10). Returns None if the brand has
    no name, no `fonts/` directory, or no font file in it -- captions then
    render with whatever's already on the system's font path, unchanged."""
    if not name:
        return None
    if isinstance(name, Brand) and name.fonts_dir:
        runtime = Path(name.fonts_dir)
        return runtime if runtime.is_dir() else None
    fonts_dir = _folder(name, root) / "fonts"
    if not fonts_dir.is_dir():
        return None
    has_font = any(p.is_file() and p.suffix.lower() in _FONT_EXTENSIONS for p in fonts_dir.iterdir())
    return fonts_dir if has_font else None


def init_brand(name: str, root: Path | None = None) -> Path:
    d = brand_dir(name, root)
    if d.exists():
        raise FileExistsError(f"Brand '{name}' already exists at {d}")
    for sub in ("logos", "fonts", "references", "broll", "motion", "captions"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    brand = Brand(name=name)
    (d / "brand.yaml").write_text(
        yaml.safe_dump(brand.model_dump(mode="json"), allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return d
