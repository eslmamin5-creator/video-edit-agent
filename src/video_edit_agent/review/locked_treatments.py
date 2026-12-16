"""Locked Treatment Specs (Phase 1.5.3): the approved visual recipe of a major treatment.

Approval used to preserve only status, text and timing; the final renderer then re-derived the
look (font size, placement, camera, occlusion) from generic defaults, so the render drifted from
the micro-preview the user actually approved. A `LockedTreatment` freezes the recipe the approved
preview was rendered with. The final render consumes it directly; discovery only fills gaps no lock
owns, and a lock that cannot be honoured fails loudly (`LockedTreatmentFidelityError`) instead of
silently degrading into a different treatment.

Nothing here is client-specific: the recipe values live in the project's own lock file
(`<review dir>/locked_treatments.json`), never in this module.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from video_edit_agent.advanced import label_safety
from video_edit_agent.advanced.spec import (
    COMPOSITION_MULTI_STATE,
    ELEMENT_FORMS,
    ELEMENT_ROLES,
    ROLE_ACTIVE,
    SPEAKER_MODES,
    TRANSITIONS,
    AdvancedShotSpec,
)
from video_edit_agent.advanced.spec import TREATMENT_TYPE as TREATMENT_ADVANCED
from video_edit_agent.creative.models import DynamicCreativeScene

LOCK_FILENAME = "locked_treatments.json"
RENDERER_VERSION = "1.5.3"
SCHEMA_VERSION = 1

TREATMENT_HEADLINE = "lower_subject_semantic"
TREATMENT_BEHIND = "behind_subject_text"
TREATMENT_DYNAMIC = "dynamic_creative_scene"
LOCKABLE_TREATMENTS = (TREATMENT_HEADLINE, TREATMENT_BEHIND, TREATMENT_ADVANCED, TREATMENT_DYNAMIC)

APPROVED = "approved"
PENDING = "pending_review"
REJECTED = "rejected"
INVALIDATED = "invalidated"

BEHIND_LAYER_ORDER = ("base_video", "text_graphic", "subject_cutout", "captions")
HEADLINE_LAYER_ORDER = ("base_video", "captions", "headline")

FIDELITY_ERROR_CODE = "LOCKED_TREATMENT_FIDELITY_ERROR"


class LockedTreatmentFidelityError(RuntimeError):
    """A locked treatment cannot be reproduced faithfully; the render must not fall back silently."""

    def __init__(self, treatment_id: str, problems: Sequence[str]):
        self.treatment_id, self.problems = treatment_id, list(problems)
        super().__init__(f"{FIDELITY_ERROR_CODE}: {treatment_id}: " + "; ".join(self.problems))


# --------------------------------------------------------------------------
# Subtype recipes
# --------------------------------------------------------------------------


class HeadlineRecipe(BaseModel):
    """`lower_subject_semantic`: a headline above the speaker + a lower_subject camera move."""

    font_family: str = ""
    font_px: int
    font_weight: str = "bold"
    y_px: float  # top of the headline line box (ASS \an8), frame pixels
    alignment: str = "top_center"
    text_position: str = "top"
    slide_px: float = 14.0
    settle_from: float = 0.94
    fade_in: tuple[float, float]  # timeline seconds
    fade_out: tuple[float, float]
    caption_role: str = "reduced"
    caption_reduction_window: tuple[float, float]  # captions are reduced only inside this window
    caption_reduction_scale: float | None = None  # None = the standard REDUCED behaviour
    # camera: base -> lower_subject (t0..t1) -> hold (t1..t2) -> reset_to_base (t2..t3)
    camera_owner: str = "composition"
    camera_state: str = "lower_subject"
    changes: tuple[float, float, float, float]
    geometry: dict[str, Any]  # LowerSubjectGeometry.model_dump()
    zoom: float
    anchor_x: float
    anchor_y: float
    face_box: tuple[float, float, float, float] | None = None
    head_top: float | None = None
    text_bbox: tuple[float, float, float, float] | None = None  # normalized (x0, y0, x1, y1) of the headline ink
    layer_order: tuple[str, ...] = HEADLINE_LAYER_ORDER

    @property
    def entry_duration(self) -> float:
        return round(self.changes[1] - self.changes[0], 3)

    @property
    def hold_duration(self) -> float:
        return round(self.changes[2] - self.changes[1], 3)

    @property
    def reset_duration(self) -> float:
        return round(self.changes[3] - self.changes[2], 3)


class BehindSubjectRecipe(BaseModel):
    """`behind_subject_text`: keyword text drawn behind the speaker via a refined subject cutout."""

    font_family: str = ""
    font_px: int
    font_weight: str = "bold"
    lines: tuple[str, ...]
    center_x: float
    center_y: float
    bounds: tuple[float, float, float, float]  # x0, y0, x1, y1 in frame pixels
    color: str
    opacity: float = 1.0
    outline: dict[str, Any] | None = None
    shadow: str = ""
    enter_sec: float = 0.0
    exit_sec: float = 0.0
    alignment: str = "center"
    caption_role: str = "normal"
    mask_mode: str = "subject_cutout_refined"
    layer_order: tuple[str, ...] = BEHIND_LAYER_ORDER
    occlusion: dict[str, Any] = Field(default_factory=dict)  # the measured visible/occluded relationship
    phrase_timing: dict[str, Any] = Field(default_factory=dict)
    legibility: dict[str, Any] = Field(default_factory=dict)
    camera_owner: str = "base"
    camera_state: str = "base"
    zoom: float = 1.0
    anchor_x: float = 0.5
    anchor_y: float = 0.3
    slot: int | None = None


class LockedTreatment(BaseModel):
    treatment_id: str
    treatment_type: str
    approval_status: str = PENDING
    text: str
    source_segment_ids: list[int] = Field(default_factory=list)
    start: float
    end: float
    headline: HeadlineRecipe | None = None
    behind: BehindSubjectRecipe | None = None
    advanced: AdvancedShotSpec | None = None  # v0.2.4 `advanced_explainer_shot` recipe (omitted from JSON when unused)
    dynamic: DynamicCreativeScene | None = None  # v0.2.4 Phase C generated scene (omitted from JSON when unused)
    brand_tokens: dict[str, Any] = Field(default_factory=dict)
    renderer_version: str = RENDERER_VERSION
    locked_from_preview: bool = True
    locked_preview_path: str = ""
    locked_preview_sha256: str = ""
    preview_timeline_start: float = 0.0  # timeline second at which the approved preview clip starts
    locked_at: str = ""
    revision: int = 1
    draft_of: str | None = None  # the approved lock a pending draft would replace
    notes: list[str] = Field(default_factory=list)

    @property
    def recipe(self) -> HeadlineRecipe | BehindSubjectRecipe | AdvancedShotSpec | DynamicCreativeScene | None:
        if self.treatment_type == TREATMENT_ADVANCED:
            return self.advanced
        if self.treatment_type == TREATMENT_DYNAMIC:
            return self.dynamic
        return self.headline if self.treatment_type == TREATMENT_HEADLINE else self.behind

    @property
    def is_active(self) -> bool:
        return self.approval_status == APPROVED

    def window(self) -> tuple[float, float]:
        return self.start, self.end


class LockStore(BaseModel):
    schema_version: int = SCHEMA_VERSION
    locks: list[LockedTreatment] = Field(default_factory=list)
    history: list[LockedTreatment] = Field(default_factory=list)  # earlier approved versions, oldest first ("undo")

    def get(self, treatment_id: str) -> LockedTreatment | None:
        return next((lk for lk in self.locks if lk.treatment_id == treatment_id), None)

    def active(self, treatment_type: str | None = None) -> list[LockedTreatment]:
        """Approved locks only: pending drafts and rejected/invalidated locks never render."""
        return [lk for lk in self.locks if lk.is_active and (treatment_type is None or lk.treatment_type == treatment_type)]

    def owned_windows(self) -> list[tuple[float, float]]:
        return [lk.window() for lk in self.active()]

    def owns(self, start: float, end: float) -> bool:
        return any(s < end and start < e for s, e in self.owned_windows())


# --------------------------------------------------------------------------
# Persistence (canonical location, deterministic bytes)
# --------------------------------------------------------------------------


def lock_path(review_dir: Path) -> Path:
    return Path(review_dir) / LOCK_FILENAME


def serialize(store: LockStore) -> str:
    ordered = LockStore(locks=sorted(store.locks, key=lambda lk: (lk.start, lk.treatment_id)), history=list(store.history))
    data = ordered.model_dump(mode="json")
    if not data.get("history"):
        data.pop("history", None)  # a project that never revised keeps the exact bytes it always had
    for entry in [*data.get("locks", []), *data.get("history", [])]:
        if entry.get("advanced") is None:
            entry.pop("advanced", None)  # v0.2.3 lock files stay byte-identical
        if entry.get("dynamic") is None:
            entry.pop("dynamic", None)  # Phase A/B lock files stay byte-identical
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def save_locks(review_dir: Path, store: LockStore) -> Path:
    path = lock_path(review_dir)
    text = serialize(store)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return path  # idempotent: an unchanged store is never rewritten
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def load_locks(review_dir: Path) -> LockStore:
    path = lock_path(review_dir)
    if not path.exists():
        return LockStore()
    return LockStore.model_validate_json(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# --------------------------------------------------------------------------
# Lifecycle: approve -> lock, edit -> pending_review, reject -> invalidated
# --------------------------------------------------------------------------


def approve_from_preview(
    store: LockStore, lock: LockedTreatment, preview_path: Path | str, *, now: str | None = None,
) -> LockedTreatment:
    """The user approved the micro-preview rendered from `lock`'s recipe: freeze it. Approval REPLACES any earlier
    lock (or pending draft) of the same treatment id, so the approved state and the recipe cannot drift apart."""
    stamped = lock.model_copy(update={
        "approval_status": APPROVED, "locked_from_preview": True, "locked_preview_path": str(preview_path),
        "locked_preview_sha256": _sha256(Path(preview_path)), "locked_at": now or _now(), "draft_of": None,
        "renderer_version": RENDERER_VERSION,
    })
    previous = store.get(lock.treatment_id)
    if previous is not None:
        ignore = {"revision", "locked_at", "notes"}
        if previous.is_active and previous.model_dump(exclude=ignore) == stamped.model_dump(exclude=ignore):
            return previous  # re-approving an identical recipe changes nothing (idempotent)
        stamped.revision = previous.revision + 1
        if previous.is_active:
            store.history.append(previous)
    store.locks = [lk for lk in store.locks if lk.treatment_id != lock.treatment_id] + [stamped]
    return stamped


def edit_lock(store: LockStore, treatment_id: str, mutate: Callable[[LockedTreatment], None]) -> LockedTreatment:
    """A revision of a locked treatment. The approval is invalidated immediately: the edited draft is
    `pending_review` and cannot render until a fresh preview of it is approved."""
    current = store.get(treatment_id)
    if current is None:
        raise KeyError(f"no locked treatment {treatment_id!r}")
    draft = current.model_copy(deep=True)
    if current.is_active:
        store.history.append(current)  # the approved version stays recoverable until a new one is approved
    mutate(draft)
    draft.approval_status, draft.draft_of = PENDING, current.locked_preview_sha256 or current.locked_preview_path or "lock"
    draft.locked_at = ""
    draft.notes = [*draft.notes, f"revision of rev {current.revision}"]
    store.locks = [lk for lk in store.locks if lk.treatment_id != treatment_id] + [draft]
    return draft


def reject(store: LockStore, treatment_id: str) -> LockedTreatment:
    """A rejected preview invalidates the lock: nothing of it may render."""
    current = store.get(treatment_id)
    if current is None:
        raise KeyError(f"no locked treatment {treatment_id!r}")
    updated = current.model_copy(update={"approval_status": REJECTED, "locked_at": ""})
    store.locks = [lk for lk in store.locks if lk.treatment_id != treatment_id] + [updated]
    return updated


def undo(store: LockStore, treatment_id: str) -> LockedTreatment:
    """Back to the previous approved version: any pending draft is dropped and the last approved version is restored
    (its approved preview is still on disk, so the restored lock is exactly what the user approved earlier)."""
    earlier = [lk for lk in store.history if lk.treatment_id == treatment_id]
    if not earlier:
        raise KeyError(f"no earlier version of {treatment_id!r}")
    restored = earlier[-1]
    store.history.remove(restored)
    store.locks = [lk for lk in store.locks if lk.treatment_id != treatment_id] + [restored]
    return restored


# --------------------------------------------------------------------------
# Revision requests ("bigger headline", "lower it", ...): a draft recipe change, never raw JSON
# --------------------------------------------------------------------------

Operation = Literal[
    "scale_font", "shift_y", "to_behind_subject", "scale_zoom", "remove_motion", "extend_hold", "approve", "undo", "recenter",
]

_REVISION_RULES: tuple[tuple[Operation, float, re.Pattern[str]], ...] = (
    ("approve", 0.0, re.compile(r"اعتمد|اعتمدها|approve", re.IGNORECASE)),
    ("undo", 0.0, re.compile(r"ارجع\s*(ل)?\s*(ال)?نسخ|النسخ[ةه]\s*(اللي\s*)?قبل|undo|previous\s+version", re.IGNORECASE)),
    ("recenter", 0.0, re.compile(r"(رجع|ارجع|خلي).*(ال)?(منتصف|نص\s*الشاشة)|re-?center|center\s+(the\s+)?speaker", re.IGNORECASE)),
    ("remove_motion", 0.0, re.compile(r"شيل\s*الحرك|remove\s+(the\s+)?(motion|move)|no\s+motion", re.IGNORECASE)),
    ("to_behind_subject", 0.0, re.compile(r"behind[\s-]*subject|ورا\s*(ال)?(شخص|متحدث)", re.IGNORECASE)),
    ("scale_zoom", 0.5, re.compile(r"خفف\s*(ال)?\s*(zoom|زوم)|less\s+zoom|reduce\s+(the\s+)?zoom", re.IGNORECASE)),
    ("scale_zoom", 1.5, re.compile(r"زود\s*(ال)?\s*(zoom|زوم)|more\s+zoom|increase\s+(the\s+)?zoom", re.IGNORECASE)),
    ("extend_hold", 1.0, re.compile(r"النص\s*أطول|خلي\s*النص\s*أطول|longer\s+(text|hold)|hold\s+longer", re.IGNORECASE)),
    ("scale_font", 1.2, re.compile(r"كبر|أكبر|bigger|larger|increase\s+(the\s+)?(size|font)", re.IGNORECASE)),
    ("scale_font", 0.85, re.compile(r"صغر|أصغر|smaller|decrease\s+(the\s+)?(size|font)", re.IGNORECASE)),
    ("shift_y", 0.03, re.compile(r"نزل|انزل|lower\s+it|move\s+down", re.IGNORECASE)),
    ("shift_y", -0.03, re.compile(r"طلع|فوق|move\s+up|raise", re.IGNORECASE)),
)


def parse_revision(request: str) -> tuple[Operation, float] | None:
    """Maps a short user request (Arabic dialect or English) to one recipe operation and its amount."""
    for op, amount, pattern in _REVISION_RULES:
        if pattern.search(request):
            return op, amount
    return None


def apply_revision(store: LockStore, treatment_id: str, request: str, *, frame_height: int = 1920, frame_width: int = 1080) -> LockedTreatment:
    """Applies one revision request to the treatment's draft recipe. The result is `pending_review`: render a new
    micro-preview from it, then `approve_from_preview` (or `reject`)."""
    current = store.get(treatment_id)
    if current is not None and current.treatment_type == TREATMENT_ADVANCED:
        from video_edit_agent.advanced.revision import apply_advanced_revision

        return apply_advanced_revision(store, treatment_id, request)
    parsed = parse_revision(request)
    if parsed is None:
        raise ValueError(f"unrecognised revision request: {request!r}")
    op, amount = parsed
    if op == "approve":
        raise ValueError("approval needs the rendered preview: use approve_from_preview")
    if op == "undo":
        return undo(store, treatment_id)

    def mutate(lk: LockedTreatment) -> None:
        h, b = lk.headline, lk.behind
        if op == "scale_font":
            if h is not None:
                h.font_px = round(h.font_px * amount)
            if b is not None:
                b.font_px = round(b.font_px * amount)
        elif op == "shift_y":
            if h is not None:
                h.y_px = round(h.y_px + amount * frame_height, 3)
            if b is not None:
                dy = amount * frame_height
                b.center_y = round(b.center_y + dy, 1)
                b.bounds = (b.bounds[0], b.bounds[1] + dy, b.bounds[2], b.bounds[3] + dy)
        elif op == "scale_zoom" and h is not None:
            h.zoom = round(1.0 + (h.zoom - 1.0) * amount, 4)
            h.geometry = {**h.geometry, "zoom": h.zoom}
        elif op == "recenter":
            if h is not None:
                h.anchor_x = 0.5
                h.geometry = {**h.geometry, "anchor_x": 0.5}
            if b is not None:
                half = (b.bounds[2] - b.bounds[0]) / 2
                cx = frame_width / 2
                b.center_x = cx
                b.bounds = (cx - half, b.bounds[1], cx + half, b.bounds[3])
        elif op == "remove_motion" and h is not None:
            h.zoom, h.anchor_x = 1.0, 0.5
            h.geometry = {**h.geometry, "zoom": 1.0, "anchor_x": 0.5}
            h.camera_state = "base"
        elif op == "extend_hold":
            t0, t1, t2, t3 = h.changes if h is not None else (0, 0, 0, 0)
            if h is not None:
                h.changes = (t0, t1, round(t2 + amount, 3), round(t3 + amount, 3))
                h.fade_out = (round(h.fade_out[0] + amount, 3), round(h.fade_out[1] + amount, 3))
                h.caption_reduction_window = (h.caption_reduction_window[0], round(h.caption_reduction_window[1] + amount, 3))
                lk.end = round(lk.end + amount, 3)
            elif b is not None:
                b.exit_sec = round(b.exit_sec + amount, 3)
                lk.end = round(lk.end + amount, 3)
        elif op == "to_behind_subject":
            lk.notes.append("requested treatment change: behind_subject_text (needs a fresh placement preview)")

    return edit_lock(store, treatment_id, mutate)


# --------------------------------------------------------------------------
# Validation + consumption by the final renderer
# --------------------------------------------------------------------------


def validate_lock(lock: LockedTreatment, *, total_duration: float | None = None, frame_size: tuple[int, int] | None = None) -> list[str]:
    """Hard incompatibilities that make a lock impossible to reproduce. Empty list = renderable."""
    problems: list[str] = []
    if lock.treatment_type not in LOCKABLE_TREATMENTS:
        problems.append(f"unsupported treatment type {lock.treatment_type!r}")
    if not lock.text.strip():
        problems.append("locked text is empty")
    if lock.end <= lock.start:
        problems.append(f"locked window {lock.start}..{lock.end} is empty")
    if total_duration is not None and lock.end > total_duration + 0.05:
        problems.append(f"locked window ends at {lock.end} after the timeline ({total_duration:.2f}s)")
    r = lock.recipe
    if r is None:
        problems.append("locked recipe is missing for its treatment type")
        return problems
    if isinstance(r, DynamicCreativeScene):
        problems += _validate_dynamic(r, lock)
        if lock.locked_preview_path and lock.locked_preview_sha256 and not Path(lock.locked_preview_path).exists():
            problems.append(f"approved preview {lock.locked_preview_path} is missing (provenance broken)")
        return problems
    if isinstance(r, AdvancedShotSpec):
        problems += _validate_advanced(r, lock, total_duration)
        if lock.locked_preview_path and lock.locked_preview_sha256 and not Path(lock.locked_preview_path).exists():
            problems.append(f"approved preview {lock.locked_preview_path} is missing (provenance broken)")
        return problems
    if r.font_px <= 0:
        problems.append("locked font size is not positive")
    if isinstance(r, HeadlineRecipe):
        if not (r.changes[0] < r.changes[1] <= r.changes[2] < r.changes[3]):
            problems.append(f"camera timing {r.changes} is not ordered entry<hold<reset")
        if r.geometry.get("status", "ok") != "ok":
            problems.append("locked lower_subject geometry was rejected")
        if r.zoom < 1.0:
            problems.append("locked zoom is below 1.0")
        if frame_size is not None and not 0 <= r.y_px < frame_size[1]:
            problems.append(f"headline y {r.y_px} is outside the frame")
    else:
        if not r.lines or not any(ln.strip() for ln in r.lines):
            problems.append("locked behind-subject lines are empty")
        order = list(r.layer_order)
        if "subject_cutout" not in order or "text_graphic" not in order or order.index("subject_cutout") < order.index("text_graphic"):
            problems.append("layer order must draw the subject cutout above the text")
        x0, y0, x1, y1 = r.bounds
        if x1 <= x0 or y1 <= y0:
            problems.append("locked text bounds are empty")
        if frame_size is not None and (x0 < 0 or y0 < 0 or x1 > frame_size[0] or y1 > frame_size[1]):
            problems.append("locked text bounds leave the frame")
    if lock.locked_preview_path and lock.locked_preview_sha256 and not Path(lock.locked_preview_path).exists():
        problems.append(f"approved preview {lock.locked_preview_path} is missing (provenance broken)")
    return problems


def _validate_multi_state(spec: AdvancedShotSpec) -> list[str]:
    """Fail closed: a multi-state recipe must carry every state value itself; nothing is rebuilt from the planner."""
    import math

    problems: list[str] = []
    st = spec.states
    if not st:
        return ["multi_state composition has no persisted states"]
    if spec.renderer != "hyperframes":
        problems.append(f"multi-state shots lock only the hyperframes backend (locked: {spec.renderer!r})")
    if len(st) != len(spec.beats):
        problems.append(f"{len(st)} locked states for {len(spec.beats)} beats")
    m = spec.motion
    prev_start = -math.inf
    for i, s in enumerate(st):
        tag = f"state {i + 1}"
        if s.index != i:
            problems.append(f"{tag}: index {s.index} is out of order")
        if not s.label.strip():
            problems.append(f"{tag}: label is empty")
        if s.label_source not in ("derived", "verbatim", "user_verified"):
            problems.append(f"{tag}: unknown label source {s.label_source!r}")
        if s.transition_in not in TRANSITIONS:
            problems.append(f"{tag}: unknown transition {s.transition_in!r}")
        if not (s.start < s.end) or s.start <= prev_start:
            problems.append(f"{tag}: timing {s.start}-{s.end} is not ordered")
        if s.start < m.entry_start - 1e-6 or s.end > m.exit_end + 1e-6:
            problems.append(f"{tag}: timing leaves the shot window")
        prev_start = s.start
        if not (s.enter_s > 0 and math.isfinite(s.enter_s)):
            problems.append(f"{tag}: transition duration must be positive")
        for name, r in (("speaker", s.speaker.rect), ("explainer", s.explainer)):
            if r.w <= 0 or r.h <= 0 or r.x < 0 or r.y < 0 or r.right > 1.0001 or r.bottom > 1.0001:
                problems.append(f"{tag}: {name} region leaves the frame")
        sr, xr = s.speaker.rect, s.explainer
        if s.speaker.mode not in SPEAKER_MODES:
            problems.append(f"{tag}: unknown speaker mode {s.speaker.mode!r}")
        elif s.speaker.mode == "beside":
            if xr.right > sr.x + 1e-6 and sr.right > xr.x + 1e-6 and xr.bottom > sr.y + 1e-6 and sr.bottom > xr.y + 1e-6:
                problems.append(f"{tag}: explainer region overlaps the speaker")
        elif not (sr.x >= xr.x - 1e-6 and sr.y >= xr.y - 1e-6 and sr.right <= xr.right + 1e-6 and sr.bottom <= xr.bottom + 1e-6):
            problems.append(f"{tag}: inset speaker leaves the explainer field")
        if all(e.form in ELEMENT_FORMS for e in s.elements) and not label_safety.label_clear_of_speaker(spec, s):
            problems.append(f"{tag}: the primary label runs into the speaker's safe zone")
        if s.speaker.crop_zoom < 1.0 or not (0 <= s.speaker.crop_center_x <= 1 and 0 <= s.speaker.crop_center_y <= 1):
            problems.append(f"{tag}: speaker crop is invalid")
        if len(s.elements) != len(spec.beats):
            problems.append(f"{tag}: {len(s.elements)} layers for {len(spec.beats)} beats")
        active = [e for e in s.elements if e.role == ROLE_ACTIVE]
        if len(active) != 1 or (active and active[0].ref != i):
            problems.append(f"{tag}: exactly one active layer (its own) is required")
        for e in s.elements:
            vals = (e.opacity, e.scale, e.dx, e.dy, e.depth, e.rot_y, e.blur_px, e.emphasis)
            if e.role not in ELEMENT_ROLES or not all(math.isfinite(v) for v in vals) or e.scale <= 0 or not 0 <= e.opacity <= 1:
                problems.append(f"{tag}: layer {e.ref} has an invalid value")
            if e.form not in ELEMENT_FORMS or not (0 < e.w <= 1.0001 and 0 < e.h <= 1.0001):
                problems.append(f"{tag}: layer {e.ref} has an invalid form or size")
        if [e.ref for e in s.elements] != [e.ref for e in st[0].elements]:
            problems.append(f"{tag}: layer order differs from the first state")
        elif [(e.form, e.w, e.h) for e in s.elements] != [(e.form, e.w, e.h) for e in st[0].elements]:
            problems.append(f"{tag}: layer forms/sizes differ from the first state")
        if len(s.marks) != len(st[0].marks) or any(
            not all(math.isfinite(v) for v in (k.dx, k.dy, k.scale, k.opacity)) or k.scale <= 0 or not 0 <= k.opacity <= 1 for k in s.marks
        ):
            problems.append(f"{tag}: abstract marks are inconsistent")
        if s.detail_labels and len(s.detail_labels) > len(s.marks):
            problems.append(f"{tag}: more detail labels than marks")
        if not 0 <= s.background_shift <= 1:
            problems.append(f"{tag}: background shift is outside 0..1")
    return problems


def _validate_dynamic(scene: DynamicCreativeScene, lock: LockedTreatment) -> list[str]:
    """Structural checks only. Source/asset presence and hashes are verified against the content store at replay."""
    problems: list[str] = []
    if not scene.source_sha256:
        problems.append("locked scene has no persisted source hash")
    if not scene.recipe_hash or scene.recipe_hash != scene.compute_recipe_hash():
        problems.append("locked scene recipe hash does not match its contents")
    if scene.timeline_end <= scene.timeline_start:
        problems.append("locked scene window is empty")
    if (scene.timeline_start, scene.timeline_end) != (lock.start, lock.end):
        problems.append("locked scene window differs from the lock window")
    if scene.canvas_w <= 0 or scene.canvas_h <= 0 or scene.fps <= 0:
        problems.append("locked scene canvas is invalid")
    if scene.backend != "hyperframes":
        problems.append(f"unsupported scene backend {scene.backend!r}")
    return problems


def _validate_advanced(spec: AdvancedShotSpec, lock: LockedTreatment, total_duration: float | None) -> list[str]:
    problems: list[str] = []
    m = spec.motion
    if not (m.entry_start < m.entry_end <= m.exit_start < m.exit_end):
        problems.append(f"motion timing {m.entry_start}/{m.entry_end}/{m.exit_start}/{m.exit_end} is not ordered")
    multi = spec.extra.get("composition") == COMPOSITION_MULTI_STATE
    if spec.states and not multi:
        problems.append("locked states exist but the composition is not multi_state")
    if multi:
        problems += _validate_multi_state(spec)
    elif not spec.headline.strip():
        problems.append("locked headline is empty")
    if not 1 <= len(spec.beats) <= (6 if multi else 4) or any(not b.text.strip() for b in spec.beats):
        problems.append("locked supporting points must be 1-4 non-empty beats")
    if spec.typography.headline_px <= 0 or spec.typography.beat_px <= 0:
        problems.append("locked font size is not positive")
    for name, r in (("speaker", spec.layout.rect), ("explainer", spec.explainer)):
        if r.w <= 0 or r.h <= 0 or r.x < 0 or r.y < 0 or r.right > 1.0001 or r.bottom > 1.0001:
            problems.append(f"locked {name} region leaves the frame")
    if spec.explainer.right > spec.layout.rect.x + 1e-6:
        problems.append("explainer region overlaps the speaker")
    if total_duration is not None and m.exit_end > total_duration + 0.05:
        problems.append(f"locked shot ends at {m.exit_end} after the timeline ({total_duration:.2f}s)")
    return problems


def require_renderable(lock: LockedTreatment, **kwargs: Any) -> LockedTreatment:
    problems = validate_lock(lock, **kwargs)
    if not lock.is_active:
        problems.append(f"lock is {lock.approval_status}, not approved")
    if problems:
        raise LockedTreatmentFidelityError(lock.treatment_id, problems)
    return lock


def headline_composition(lock: LockedTreatment):
    """The lower_subject composition of a headline lock: its rows come from the locked geometry and times, with no
    discovery, no re-measurement and no re-ranking."""
    from video_edit_agent.direction.composition import (
        LowerSubjectComposition,
        LowerSubjectGeometry,
        _rows,
        hierarchy,
    )
    from video_edit_agent.direction.rhythm import RhythmPolicy

    r = lock.headline
    if lock.treatment_type != TREATMENT_HEADLINE or r is None:
        raise LockedTreatmentFidelityError(lock.treatment_id, ["not a headline lock"])
    geometry = LowerSubjectGeometry(**r.geometry)
    t0, t1, t2, t3 = r.changes
    return LowerSubjectComposition(
        start=t0, end=t3, rows=_rows(geometry, t0, t1, t2, t3, RhythmPolicy()), changes=[t0, t1, t2, t3], phrase=lock.text,
        phrase_start=lock.start, phrase_end=lock.end, headline_in=r.fade_in, headline_out=r.fade_out, geometry=geometry,
        hierarchy=hierarchy(), semantic_source="locked", approval_status=APPROVED,
    )


def shift_lock(lock: LockedTreatment, offset: float) -> LockedTreatment:
    """The same recipe with every timeline second moved by -`offset` (a preview clip that starts at `offset`)."""
    def sh(v: float) -> float:
        return round(v - offset, 3)

    out = lock.model_copy(deep=True)
    out.start, out.end = sh(lock.start), sh(lock.end)
    a = out.advanced
    if a is not None:
        m = a.motion
        for f in ("entry_start", "entry_end", "exit_start", "exit_end", "headline_start"):
            setattr(m, f, sh(getattr(m, f)))
        for b in a.beats:
            b.anchor_start, b.anchor_end = sh(b.anchor_start), sh(b.anchor_end)
        for s in a.states:
            s.start, s.end = sh(s.start), sh(s.end)
    h = out.headline
    if h is not None:
        h.fade_in, h.fade_out = (sh(h.fade_in[0]), sh(h.fade_in[1])), (sh(h.fade_out[0]), sh(h.fade_out[1]))
        h.caption_reduction_window = (sh(h.caption_reduction_window[0]), sh(h.caption_reduction_window[1]))
        h.changes = tuple(sh(v) for v in h.changes)  # type: ignore[assignment]
    return out


def headline_spec(lock: LockedTreatment):
    from video_edit_agent.captions.headline import HeadlineSpec

    r = lock.headline
    if r is None:
        raise LockedTreatmentFidelityError(lock.treatment_id, ["not a headline lock"])
    return HeadlineSpec(
        text=lock.text, y_px=r.y_px, fade_in=r.fade_in, fade_out=r.fade_out, font_px=r.font_px, slide_px=r.slide_px,
        settle_from=r.settle_from,
    )


def behind_subject_spec(lock: LockedTreatment):
    """The exact `AnimationSpec` the approved behind-subject preview was rendered from."""
    from video_edit_agent.core.schemas import AnimationKind, AnimationSpec

    r = lock.behind
    if lock.treatment_type != TREATMENT_BEHIND or r is None:
        raise LockedTreatmentFidelityError(lock.treatment_id, ["not a behind-subject lock"])
    payload = {
        "lines": list(r.lines), "fontPx": r.font_px, "centerX": r.center_x, "centerY": r.center_y, "color": r.color,
        "opacity": r.opacity, "outline": r.outline, "shadow": r.shadow, "enterSec": r.enter_sec, "exitSec": r.exit_sec,
        "slot": r.slot, "phrase_timing": r.phrase_timing,
        "placement": {"lines": list(r.lines), "font_px": r.font_px, "bounds": list(r.bounds), **r.occlusion},
        "legibility": r.legibility, "decision": "behind_subject", "locked_treatment": lock.treatment_id,
    }
    return AnimationSpec(
        kind=AnimationKind.BEHIND_TEXT, timeline_start=lock.start, timeline_end=lock.end, text=lock.text, behind_subject=True,
        extra=payload,
    )


def locks_for_render(review_dir: Path, *, total_duration: float | None = None, frame_size: tuple[int, int] | None = None) -> list[LockedTreatment]:
    """The approved locks of a project, each verified renderable (raises `LockedTreatmentFidelityError` otherwise)."""
    return [require_renderable(lk, total_duration=total_duration, frame_size=frame_size) for lk in load_locks(review_dir).active()]


__all__ = [
    "APPROVED",
    "FIDELITY_ERROR_CODE",
    "INVALIDATED",
    "LOCK_FILENAME",
    "PENDING",
    "REJECTED",
    "TREATMENT_ADVANCED",
    "TREATMENT_DYNAMIC",
    "BehindSubjectRecipe",
    "HeadlineRecipe",
    "LockStore",
    "LockedTreatment",
    "LockedTreatmentFidelityError",
    "apply_revision",
    "approve_from_preview",
    "behind_subject_spec",
    "edit_lock",
    "headline_composition",
    "headline_spec",
    "load_locks",
    "lock_path",
    "locks_for_render",
    "parse_revision",
    "reject",
    "require_renderable",
    "save_locks",
    "serialize",
    "shift_lock",
    "undo",
    "validate_lock",
]
