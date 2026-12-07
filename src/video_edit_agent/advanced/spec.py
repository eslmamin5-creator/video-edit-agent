"""The renderer-agnostic recipe of an `advanced_explainer_shot`.

Everything a renderer needs to reproduce the shot lives here -- text, timing (timeline seconds derived from
transcript word timing), layout, speaker framing, typography, motion parameters, style tokens and provenance.
The spec is what a Locked Treatment freezes; no renderer may re-derive any of it.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

TREATMENT_TYPE = "advanced_explainer_shot"
SPEC_VERSION = 1

ICON_NUMBER = "number"
ICON_NONE = "none"

COMPOSITION_LIST = "list"  # headline + stacked beat cards (enumerations, processes, ...)
COMPOSITION_LAYERS = "layers"  # one active glass layer at a time, no headline (contrasts)
COMPOSITION_MULTI_STATE = "multi_state"  # N spoken beats = N persisted visual states (see `AdvancedVisualState`)

ROLE_ACTIVE, ROLE_PREVIOUS, ROLE_UPCOMING = "active", "previous", "upcoming"
ELEMENT_ROLES = (ROLE_ACTIVE, ROLE_PREVIOUS, ROLE_UPCOMING)
TRANSITIONS = ("rise", "unfold", "zoom_out", "depth_push")
ELEMENT_FORMS = ("focus", "system", "context")
SPEAKER_MODES = ("beside", "inset")


class Rect(BaseModel):
    """A rectangle in normalized canvas coordinates (0..1)."""

    x: float
    y: float
    w: float
    h: float

    def px(self, width: int, height: int) -> tuple[int, int, int, int]:
        return round(self.x * width), round(self.y * height), round(self.w * width), round(self.h * height)

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h


class Beat(BaseModel):
    """One supporting point. `text` is verbatim from the (approved) transcript; `anchor_*` are the timeline seconds
    of the spoken words it illustrates, taken from word timing -- never guessed."""

    index: int
    text: str
    anchor_start: float
    anchor_end: float
    word_span: tuple[int, int] = (0, 0)  # transcript word indexes (provenance)
    enter_s: float | None = None  # per-beat entrance duration override ("النقطة التانية تظهر أسرع")


class SpeakerLayout(BaseModel):
    """Where the speaker sits while the shot is up. `crop_*` is the face-safe crop of the SOURCE frame (normalized)."""

    side: str = "right"
    rect: Rect  # destination card on the canvas
    crop_center_x: float = 0.5  # normalized source x of the crop centre
    crop_center_y: float = 0.5  # normalized source y of the crop centre
    crop_zoom: float = 1.0  # >1 crops tighter than "full height"
    face_box: tuple[float, float, float, float] | None = None
    headroom: float = 0.12  # fraction of the crop height kept above the head
    corner_radius_px: int = 36
    border_px: int = 0
    shadow: bool = True


class Typography(BaseModel):
    font_family: str = ""  # "" = resolve from the brand / system
    font_file: str = ""  # resolved at planning time (provenance only; renderers resolve by family)
    headline_px: int = 96
    beat_px: int = 58
    weight: str = "bold"
    line_height: float = 1.18
    align: str = "start"  # start = right edge for RTL text, left edge for LTR


class StyleTokens(BaseModel):
    """Colours/shape language, resolved from StyleDNA + the Brand Profile (or neutral defaults)."""

    background: str = "#0E1117"
    background_2: str = "#1B2230"
    text: str = "#FFFFFF"
    muted: str = "#AEB6C4"
    accent: str = "#4C9AFF"
    secondary: str = "#7C8DB5"  # glass borders / secondary layers / glow
    card_fill: str = "#1F2937"
    card_radius_px: int = 30
    card_border_px: int = 3
    icon_style: str = ICON_NUMBER  # number | none
    connector: bool = True  # a line linking the beats into one diagram


class MotionSpec(BaseModel):
    """All times are timeline seconds. The speaker eases into the split layout over [entry_start, entry_end], holds,
    then returns to the normal composition over [exit_start, exit_end]."""

    entry_start: float
    entry_end: float
    exit_start: float
    exit_end: float
    easing: str = "ease_in_out_cubic"
    headline_start: float = 0.0
    headline_enter_s: float = 0.45
    beat_enter_s: float = 0.42
    beat_lead_s: float = 0.10  # a beat begins this long before its first spoken word lands
    exit_stagger_s: float = 0.06
    intensity: float = 1.0  # "calmer motion" scales travel distances


class StateElement(BaseModel):
    """One layer of the explainer inside one state. EVERY field is required and persisted: a multi-state replay never
    reconstructs a missing value (the lock validator and the model both fail closed). Geometry is relative to the
    state's explainer rect (dx/dy as a share of its width/height)."""

    ref: int  # index of the beat this layer illustrates
    role: str  # active | previous | upcoming
    form: str  # focus | system | context: the spatial scale of the surface (compact node / audience-style system / wide field)
    w: float  # natural surface size as a share of the explainer rect (constant across states; `scale` does the nesting)
    h: float
    opacity: float
    scale: float
    dx: float
    dy: float
    depth: float  # z, in px of perspective depth (negative = further back)
    rot_y: float  # card tilt, degrees
    blur_px: float
    emphasis: float  # 0..1 accent/pulse weight of the layer


class StateMark(BaseModel):
    """One abstract, unlabelled subordinate mark (a "dimension" of the system) in one state. Centre-relative to the
    explainer rect (share of its width/height); the same marks exist in every state so they travel between states."""

    dx: float
    dy: float
    scale: float
    opacity: float


class StateSpeaker(BaseModel):
    mode: str  # beside (own region, never overlaps the explainer) | inset (a card inside the explainer field)
    rect: Rect  # the speaker card in this state
    crop_center_x: float
    crop_center_y: float
    crop_zoom: float


class AdvancedVisualState(BaseModel):
    """One semantic state of a multi-state shot, anchored to one spoken beat. Timing is timeline seconds."""

    index: int
    label: str  # the on-screen text of the active layer
    label_source: str  # derived | verbatim | user_verified
    label_source_words: list[str]  # the spoken words the label comes from (provenance; never silently corrected)
    label_transform: str
    start: float  # the beat's first spoken word
    end: float  # the beat's last spoken word
    enter_s: float  # duration of the transition INTO this state
    transition_in: str  # rise | depth_push
    rise_dy: float  # first state only: how far below its rest position the layers start (share of the explainer height)
    explainer: Rect
    speaker: StateSpeaker
    elements: list[StateElement]
    marks: list[StateMark]  # abstract, unlabelled subordinate marks (the same count in every state; [] = none)
    detail_labels: list[str]  # filled only with user-verified wording; empty = abstract marks
    background_shift: float  # 0..1 background light response in this state


class Provenance(BaseModel):
    style_dna_id: str = ""
    style_source: str = "neutral"  # approved_refs | neutral
    brand_name: str = "default"
    brand_source: str = "neutral"  # profile | draft | neutral
    reasons: list[str] = Field(default_factory=list)  # why this moment / why this treatment (shown to the user)
    trigger_kind: str = ""
    trigger_score: float = 0.0


class AdvancedShotSpec(BaseModel):
    spec_version: int = SPEC_VERSION
    renderer: str = "pillow"  # backend id: the locked backend is the one that renders the final shot
    frame: tuple[int, int] = (1080, 1920)
    fps: int = 30
    rtl: bool = True
    headline: str
    beats: list[Beat]
    layout: SpeakerLayout
    explainer: Rect
    typography: Typography = Field(default_factory=Typography)
    style: StyleTokens = Field(default_factory=StyleTokens)
    motion: MotionSpec
    provenance: Provenance = Field(default_factory=Provenance)
    extra: dict[str, Any] = Field(default_factory=dict)
    states: list[AdvancedVisualState] = Field(default_factory=list)  # empty = the exact Phase A behaviour

    @property
    def window(self) -> tuple[float, float]:
        return self.motion.entry_start, self.motion.exit_end


__all__ = [
    "COMPOSITION_MULTI_STATE",
    "ELEMENT_FORMS",
    "ELEMENT_ROLES",
    "ICON_NONE",
    "ICON_NUMBER",
    "ROLE_ACTIVE",
    "ROLE_PREVIOUS",
    "ROLE_UPCOMING",
    "SPEAKER_MODES",
    "SPEC_VERSION",
    "TRANSITIONS",
    "TREATMENT_TYPE",
    "AdvancedShotSpec",
    "AdvancedVisualState",
    "Beat",
    "MotionSpec",
    "Provenance",
    "Rect",
    "SpeakerLayout",
    "StateElement",
    "StateMark",
    "StateSpeaker",
    "StyleTokens",
    "Typography",
]
