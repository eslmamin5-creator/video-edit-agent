"""Brief assembly and submission linting (pre-approval only).

`build_brief` collects everything a generator needs deterministically (safe zones, brand tokens, references, supplied
assets, verified text) and contains no private paths. `lint_submission` is the Python-side gate on a generator's
result: it checks facts (visible text, assets, network) and structure, never taste. `scene_from_submission` persists a
passing submission into the content-addressed store and returns the sealed `DynamicCreativeScene`.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from pathlib import Path

from video_edit_agent.creative.director import normalize
from video_edit_agent.creative.generation import SceneSubmission
from video_edit_agent.creative.inspiration import PRINCIPLES, InspirationLibrary
from video_edit_agent.creative.models import (
    AssetRef,
    CreativeMomentProposal,
    CreativeSceneBrief,
    DynamicCreativeScene,
    SafeZones,
    SceneProvenance,
    sha256_bytes,
)
from video_edit_agent.creative.scene_store import SceneStore

LOCAL_GSAP = "gsap.min.js"

_SCRIPT_STYLE = re.compile(r"<(script|style)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
_REF = re.compile(r"""(?:src|href|poster|xlink:href)\s*=\s*["']([^"']+)["']|url\(\s*["']?([^"')]+)["']?\s*\)""", re.IGNORECASE)
_NETWORK = re.compile(
    r"""https?:|["'(=]//[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\bfetch\s*\(|XMLHttpRequest|WebSocket|@import|\bimport\s*\(|navigator\.sendBeacon|file:""",
    re.IGNORECASE,
)
_WIN_ABS = re.compile(r"^[A-Za-z]:[\\/]")

CONSTRAINTS = (
    "On-screen words come only from allowed_text; never write any other visible text, number or label.",
    "Arabic is shown exactly as given: no translation, no formalizing, no letter spacing, shaping preserved.",
    "Use only the supplied assets, exactly as given; no network, no remote URLs, no invented logos or screenshots.",
    "Load GSAP from the local gsap.min.js, build one paused timeline on window.__timelines, root has data-composition-id.",
    "Keep the caption zone and platform UI zone clear; keep the speaker's face unobstructed.",
    "Zero advanced treatment is a valid answer; if the idea does not work, say so instead of faking it.",
)


def safe_relative(name: str) -> bool:
    p = Path(name.replace("\\", "/"))
    return bool(name) and not p.is_absolute() and ".." not in p.parts and ":" not in name and not _WIN_ABS.match(name)


def build_brief(
    proposal: CreativeMomentProposal,
    *,
    canvas: dict[str, float] | None = None,
    safe_zones: SafeZones | None = None,
    brand: dict | None = None,
    style_references: Sequence[str] = (),
    assets: Sequence[AssetRef] = (),
    nearby_scenes: Sequence[dict] = (),
    library: InspirationLibrary | None = None,
    revision_request: str = "",
    style_dna: dict | None = None,
) -> CreativeSceneBrief:
    bad = [a.path for a in assets if not safe_relative(a.path)]
    if bad:
        raise ValueError(f"brief assets must be safe relative names: {bad}")
    ident = hashlib.sha256(proposal.model_dump_json().encode("utf-8")).hexdigest()[:12]
    return CreativeSceneBrief(
        brief_id=f"brief_{ident}",
        proposal=proposal,
        canvas=canvas or {"width": 1080, "height": 1920, "fps": 30},
        safe_zones=safe_zones or SafeZones(),
        brand=brand or {},
        style_references=list(style_references),
        style_dna=dict(style_dna or {}),
        assets=list(assets),
        allowed_text=list(proposal.allowed_text),
        forbidden_text=list(proposal.forbidden_text) + list(proposal.uncertain_text),
        nearby_scenes=list(nearby_scenes),
        inspiration_principles=list(PRINCIPLES),
        inspiration_entries=[e.name for e in library.entries] if library else [],
        constraints=list(CONSTRAINTS),
        revision_request=revision_request,
    )


def brief_sha256(brief: CreativeSceneBrief) -> str:
    return hashlib.sha256(json.dumps(brief.model_dump(mode="json"), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def visible_strings(html: str) -> list[str]:
    body = _TAG.sub("\n", _SCRIPT_STYLE.sub(" ", html))
    return [s.strip() for s in body.splitlines() if s.strip()]


def lint_submission(sub: SceneSubmission, brief: CreativeSceneBrief) -> list[str]:
    """Problems that make the submission unusable. Empty list = it may become a preview."""
    problems: list[str] = []
    html = sub.source_html
    if not html.strip():
        problems.append("scene source is empty")
        return problems

    allowed_words = {w for at in brief.allowed_text for w in normalize(at.text).split()}
    for s in visible_strings(html):
        words = normalize(s).split()
        extra = [w for w in words if w not in allowed_words]
        if extra:
            problems.append(f"visible text outside allowed_text: {s[:40]!r}")

    if _NETWORK.search(html):
        problems.append("scene source uses the network or a remote/absolute URL")

    supplied = {a.path for a in brief.assets}
    for m in _REF.finditer(html):
        ref = (m.group(1) or m.group(2) or "").strip()
        if not ref or ref.startswith(("#", "data:")):
            continue
        if ref == LOCAL_GSAP:
            continue
        if not safe_relative(ref) or ref not in supplied:
            problems.append(f"scene references an asset that was not supplied: {ref[:40]!r}")
    for name in sub.assets_used:
        if name not in supplied:
            problems.append(f"assets_used names a non-supplied asset: {name[:40]!r}")

    if "window.__timelines" not in html:
        problems.append("scene does not register a timeline on window.__timelines")
    if not re.search(r"paused\s*:\s*true|\.pause\s*\(", html):
        problems.append("scene timeline is not paused")
    if "data-composition-id" not in html:
        problems.append("scene root lacks data-composition-id")

    for k in sub.speaker_keyframes:
        if not (0 <= k.x <= 1 and 0 <= k.y <= 1 and 0 < k.w <= 1 and 0 < k.h <= 1 and k.x + k.w <= 1.0001 and k.y + k.h <= 1.0001):
            problems.append(f"speaker keyframe at t={k.t} leaves the frame")
    for m in sub.layer_mix:
        if not 0 <= m.mix <= 1:
            problems.append(f"layer mix at t={m.t} is outside 0..1")
    if not sub.layer_mix:
        problems.append("scene has no layer mix curve")
    return problems


def scene_from_submission(
    sub: SceneSubmission,
    brief: CreativeSceneBrief,
    store: SceneStore,
    project_dir: Path,
    *,
    scene_id: str,
    timeline_window: tuple[float, float],
    source_window: tuple[float, float],
    runtime: dict[str, str],
    revision: int = 1,
    parent_recipe_hash: str = "",
    change_note: str = "",
) -> DynamicCreativeScene:
    """Persist a (linted) submission and seal the scene. Source and assets are read once here and never regenerated."""
    problems = lint_submission(sub, brief)
    if problems:
        raise ValueError("scene submission rejected: " + "; ".join(problems))
    source_sha = store.put_source(sub.source_html)
    by_path = {a.path: a for a in brief.assets}
    manifest: list[AssetRef] = []
    for name in sorted(set(sub.assets_used)):
        ref = by_path[name]
        data = (Path(project_dir) / ref.path).read_bytes()
        manifest.append(ref.model_copy(update={"sha256": store.put_asset(data)}))
        if ref.sha256 and ref.sha256 != sha256_bytes(data):
            raise ValueError(f"supplied asset {name!r} changed since the brief was made")
    p = brief.proposal
    scene = DynamicCreativeScene(
        scene_id=scene_id,
        proposal_id=p.proposal_id,
        revision=revision,
        parent_recipe_hash=parent_recipe_hash,
        change_note=change_note,
        timeline_start=timeline_window[0],
        timeline_end=timeline_window[1],
        source_start=source_window[0],
        source_end=source_window[1],
        entry_s=sub.entry_s,
        exit_s=sub.exit_s,
        beats=list(sub.beats),
        anchor=p.anchor,
        allowed_text=list(brief.allowed_text),
        forbidden_text=list(brief.forbidden_text),
        brand_tokens=dict(brief.brand),
        provenance=SceneProvenance(
            generator=sub.generator,
            request_id=sub.request_id,
            inspiration_used=list(sub.inspiration_used),
            brief_id=brief.brief_id,
            brief_sha256=brief_sha256(brief),
            note=sub.note,
        ),
        description=sub.description,
        source_sha256=source_sha,
        asset_manifest=manifest,
        renderer_runtime=dict(runtime),
        canvas_w=int(brief.canvas.get("width", 1080)),
        canvas_h=int(brief.canvas.get("height", 1920)),
        fps=int(brief.canvas.get("fps", 30)),
        speaker_keyframes=list(sub.speaker_keyframes),
        layer_mix=list(sub.layer_mix),
        safe_zones=brief.safe_zones,
        descriptor=sub.descriptor,
    )
    return scene.sealed()
