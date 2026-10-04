"""Natural-language revision of an advanced shot ("كبر العنوان", "خلي الحركة أهدى", ...). No JSON editing.

A revision goes through `edit_lock`, so the approval is invalidated at once: the draft is `pending_review`, a new
micro-preview must be rendered from it, and only approving THAT preview makes a new lock.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from video_edit_agent.advanced.eligibility import normalize
from video_edit_agent.advanced.planner import face_safe_crop
from video_edit_agent.advanced.spec import ICON_NONE, AdvancedShotSpec

_ORD = {"اول": 0, "اولي": 0, "تاني": 1, "ثاني": 1, "تانيه": 1, "ثانيه": 1, "تالت": 2, "ثالث": 2, "تالته": 2, "ثالثه": 2,
        "رابع": 3, "رابعه": 3, "first": 0, "second": 1, "third": 2, "fourth": 3, "1": 0, "2": 1, "3": 2, "4": 3}
MIN_SPEAKER_W, MAX_SPEAKER_W = 0.34, 0.60
STEP_W = 0.06


@dataclass
class Op:
    name: str
    apply: Callable[[AdvancedShotSpec, re.Match[str]], str]
    pattern: re.Pattern[str]


def _set_split(spec: AdvancedShotSpec, speaker_w: float) -> None:
    """Re-split the canvas between speaker and explainer and re-derive the face-safe crop for the new card shape."""
    r, e = spec.layout.rect, spec.explainer
    speaker_w = round(min(max(speaker_w, MIN_SPEAKER_W), MAX_SPEAKER_W), 4)
    right_edge = r.right
    r.w, r.x = speaker_w, round(right_edge - speaker_w, 4)
    e.w = round(max(r.x - 0.04 - e.x, 0.2), 4)
    W, H = spec.frame
    aspect = (r.w * W) / (r.h * H)
    bw, bh = spec.extra.get("base_size", [W, H])
    cx, cy, zoom = face_safe_crop(spec.layout.face_box, (bw, bh), aspect, spec.layout.headroom)
    if spec.layout.face_box is not None:
        spec.layout.crop_center_x, spec.layout.crop_center_y, spec.layout.crop_zoom = cx, cy, zoom


def _bigger_headline(spec: AdvancedShotSpec, _m: re.Match[str]) -> str:
    spec.typography.headline_px = round(spec.typography.headline_px * 1.2)
    return f"headline_px={spec.typography.headline_px}"


def _smaller_headline(spec: AdvancedShotSpec, _m: re.Match[str]) -> str:
    spec.typography.headline_px = max(round(spec.typography.headline_px / 1.2), 40)
    return f"headline_px={spec.typography.headline_px}"


def _bigger_speaker(spec: AdvancedShotSpec, _m: re.Match[str]) -> str:
    _set_split(spec, spec.layout.rect.w + STEP_W)
    return f"speaker_w={spec.layout.rect.w}"


def _wider_explainer(spec: AdvancedShotSpec, _m: re.Match[str]) -> str:
    _set_split(spec, spec.layout.rect.w - STEP_W)
    return f"speaker_w={spec.layout.rect.w}"


def _calmer(spec: AdvancedShotSpec, _m: re.Match[str]) -> str:
    m = spec.motion
    m.intensity = round(max(m.intensity * 0.6, 0.2), 3)
    m.easing = "ease_in_out_cubic"
    grow = 1.3
    d_in, d_out = (m.entry_end - m.entry_start) * grow, (m.exit_end - m.exit_start) * grow
    m.entry_end = round(m.entry_start + d_in, 3)
    m.exit_end = round(m.exit_start + d_out, 3)
    m.beat_enter_s = round(m.beat_enter_s * grow, 3)
    m.headline_enter_s = round(m.headline_enter_s * grow, 3)
    return f"intensity={m.intensity}"


def _livelier(spec: AdvancedShotSpec, _m: re.Match[str]) -> str:
    m = spec.motion
    m.intensity = round(min(m.intensity * 1.4, 2.0), 3)
    m.beat_enter_s = round(max(m.beat_enter_s * 0.75, 0.15), 3)
    return f"intensity={m.intensity}"


def _beat_faster(spec: AdvancedShotSpec, match: re.Match[str]) -> str:
    key = normalize(match.group("n"))
    idx = _ORD.get(key)
    if idx is None or idx >= len(spec.beats):
        raise ValueError(f"no such point: {match.group('n')!r}")
    spec.beats[idx].enter_s = round(max(spec.motion.beat_enter_s * 0.5, 0.12), 3)
    return f"beat{idx}.enter_s={spec.beats[idx].enter_s}"


def _faster_return(spec: AdvancedShotSpec, _m: re.Match[str]) -> str:
    m = spec.motion
    m.exit_end = round(m.exit_start + max((m.exit_end - m.exit_start) * 0.5, 0.2), 3)
    m.exit_stagger_s = round(m.exit_stagger_s * 0.5, 3)
    return f"exit={m.exit_end - m.exit_start:.2f}s"


def _drop_icons(spec: AdvancedShotSpec, _m: re.Match[str]) -> str:
    spec.style.icon_style = ICON_NONE
    return "icon_style=none"


_OPS: tuple[Op, ...] = (
    Op("beat_faster", _beat_faster, re.compile(
        r"(?:النقطه|نقطه|الخطوه|beat|point)\s*(?:ال)?(?P<n>اول\w*|تاني\w*|ثاني\w*|تالت\w*|ثالث\w*|رابع\w*|first|second|third|fourth|[1-4]).*(?:اسرع|faster|quicker)"
        r"|(?:اظهر|ظهر|تظهر|show).*(?:النقطه|نقطه)\s*(?:ال)?(?P<n2>اول\w*|تاني\w*|ثاني\w*|تالت\w*)?.*(?:اسرع)")),
    Op("beat_faster_en", _beat_faster, re.compile(
        r"(?:the\s+)?(?P<n>first|second|third|fourth)\s+(?:point|step|beat).*(?:faster|quicker)")),
    Op("faster_return", _faster_return, re.compile(
        r"(?:رجعني|رجع|ارجع|الرجوع|نرجع|back|return).*(?:fullscreen|full\s*screen|شاشه\s*كامله|كامل).*(?:اسرع|faster|quicker)"
        r"|(?:fullscreen|full\s*screen|شاشه\s*كامله).*(?:اسرع|faster)")),
    Op("calmer_motion", _calmer, re.compile(r"(?:الحركه|حركه|motion|animation).*(?:اهدي|اهدى|هاديه|اهدا|calmer|slower|softer|gentler)|(?:اهدي|اهدى).*(?:الحركه)")),
    Op("livelier_motion", _livelier, re.compile(r"(?:الحركه|حركه|motion|animation).*(?:اسرع|احلي|اقوي|faster|livelier|snappier)")),
    Op("drop_icon", _drop_icons, re.compile(r"(?:شيل|امسح|احذف|بدون|remove|delete|no)\s*(?:ال)?(?:ايقون\w*|رقم|ارقام|icons?|numbers?|badges?)")),
    Op("bigger_speaker", _bigger_speaker, re.compile(
        r"(?:خلي|خلى|make)?\s*(?:ال)?(?:متحدث|المتكلم|الشخص|speaker|me|him|her)\s*(?:ال)?(?:اكبر|bigger|larger)|كبر\s*(?:ال)?(?:متحدث|المتكلم|الشخص)")),
    Op("wider_explainer", _wider_explainer, re.compile(
        r"(?:وسع|وسعي|زود|كبر|widen|expand|enlarge)\s*(?:ال)?(?:مساحه|منطقه|area|region|space)?\s*(?:ال)?(?:شرح|explainer|graphic)"
        r"|(?:ال)?(?:شرح)\s*(?:ال)?(?:اوسع|اكبر)")),
    Op("smaller_headline", _smaller_headline, re.compile(r"(?:صغر|قلل)\s*(?:ال)?(?:عنوان|headline|title)|(?:ال)?عنوان\s*(?:ال)?اصغر|smaller\s+(?:headline|title)")),
    Op("bigger_headline", _bigger_headline, re.compile(
        r"(?:كبر|زود|اكبر|bigger|larger|increase)\s*(?:حجم\s*)?(?:ال)?(?:عنوان|headline|title)|(?:ال)?عنوان\s*(?:ال)?اكبر|(?:headline|title)\s*(?:bigger|larger)")),
)


def parse_advanced_revision(request: str) -> tuple[Op, re.Match[str]] | None:
    text = normalize_request(request)
    for op in _OPS:
        m = op.pattern.search(text)
        if m is not None:
            if op.name == "beat_faster" and m.groupdict().get("n") is None:
                n2 = m.groupdict().get("n2")
                if n2 is None:
                    continue
                m = re.compile(r"(?P<n>.+)").match(n2)  # type: ignore[assignment]
            return op, m  # type: ignore[return-value]
    return None


def normalize_request(request: str) -> str:
    """Letter-level normalisation only (alef/ya/ta-marbuta/tashkeel) so dialect spellings match; wording is untouched."""
    parts = re.split(r"(\s+)", request.strip())
    return "".join(p if p.isspace() else (normalize(p) or p) for p in parts).lower()


def apply_advanced_revision(store, treatment_id: str, request: str):
    """Draft revision of an advanced lock. Raises ValueError for requests the shot cannot express."""
    from video_edit_agent.review.locked_treatments import edit_lock

    parsed = parse_advanced_revision(request)
    if parsed is None:
        raise ValueError(f"unrecognised revision request: {request!r}")
    op, match = parsed
    notes: list[str] = []

    def mutate(lock) -> None:
        if lock.advanced is None:
            raise ValueError("lock has no advanced recipe")
        notes.append(op.apply(lock.advanced, match))

    draft = edit_lock(store, treatment_id, mutate)
    draft.notes = [*draft.notes, f"{op.name}: {notes[0] if notes else ''}"]
    return draft
