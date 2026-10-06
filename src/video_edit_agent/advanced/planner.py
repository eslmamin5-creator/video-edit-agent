"""Turn an eligible candidate into a concrete `AdvancedShotSpec`.

Nothing here is video specific: geometry comes from the measured face box, type size from StyleDNA, colours from
the resolved brand (or neutral defaults), and every time from transcript word timing.
"""
from __future__ import annotations

import colorsys

from video_edit_agent.advanced import label_safety
from video_edit_agent.advanced.brand_input import BrandResolution
from video_edit_agent.advanced.eligibility import KIND_CONTRAST, KIND_MULTI_STATE, Candidate
from video_edit_agent.advanced.spec import (
    COMPOSITION_LAYERS,
    COMPOSITION_LIST,
    COMPOSITION_MULTI_STATE,
    ICON_NONE,
    ICON_NUMBER,
    ROLE_ACTIVE,
    ROLE_PREVIOUS,
    ROLE_UPCOMING,
    AdvancedShotSpec,
    AdvancedVisualState,
    MotionSpec,
    Provenance,
    Rect,
    SpeakerLayout,
    StateElement,
    StateMark,
    StateSpeaker,
    StyleTokens,
    Typography,
)
from video_edit_agent.advanced.style_dna import StyleDNA, typography_to_px

Box = tuple[float, float, float, float]

# Motion character from StyleDNA -> (entry seconds, beat entrance seconds, easing name)
_MOTION = {
    "calm": (0.95, 0.60, "ease_in_out_cubic"),
    "medium": (0.70, 0.42, "ease_in_out_cubic"),
    "fast": (0.50, 0.28, "ease_out_cubic"),
}
_EASING = {"smooth": None, "snappy": "ease_out_cubic", "springy": "ease_out_back"}
_RADIUS = {"sharp": 10, "soft": 30, "round": 52}

SPEAKER_W = 0.45  # card width (share of canvas); the explainer takes the rest minus gutters
GUTTER = 0.04
CARD_Y, CARD_H = 0.13, 0.74
# contrast: a wider, shorter speaker panel (room for hands/shoulders) with the explainer layers tucked behind it
CONTRAST_SPEAKER_W, CONTRAST_CARD_Y, CONTRAST_CARD_H = 0.55, 0.20, 0.60
CONTRAST_MAX_ZOOM = 1.25
CONTRAST_EXPLAINER_X, CONTRAST_EXPLAINER_W = 0.035, 0.50


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, round(c))) for c in rgb))


def _luma(h: str) -> float:
    r, g, b = (c / 255 for c in _hex_to_rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _shade(h: str, factor: float) -> str:
    r, g, b = _hex_to_rgb(h)
    return _rgb_to_hex((r * factor, g * factor, b * factor))


def _mix(a: str, b: str, p: float) -> str:
    ra, rb = _hex_to_rgb(a), _hex_to_rgb(b)
    return _rgb_to_hex(tuple(x + (y - x) * p for x, y in zip(ra, rb)))


def _is_vivid(h: str) -> bool:
    r, g, b = (c / 255 for c in _hex_to_rgb(h))
    _, s, v = colorsys.rgb_to_hsv(r, g, b)
    return s > 0.35 and v > 0.45


def _secondary(candidate: str | None, base: str, accent: str) -> str:
    """Glass-border / glow colour: the brand secondary when it is a vivid colour, else a lifted tint of the base."""
    if candidate and _is_vivid(candidate) and candidate.upper() != accent.upper():
        return candidate
    return _mix(base, "#FFFFFF", 0.42)


def style_tokens(brand: BrandResolution, dna: StyleDNA) -> StyleTokens:
    """Colours: brand first; else the vivid colour measured in the approved references; else a neutral blue."""
    c = brand.brand.colors
    base = c.primary if _luma(c.primary) < 0.35 else "#0E1117"
    if base.upper() in ("#111111", "#000000"):
        base = "#10141C"  # a pure-black card reads as a hole; keep a hint of blue-grey
    accent = c.accent or next((p for p in dna.palette if _is_vivid(p)), None) or "#4C9AFF"
    if brand.brand.colors.accent is None and brand.source == "neutral" and dna.source != "refs":
        accent = "#4C9AFF"
    bg2 = _mix(base, "#FFFFFF", 0.09)
    return StyleTokens(
        background=base, background_2=bg2, text="#FFFFFF", muted=_mix("#FFFFFF", base, 0.35), accent=accent,
        secondary=_secondary(c.secondary, base, accent),
        card_fill=_mix(base, "#FFFFFF", 0.14), card_radius_px=dna.card_radius_px or _RADIUS.get(dna.card_radius, 30),
        card_border_px=0 if dna.borders_shadows in ("none", "shadow") else 3,
        icon_style=ICON_NUMBER if dna.uses_icons else ICON_NONE, connector=dna.uses_diagrams,
    )


def face_safe_crop(
    face: Box | None, src_size: tuple[int, int], card_aspect: float, headroom: float = 0.14, max_zoom: float = 1.6,
) -> tuple[float, float, float]:
    """(crop_center_x, crop_center_y, zoom) of the source crop that fills a card of `card_aspect` (w/h).

    The crop keeps the whole face with `headroom` of the crop height above the head; "deliberate scale" -- the
    speaker is framed tighter (zoom up to 1.6x) so the face stays a readable head-and-shoulders, not a distant figure.
    """
    sw, sh = src_size
    if face is None:
        return 0.5, 0.5, 1.0
    fx, fy, fw, fh = face
    zoom = min(max(0.21 / max(fh, 1e-3), 1.0), max_zoom)
    crop_h = sh / zoom
    crop_w = min(crop_h * card_aspect, sw)
    crop_h = crop_w / card_aspect
    zoom = sh / crop_h
    cwn, chn = crop_w / sw, crop_h / sh
    top = fy - headroom * chn
    cy = min(max(top + chn / 2, chn / 2), 1 - chn / 2)
    cx = min(max(fx + fw / 2, cwn / 2), 1 - cwn / 2)
    return round(cx, 4), round(cy, 4), round(zoom, 3)


def contrast_layout(
    face: Box | None, src_size: tuple[int, int], frame: tuple[int, int],
) -> tuple[Rect, Rect, tuple[float, float, float]]:
    """(speaker rect, explainer rect, (crop_x, crop_y, zoom)) of a contrast shot."""
    W, H = frame
    speaker = Rect(x=round(1 - CONTRAST_SPEAKER_W - 0.03, 4), y=CONTRAST_CARD_Y, w=CONTRAST_SPEAKER_W, h=CONTRAST_CARD_H)
    explainer = Rect(x=CONTRAST_EXPLAINER_X, y=CONTRAST_CARD_Y, w=CONTRAST_EXPLAINER_W, h=CONTRAST_CARD_H)
    aspect = (speaker.w * W) / (speaker.h * H)
    return speaker, explainer, face_safe_crop(face, src_size, aspect, max_zoom=CONTRAST_MAX_ZOOM)


def polish_contrast_layout(spec: AdvancedShotSpec) -> AdvancedShotSpec:
    """Visual-polish revision of an existing contrast spec: only geometry/border change; beats, window, timing,
    style tokens and provenance are untouched."""
    base = spec.extra.get("base_size") or list(spec.frame)
    speaker, explainer, (cx, cy, zoom) = contrast_layout(spec.layout.face_box, (base[0], base[1]), spec.frame)
    spec.layout.rect, spec.explainer = speaker, explainer
    spec.layout.crop_center_x, spec.layout.crop_center_y, spec.layout.crop_zoom = cx, cy, zoom
    spec.layout.border_px = 2
    return spec


# multi-state: a focused -> detailed -> broad progression. Each state is a different SPATIAL SCALE, not another card:
#   first  = "focus":   a compact explainer field holding one primary surface; the speaker is the larger beside card
#   middle = "detail":  the field unfolds into a richer system (abstract marks around it); the earlier surface recedes
#                       to a small chip; the speaker counter-moves smaller
#   last   = "broad":   the field widens to the full width (zoom out); the system and the first surface are nested
#                       smaller inside it; the speaker becomes an inset card inside the field
MS_BACKGROUND = (0.25, 0.55, 0.85)
MS_MAX_ZOOM = 1.25
MS_N_MARKS = 3
# state layouts (normalized canvas): explainer field, speaker mode + rect
_MS_FOCUS = {"explainer": Rect(x=0.04, y=0.27, w=0.47, h=0.46), "mode": "beside", "speaker": Rect(x=0.545, y=0.17, w=0.43, h=0.66)}
_MS_DETAIL = {"explainer": Rect(x=0.03, y=0.20, w=0.55, h=0.60), "mode": "beside", "speaker": Rect(x=0.61, y=0.24, w=0.36, h=0.52)}
_MS_BROAD = {"explainer": Rect(x=0.03, y=0.17, w=0.94, h=0.66), "mode": "inset", "speaker": Rect(x=0.61, y=0.25, w=0.33, h=0.50)}
# natural surface size (share of the explainer rect) per form
_MS_FORM_SIZE = {"focus": (0.94, 0.56), "system": (0.94, 0.70), "context": (1.0, 1.0)}
# abstract marks (centre-relative to the explainer rect): collapsed at the system's core -> arc around it -> nested with it
_MS_MARKS_CORE = [(0.0, 0.08)] * MS_N_MARKS
_MS_MARKS_DETAIL = [(0.04, -0.05), (-0.26, 0.28), (0.32, 0.30)]
_MS_MARKS_BROAD = [(-0.22, -0.10), (-0.34, 0.10), (-0.10, 0.10)]


def _ms_form(j: int, n: int) -> str:
    return "focus" if j == 0 else "context" if j == n - 1 else "system"


def _ms_layout(i: int, n: int) -> dict:
    return _MS_FOCUS if i == 0 else _MS_BROAD if i == n - 1 else _MS_DETAIL


def _ms_elements(n: int, active: int, k: float = 1.0) -> list[StateElement]:
    """Layers of one state; `k` scales depth and tilt (StyleDNA: a flat reference style gets less of both)."""
    broad = active == n - 1 and n > 1
    out: list[StateElement] = []
    for j in range(n):
        form = _ms_form(j, n)
        w, h = _MS_FORM_SIZE[form]
        base = {"ref": j, "form": form, "w": w, "h": h}
        if j == active:
            if form == "context":  # the widest field: arrives slightly large and settles (the zoom-out)
                out.append(StateElement(**base, role=ROLE_ACTIVE, opacity=1.0, scale=1.0, dx=0.0, dy=0.0, depth=-20.0 * k,
                                        rot_y=0.0, blur_px=0.0, emphasis=1.0))
            else:
                out.append(StateElement(**base, role=ROLE_ACTIVE, opacity=1.0, scale=1.0, dx=0.0, dy=0.0 if form == "focus" else 0.08,
                                        depth=30.0 * k, rot_y=-6.0 * k, blur_px=0.0, emphasis=1.0))
        elif j < active:  # earlier states stay visible as nested provenance, receding in depth
            if form == "focus":
                pos = (-0.38, -0.34, 0.24) if broad else (-0.27, -0.40, 0.40)
            else:  # an earlier system, nested inside the broad field
                pos = (-0.22, 0.02, 0.40)
            if form == "focus" and active - j > 1 and not broad:
                pos = (pos[0] + 0.2 * j, pos[1], pos[2])
            out.append(StateElement(**base, role=ROLE_PREVIOUS, opacity=0.5 if form == "focus" else 0.72, scale=pos[2], dx=pos[0], dy=pos[1],
                                    depth=-140.0 * k if form == "focus" else -60.0 * k, rot_y=-14.0 * k if form == "focus" else -8.0 * k,
                                    blur_px=2.8 if form == "focus" else 1.6, emphasis=0.0))
        else:  # upcoming text is never shown before it is spoken
            sc = 1.25 if form == "context" else 0.35  # the audience system grows out of the research node's core
            out.append(StateElement(**base, role=ROLE_UPCOMING, opacity=0.0, scale=sc, dx=0.0, dy=0.0,
                                    depth=-150.0 * k, rot_y=-10.0 * k, blur_px=2.8, emphasis=0.0))
    return out


def _ms_marks(i: int, n: int) -> list[StateMark]:
    if n < 3:
        return []
    if i == 0:
        return [StateMark(dx=x, dy=y, scale=0.3, opacity=0.0) for x, y in _MS_MARKS_CORE]
    if i == n - 1:
        return [StateMark(dx=x, dy=y, scale=0.45, opacity=0.8) for x, y in _MS_MARKS_BROAD]
    return [StateMark(dx=x, dy=y, scale=1.0, opacity=1.0) for x, y in _MS_MARKS_DETAIL]


def plan_multi_state(
    cand: Candidate, *, dna: StyleDNA, brand: BrandResolution, face: Box | None, src_size: tuple[int, int],
    frame: tuple[int, int] = (1080, 1920), fps: int = 30, renderer: str = "hyperframes",
    window_limit: tuple[float, float] | None = None,
) -> AdvancedShotSpec:
    """One persisted visual state per spoken beat. Timing comes from the candidate's word timing; every value a
    renderer needs is written into the states, so replay never re-plans."""
    W, H = frame
    n = len(cand.points)
    tokens = style_tokens(brand, dna)
    tokens.icon_style = ICON_NONE
    head_px, beat_px = typography_to_px(dna, H)
    fam = brand.brand.typography.arabic or (brand.brand.fonts[0] if brand.brand.fonts else "")
    entry_s, beat_enter, easing = _MOTION.get(dna.motion_speed, _MOTION["medium"])
    easing = _EASING.get(dna.easing_character) or easing
    lo = window_limit[0] if window_limit else 0.0
    entry_start = max(lo, cand.start - entry_s - 0.15)
    entry_end = entry_start + entry_s
    exit_start = cand.points[-1].end + 0.7
    exit_end = exit_start + entry_s
    if window_limit:
        exit_end = min(exit_end, window_limit[1])
        exit_start = min(exit_start, exit_end - 0.4)
    meta = cand.extra.get("states") or [{} for _ in cand.points]
    states: list[AdvancedVisualState] = []
    for i, p in enumerate(cand.points):
        lay = _ms_layout(i, n)
        rect = lay["speaker"].model_copy()  # the layout tables are shared constants: never mutate them
        cx, cy, zoom = face_safe_crop(face, src_size, (rect.w * W) / (rect.h * H), max_zoom=MS_MAX_ZOOM)
        m = meta[i] if i < len(meta) else {}
        states.append(AdvancedVisualState(
            index=i, label=p.label, label_source=m.get("label_source", "verbatim"),
            label_source_words=list(m.get("source_words", [])), label_transform=m.get("transform", "none"),
            start=round(p.start, 3), end=round(p.end, 3), enter_s=beat_enter if i == 0 else max(beat_enter, 0.9), transition_in="rise" if i == 0 else "zoom_out" if i == n - 1 else "unfold",
            rise_dy=0.35, explainer=lay["explainer"],
            speaker=StateSpeaker(mode=lay["mode"], rect=rect, crop_center_x=cx, crop_center_y=cy, crop_zoom=zoom),
            elements=_ms_elements(n, i, 1.0 if dna.depth_progression == "deepening" else 0.5), marks=_ms_marks(i, n), detail_labels=[],
            background_shift=MS_BACKGROUND[min(i, len(MS_BACKGROUND) - 1)],
        ))
    s0 = states[0]
    reasons = [f"trigger:{cand.kind}", f"points:{n}", f"span:{cand.start:.1f}-{cand.end:.1f}", f"score:{cand.score:.2f}"]
    spec = AdvancedShotSpec(
        renderer=renderer, frame=frame, fps=fps, rtl=True, headline="", beats=cand.beats(),
        layout=SpeakerLayout(
            side="right", rect=s0.speaker.rect, crop_center_x=s0.speaker.crop_center_x, crop_center_y=s0.speaker.crop_center_y,
            crop_zoom=s0.speaker.crop_zoom, face_box=face, headroom=0.14, corner_radius_px=tokens.card_radius_px,
            border_px=2 if tokens.card_border_px else 0, shadow=dna.borders_shadows in ("shadow", "both"),
        ),
        explainer=s0.explainer,
        typography=Typography(font_family=fam, headline_px=head_px, beat_px=beat_px, weight="bold", align=dna.text_alignment),
        style=tokens,
        motion=MotionSpec(
            entry_start=round(entry_start, 3), entry_end=round(entry_end, 3), exit_start=round(exit_start, 3),
            exit_end=round(exit_end, 3), easing=easing, headline_start=round(entry_start, 3), headline_enter_s=0.45,
            beat_enter_s=beat_enter,
        ),
        extra={"base_size": [src_size[0], src_size[1]], "composition": COMPOSITION_MULTI_STATE},
        provenance=Provenance(
            style_dna_id=dna.dna_id, style_source="approved_refs" if dna.source == "refs" else "neutral",
            brand_name=brand.brand.name, brand_source=brand.source, reasons=reasons, trigger_kind=cand.kind,
            trigger_score=cand.score,
        ),
        states=states,
    )
    # layout safety: the primary label keeps a safe zone around the speaker card (smallest adjustment, generic)
    for st_ in states:
        before = st_.speaker.rect.model_copy()
        if not label_safety.resolve_label_speaker(spec, st_):
            raise ValueError(f"state {st_.index + 1}: the primary label cannot be kept clear of the speaker card")
        r_ = st_.speaker.rect
        if (r_.w, r_.h) != (before.w, before.h):  # the card was trimmed: re-fit the face-safe crop to its new aspect
            st_.speaker.crop_center_x, st_.speaker.crop_center_y, st_.speaker.crop_zoom = face_safe_crop(
                face, src_size, (r_.w * W) / (r_.h * H), max_zoom=MS_MAX_ZOOM)
    spec.layout.rect = states[0].speaker.rect
    return spec


def plan_shot(
    cand: Candidate,
    *,
    dna: StyleDNA,
    brand: BrandResolution,
    face: Box | None,
    src_size: tuple[int, int],
    frame: tuple[int, int] = (1080, 1920),
    fps: int = 30,
    renderer: str = "pillow",
    window_limit: tuple[float, float] | None = None,
) -> AdvancedShotSpec:
    if cand.kind == KIND_MULTI_STATE:
        return plan_multi_state(cand, dna=dna, brand=brand, face=face, src_size=src_size, frame=frame, fps=fps,
                                renderer=renderer, window_limit=window_limit)
    W, H = frame
    speaker_rect = Rect(x=round(1 - SPEAKER_W - 0.03, 4), y=CARD_Y, w=SPEAKER_W, h=CARD_H)
    explainer = Rect(x=0.05, y=CARD_Y, w=round(speaker_rect.x - 0.05 - GUTTER, 4), h=CARD_H)
    card_aspect = (speaker_rect.w * W) / (speaker_rect.h * H)
    cx, cy, zoom = face_safe_crop(face, src_size, card_aspect)
    tokens = style_tokens(brand, dna)
    contrast = cand.kind == KIND_CONTRAST
    if contrast:
        speaker_rect, explainer, (cx, cy, zoom) = contrast_layout(face, src_size, frame)
    if contrast:
        tokens.icon_style = ICON_NONE  # a contrast is not an enumeration: no numbering
    head_px, beat_px = typography_to_px(dna, H)
    fam = brand.brand.typography.arabic or (brand.brand.fonts[0] if brand.brand.fonts else "")

    entry_s, beat_enter, easing = _MOTION.get(dna.motion_speed, _MOTION["medium"])
    easing = _EASING.get(dna.easing_character) or easing
    lo = window_limit[0] if window_limit else 0.0
    entry_start = max(lo, cand.start - entry_s - 0.15)
    entry_end = entry_start + entry_s
    last_end = cand.points[-1].end
    exit_start = last_end + (0.9 if contrast else 0.55)  # a contrast keeps moving after the last word
    exit_end = exit_start + entry_s
    if window_limit:
        exit_end = min(exit_end, window_limit[1])
        exit_start = min(exit_start, exit_end - 0.4)
    # the headline lands with the speaker move, never before the move has started
    headline_start = max(entry_start + 0.2 * entry_s, cand.start - 0.35)

    reasons = [
        f"trigger:{cand.kind}", f"points:{len(cand.points)}", f"span:{cand.start:.1f}-{last_end:.1f}",
        f"score:{cand.score:.2f}",
    ]
    return AdvancedShotSpec(
        renderer=renderer, frame=frame, fps=fps, rtl=True, headline=cand.headline, beats=cand.beats(),
        layout=SpeakerLayout(
            side="right", rect=speaker_rect, crop_center_x=cx, crop_center_y=cy, crop_zoom=zoom, face_box=face,
            headroom=0.14, corner_radius_px=tokens.card_radius_px, border_px=0 if not tokens.card_border_px else (2 if contrast else 3),
            shadow=dna.borders_shadows in ("shadow", "both"),
        ),
        explainer=explainer,
        typography=Typography(font_family=fam, headline_px=head_px, beat_px=beat_px, weight="bold", align=dna.text_alignment),
        style=tokens,
        motion=MotionSpec(
            entry_start=round(entry_start, 3), entry_end=round(entry_end, 3), exit_start=round(exit_start, 3),
            exit_end=round(exit_end, 3), easing=easing, headline_start=round(headline_start, 3),
            headline_enter_s=0.45, beat_enter_s=beat_enter,
        ),
        extra={"base_size": [src_size[0], src_size[1]],
               "composition": COMPOSITION_LAYERS if contrast else COMPOSITION_LIST},
        provenance=Provenance(
            style_dna_id=dna.dna_id, style_source="approved_refs" if dna.source == "refs" else "neutral",
            brand_name=brand.brand.name, brand_source=brand.source, reasons=reasons, trigger_kind=cand.kind,
            trigger_score=cand.score,
        ),
    )
