"""Persisted contracts of the Creative Director layer.

Two families live here:

* PRE-APPROVAL planning objects (`CreativeMomentProposal`, `DirectorDecision`, `CreativeSceneBrief`): free-form,
  regenerable, never rendered directly.
* The APPROVED result (`DynamicCreativeScene`): a record of what was generated and approved. It deliberately has NO
  effect-family / scene-type field: the concept is whatever the persisted source renders, described by free text and a
  loose `VisualDescriptor` used only for repetition/diversity bookkeeping. Nothing maps a semantic description to a
  visual treatment.

This module imports pydantic only (never `review.locked_treatments`), so the lock store can embed a scene without a cycle.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1
BACKEND_HYPERFRAMES = "hyperframes"
TEXT_SOURCES = ("verbatim", "user_verified")
TIMING_EPS = 1e-6


def sha256_text(text: str) -> str:
    """Hash of scene source text; CRLF/LF differences never change it (Windows checkouts stay stable)."""
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------
# Shared small records
# --------------------------------------------------------------------------


class SemanticAnchor(BaseModel):
    """Where in the verified transcript a moment lives. Times are derived by Python from the word indexes."""

    word_start: int
    word_end: int  # inclusive
    words: list[str] = Field(default_factory=list)  # the verbatim transcript words
    start: float = 0.0  # timeline seconds (filled by the Director, never trusted from a generator)
    end: float = 0.0
    confidence: float = 0.0  # lowest word confidence inside the anchor


class AllowedText(BaseModel):
    text: str
    source: Literal["verbatim", "user_verified"] = "verbatim"
    word_start: int | None = None
    word_end: int | None = None


class AssetRef(BaseModel):
    role: str  # free label: "logo", "reference_frame", "image"...
    path: str  # project-relative path or content-store name
    sha256: str = ""
    kind: str = "image"
    supplied_by: str = "user"  # user | project | generated


class Prerequisite(BaseModel):
    id: str
    kind: Literal["asset", "capability", "footage"] = "asset"
    required: bool = True
    downgrade_to: str = ""  # a plain-language simpler concept that does not need it; empty = reject when missing
    present: bool = False


class VisualDescriptor(BaseModel):
    """Loose, free-string description of a scene's look. Used ONLY for repetition / diversity checks (history),
    never to choose a treatment."""

    composition: str = ""
    speaker_position: str = ""
    depth: str = ""
    typography: str = ""
    motion: str = ""
    primitives: list[str] = Field(default_factory=list)
    transition: str = ""


# --------------------------------------------------------------------------
# Pre-approval: proposals, decisions, briefs
# --------------------------------------------------------------------------


class CreativeMomentProposal(BaseModel):
    proposal_id: str
    window_start: float  # timeline seconds
    window_end: float
    anchor: SemanticAnchor
    semantic_description: str = ""  # free text; NOT a type enum
    why: str = ""
    objective: str = ""
    concept: str = ""  # the creative idea, free text
    prerequisites: list[Prerequisite] = Field(default_factory=list)
    assets: list[AssetRef] = Field(default_factory=list)
    allowed_text: list[AllowedText] = Field(default_factory=list)
    uncertain_text: list[str] = Field(default_factory=list)
    forbidden_text: list[str] = Field(default_factory=list)
    speaker_intent: str = ""
    motion_depth_intent: str = ""
    inspiration_used: list[str] = Field(default_factory=list)  # entry names consulted (provenance, not a mapping)
    novelty_note: str = ""
    confidence: float = 0.0
    importance: float = 0.5  # 0..1 semantic importance of the moment
    visual_payoff: float = 0.5  # 0..1 how much a dynamic scene adds beyond the stable edit
    fallback: str = "stable_edit"
    descriptor: VisualDescriptor = Field(default_factory=VisualDescriptor)
    provenance: dict[str, str] = Field(default_factory=dict)  # generator name, request id, ...
    downgraded: bool = False


class Rejection(BaseModel):
    proposal_id: str
    code: str
    reason: str


class DirectorDecision(BaseModel):
    accepted: list[CreativeMomentProposal] = Field(default_factory=list)
    rejections: list[Rejection] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)  # restraint reasoning, human readable
    no_advanced_scene: bool = False
    no_scene_reason: str = ""


class SafeZones(BaseModel):
    """Normalised (0..1) rectangles the generated scene must keep clear / inside."""

    caption_zone: tuple[float, float, float, float] = (0.0, 0.78, 1.0, 1.0)  # x0,y0,x1,y1
    platform_ui_zone: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 0.08)
    speaker_card: tuple[float, float, float, float] | None = None


class CreativeSceneBrief(BaseModel):
    """Everything a generator needs, assembled deterministically. Contains no private paths."""

    brief_id: str
    proposal: CreativeMomentProposal
    canvas: dict[str, float] = Field(default_factory=lambda: {"width": 1080, "height": 1920, "fps": 30})
    safe_zones: SafeZones = Field(default_factory=SafeZones)
    brand: dict[str, Any] = Field(default_factory=dict)
    style_references: list[str] = Field(default_factory=list)
    style_dna: dict[str, Any] = Field(default_factory=dict)  # resolved StyleDNA of the project's references (empty = neutral)
    assets: list[AssetRef] = Field(default_factory=list)
    allowed_text: list[AllowedText] = Field(default_factory=list)
    forbidden_text: list[str] = Field(default_factory=list)
    nearby_scenes: list[dict[str, Any]] = Field(default_factory=list)
    inspiration_principles: list[str] = Field(default_factory=list)
    inspiration_entries: list[str] = Field(default_factory=list)  # names only; the generator reads the library itself
    constraints: list[str] = Field(default_factory=list)
    revision_request: str = ""


# --------------------------------------------------------------------------
# The approved result
# --------------------------------------------------------------------------


class SpeakerKeyframe(BaseModel):
    """The speaker card geometry at a time (normalised card rect + crop). Interpolated linearly between keyframes."""

    t: float  # seconds, relative to the scene window
    x: float
    y: float
    w: float
    h: float
    crop_zoom: float = 1.0
    crop_cx: float = 0.5
    crop_cy: float = 0.5
    radius: float = 0.04  # corner radius as a fraction of the card width


class LayerMixKey(BaseModel):
    """0 = the base video only, 1 = the generated layer fully visible (cross-fades the whole scene in and out)."""

    t: float
    mix: float


class BeatMark(BaseModel):
    t: float
    label: str = ""
    text_ref: int | None = None  # index into allowed_text when the beat shows words


class SceneProvenance(BaseModel):
    generator: str = ""  # which provider produced the source (informational)
    request_id: str = ""
    inspiration_used: list[str] = Field(default_factory=list)
    brief_id: str = ""
    brief_sha256: str = ""
    note: str = ""


class DynamicCreativeScene(BaseModel):
    """The approved (or pending) generated scene. Everything needed to replay it is in here or in the content store."""

    schema_version: int = SCHEMA_VERSION
    scene_id: str
    proposal_id: str = ""
    revision: int = 1
    recipe_hash: str = ""
    parent_recipe_hash: str = ""
    change_note: str = ""
    # timing (timeline seconds) + source mapping
    timeline_start: float
    timeline_end: float
    source_start: float = 0.0
    source_end: float = 0.0
    entry_s: float = 0.3
    exit_s: float = 0.3
    beats: list[BeatMark] = Field(default_factory=list)
    # provenance + text
    anchor: SemanticAnchor | None = None
    allowed_text: list[AllowedText] = Field(default_factory=list)
    forbidden_text: list[str] = Field(default_factory=list)
    brand_tokens: dict[str, Any] = Field(default_factory=dict)
    provenance: SceneProvenance = Field(default_factory=SceneProvenance)
    description: str = ""  # free text: what the approved scene IS
    # the persisted source + assets (content-addressed in the scene store)
    source_sha256: str = ""
    source_entry: str = "index.html"
    asset_manifest: list[AssetRef] = Field(default_factory=list)
    # rendering
    backend: str = BACKEND_HYPERFRAMES
    renderer_runtime: dict[str, str] = Field(default_factory=dict)  # hyperframes cli pin, gsap sha256
    canvas_w: int = 1080
    canvas_h: int = 1920
    fps: int = 30
    # geometry
    speaker_keyframes: list[SpeakerKeyframe] = Field(default_factory=list)
    layer_mix: list[LayerMixKey] = Field(default_factory=list)
    safe_zones: SafeZones = Field(default_factory=SafeZones)
    descriptor: VisualDescriptor = Field(default_factory=VisualDescriptor)

    @property
    def duration(self) -> float:
        return round(self.timeline_end - self.timeline_start, 3)

    def compute_recipe_hash(self) -> str:
        """Hash of everything that changes the rendered pixels. Excludes bookkeeping (revision, parent, note)."""
        data = self.model_dump(mode="json", exclude={"recipe_hash", "revision", "parent_recipe_hash", "change_note"})
        blob = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def sealed(self) -> DynamicCreativeScene:
        return self.model_copy(update={"recipe_hash": self.compute_recipe_hash()})


__all__ = [
    "BACKEND_HYPERFRAMES", "AllowedText", "AssetRef", "BeatMark", "CreativeMomentProposal", "CreativeSceneBrief",
    "DirectorDecision", "DynamicCreativeScene", "LayerMixKey", "Prerequisite", "Rejection", "SafeZones",
    "SceneProvenance", "SemanticAnchor", "SpeakerKeyframe", "VisualDescriptor", "sha256_bytes", "sha256_text",
]
