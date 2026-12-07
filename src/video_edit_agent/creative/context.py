"""Creative context: everything the automatic Creative Director needs, assembled from the project itself.

The same resolver the editor uses (`core.project_context`) decides where the references and the brand live, so
`videoedit edit` hands the Director the references, the brand, the available assets, the StyleDNA and the visual
history without any side script. Brand and reference files may live outside the repository; they are staged by
content into the project's own `creative/assets/` folder (never into the repo) and the brief only ever carries those
project-relative names -- no private absolute paths.
"""
from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from video_edit_agent.advanced import style_dna as sd
from video_edit_agent.brand.loader import resolve_brand_logo
from video_edit_agent.core.project_context import ProjectContext
from video_edit_agent.creative.models import AssetRef

ASSETS_SUBDIR = Path("creative") / "assets"
MAX_REFERENCE_IMAGES = 8
MAX_ASSET_BYTES = 8 * 1024 * 1024


@dataclass
class CreativeContext:
    brand: dict
    assets: list[AssetRef] = field(default_factory=list)
    style_references: list[str] = field(default_factory=list)
    style_dna: dict = field(default_factory=dict)
    project_context: dict = field(default_factory=dict)


def brand_tokens(brand) -> dict:
    """The brand facts a designer needs; no paths."""
    return {
        "name": brand.name,
        "colors": brand.colors.model_dump(mode="json"),
        "typography": brand.typography.model_dump(mode="json"),
        "fonts": list(brand.fonts),
        "language": brand.language.model_dump(mode="json"),
        "motion": brand.motion.model_dump(mode="json"),
        "logo_rules": brand.logo_rules,
        "avoid": list(brand.avoid),
        "safe_zones": dict(brand.safe_zones),
    }


def _stage(src: Path, project_dir: Path, role: str) -> AssetRef | None:
    try:
        data = src.read_bytes()
    except OSError:
        return None
    if not data or len(data) > MAX_ASSET_BYTES:
        return None
    digest = hashlib.sha256(data).hexdigest()
    rel = ASSETS_SUBDIR / f"{role}-{digest[:10]}{src.suffix.lower()}"
    dest = Path(project_dir) / rel
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    return AssetRef(role=role, path=rel.as_posix(), sha256=digest, kind="image", supplied_by="project")


def build_creative_context(project: ProjectContext, project_dir: Path, review_dir: Path) -> CreativeContext:
    brand = project.brand
    assets: list[AssetRef] = []

    logo = resolve_brand_logo(brand)
    if logo is not None and logo.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        ref = _stage(logo, project_dir, "logo")
        if ref:
            assets.append(ref)
    for img in project.refs.images[:MAX_REFERENCE_IMAGES]:
        ref = _stage(img, project_dir, "reference_frame")
        if ref:
            assets.append(ref)

    # BRAND IDENTITY references (brand guide, brand backgrounds) are kept apart from EDITING STYLE references: they
    # say who the brand is, not how the edit should move. Only the kit tier carries them.
    kit = project.brand_source.kit
    identity: dict = {}
    if kit is not None:
        for asset in kit.visual_references[:MAX_REFERENCE_IMAGES]:
            if asset.path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                ref = _stage(asset.path, project_dir, "brand_reference")
                if ref:
                    assets.append(ref)
        identity = {
            "brand_guides": [a.rel_path for a in kit.guides],
            "brand_backgrounds": [a.rel_path for a in kit.visual_references],
            "logo_candidates": [a.rel_path for a in kit.logos],
        }

    dna = sd.resolve_style(project.project_root, review_dir, [str(p) for p in project.refs.folders] or None)
    dna_dict = dna.model_dump(mode="json")
    refs_names = [p.name for p in project.refs.all_files]
    style_refs = list(refs_names)
    style_refs.append(
        f"style_dna {dna.dna_id}: density={dna.composition_density}, motion={dna.motion_speed}, "
        f"typography={dna.typography_scale}, accent={dna.accent_usage}, approved={dna.approved}"
    )
    summary = {
        "references": refs_names,
        "brand_source": project.brand_source.source,
        "brand_profile_id": project.brand_source.profile_id,
        "brand_identity_references": identity,
        "assets": [{"role": a.role, "path": a.path, "sha256": a.sha256} for a in assets],
        "style_dna_id": dna.dna_id,
        "style_dna_source": dna.source,
    }
    tokens = brand_tokens(brand)
    if project.brand_source.profile_id:
        tokens["profile_id"] = project.brand_source.profile_id
    return CreativeContext(
        brand=tokens, assets=assets, style_references=style_refs, style_dna=dna_dict, project_context=summary
    )
