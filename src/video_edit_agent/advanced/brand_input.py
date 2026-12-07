"""Optional project `brand/` input for advanced shots.

Resolution order (a brand is never required):
1. a valid Brand Profile -- the named profile, or `brand/brand.yaml` in the project;
2. a DRAFT derived from the assets in `brand/` (logo, fonts, colour references), written next to them as
   `brand.draft.yaml` and clearly marked for the user's review -- a draft is never promoted automatically;
3. the neutral default brand.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from video_edit_agent.advanced.refs import BrandInventory, discover_brand_assets
from video_edit_agent.brand.defaults import DEFAULT_BRAND
from video_edit_agent.brand.loader import BrandNotFoundError, load_brand
from video_edit_agent.brand.schema import Brand

SOURCE_PROFILE = "profile"
SOURCE_DRAFT = "draft"
SOURCE_NEUTRAL = "neutral"

DRAFT_FILENAME = "brand.draft.yaml"


@dataclass
class BrandResolution:
    brand: Brand
    source: str  # profile | draft | neutral
    notes: list[str] = field(default_factory=list)
    draft_path: Path | None = None
    fonts_dir: Path | None = None
    logo: Path | None = None
    needs_review: bool = False


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _dominant_colors(paths: list[Path], n: int = 4) -> list[str]:
    """Most prominent non-grey colours of the given images (most frequent first)."""
    from PIL import Image

    tally: dict[str, int] = {}
    for p in paths:
        try:
            with Image.open(p) as im:
                rgba = im.convert("RGBA")
                rgba.thumbnail((160, 160))
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.split()[3])
                q = flat.quantize(colors=8, method=Image.Quantize.MEDIANCUT)
                pal = q.getpalette() or []
                for count, idx in q.getcolors() or []:
                    c = (pal[idx * 3], pal[idx * 3 + 1], pal[idx * 3 + 2])
                    if max(c) - min(c) < 28:  # greys/white/black are not brand colours
                        continue
                    tally[_hex(c)] = tally.get(_hex(c), 0) + count
        except OSError:
            continue
    return [c for c, _ in sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def _font_family(path: Path) -> str | None:
    from PIL import ImageFont

    try:
        return ImageFont.truetype(str(path), 24).getname()[0]
    except OSError:
        return None


def derive_draft(inv: BrandInventory, name: str = "project") -> tuple[Brand, list[str]]:
    notes: list[str] = []
    data: dict = {"name": name}
    colors = _dominant_colors([*inv.logos, *inv.color_refs])
    if colors:
        data["colors"] = {"primary": colors[0], "secondary": "#FFFFFF", **({"accent": colors[1]} if len(colors) > 1 else {})}
        notes.append(f"colours taken from {len(inv.logos) + len(inv.color_refs)} image(s): {', '.join(colors)}")
    families = [f for f in (_font_family(p) for p in inv.fonts) if f]
    if families:
        data["typography"] = {"arabic": families[0], "latin": families[0]}
        data["fonts"] = families
        notes.append(f"font(s) from the folder: {', '.join(families)}")
    if inv.guides:
        notes.append(f"{len(inv.guides)} brand guide PDF(s) found but not parsed -- tell me the rules that matter")
    return Brand.model_validate(data), notes


def write_draft(inv: BrandInventory, brand: Brand) -> Path:
    path = inv.folder / DRAFT_FILENAME
    body = yaml.safe_dump(brand.model_dump(mode="json"), allow_unicode=True, sort_keys=False)
    text = "# DRAFT derived from the brand/ folder -- review it, then rename to brand.yaml to make it the profile.\n" + body
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
    return path


def resolve_brand(project_root: Path | str, brand_name: str | None = None, *, write_draft_file: bool = True) -> BrandResolution:
    """Never raises for missing/invalid optional input: the worst case is the neutral default."""
    project_root = Path(project_root)
    inv = discover_brand_assets(project_root)
    fonts_dir = inv.folder / "fonts" if (inv.folder / "fonts").is_dir() else (inv.fonts[0].parent if inv.fonts else None)
    logo = inv.logos[0] if inv.logos else None

    if brand_name and brand_name != DEFAULT_BRAND.name:
        try:
            return BrandResolution(load_brand(brand_name), SOURCE_PROFILE, fonts_dir=fonts_dir, logo=logo)
        except BrandNotFoundError:
            pass  # fall through to the project folder / neutral
    notes: list[str] = []
    if inv.profile_yaml is not None:
        try:
            data = yaml.safe_load(inv.profile_yaml.read_text(encoding="utf-8")) or {}
            data.setdefault("name", project_root.name or "project")
            return BrandResolution(Brand.model_validate(data), SOURCE_PROFILE, fonts_dir=fonts_dir, logo=logo)
        except (yaml.YAMLError, ValueError, OSError) as exc:
            notes.append(f"brand/brand.yaml is not a valid Brand Profile ({type(exc).__name__}): ignored")
    if inv.has_assets:
        try:
            brand, derive_notes = derive_draft(inv, name=f"{project_root.name or 'project'}-draft")
            draft_path = write_draft(inv, brand) if write_draft_file else None
            return BrandResolution(
                brand, SOURCE_DRAFT, [*notes, *derive_notes], draft_path=draft_path, fonts_dir=fonts_dir, logo=logo,
                needs_review=True,
            )
        except Exception as exc:  # noqa: BLE001 - brand input is optional; a broken asset never blocks the shot
            notes.append(f"brand assets could not be read ({type(exc).__name__}): neutral defaults used")
    return BrandResolution(DEFAULT_BRAND, SOURCE_NEUTRAL, notes, fonts_dir=fonts_dir, logo=logo)
