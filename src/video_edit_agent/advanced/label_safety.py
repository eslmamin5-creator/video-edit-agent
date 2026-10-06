"""Layout safety for the primary label of a multi-state shot: the active label must never run into the speaker card.

The renderer anchors each layer's label to a corner of its surface (`LABEL_ANCHOR`) and sizes it with `label_font_px`;
this module mirrors that geometry from the persisted state values only, so the planner can keep a safe zone around the
speaker and the lock validator (and a regression test) can prove the label never intersects it. Pure geometry: no
text, topic or asset knowledge.
"""
from __future__ import annotations

from video_edit_agent.advanced.spec import ROLE_ACTIVE, AdvancedShotSpec, AdvancedVisualState, Rect

# form -> (vertical edge the label hangs from, inset from that edge (share of surface height), inset from the right
# edge (share of surface width)). Right edge = the RTL start edge.
LABEL_ANCHOR: dict[str, tuple[str, float, float]] = {
    "focus": ("bottom", 0.05, 0.06),
    "system": ("top", 0.05, 0.06),
    "context": ("top", 0.04, 0.035),
}
FONT_CAP = {"focus": 1.15, "system": 1.25, "context": 1.4}  # x beat_px: no label dominates its field
CHAR_W = 0.55  # conservative advance width per character, as a share of the font size
LINE_H = 1.2
SAFE_PAD = 0.02  # share of the frame height kept clear between the label and the speaker card
MAX_SHRINK = 0.15  # the speaker height may give up at most this share of itself to clear the label


def label_font_px(beat_px: int, form: str, ref_w_px: float, label: str) -> int:
    return round(min(beat_px * FONT_CAP[form], ref_w_px * 0.70 / max(len(label) * 0.5, 1)))


def label_rect(spec: AdvancedShotSpec, state: AdvancedVisualState) -> Rect | None:
    """The active label's estimated bounds in normalized canvas coordinates, or None when there is none."""
    W, H = spec.frame
    active = next((e for e in state.elements if e.role == ROLE_ACTIVE), None)
    if active is None:
        return None
    ref_state = next((s for s in spec.states if s.index == active.ref), state)
    ex = state.explainer
    sw, sh = active.w * ex.w * W * active.scale, active.h * ex.h * H * active.scale
    cx, cy = (ex.x + ex.w / 2 + active.dx * ex.w) * W, (ex.y + ex.h / 2 + active.dy * ex.h) * H
    fs = label_font_px(spec.typography.beat_px, active.form, active.w * ref_state.explainer.w * W, ref_state.label) * active.scale
    edge, v_in, r_in = LABEL_ANCHOR[active.form]
    lw, lh = len(ref_state.label) * CHAR_W * fs, LINE_H * fs
    right = cx + sw / 2 - r_in * sw
    top = cy - sh / 2 + v_in * sh if edge == "top" else cy + sh / 2 - v_in * sh - lh
    return Rect(x=(right - lw) / W, y=top / H, w=lw / W, h=lh / H)


def _inflate(r: Rect, pad_y: float, pad_x: float) -> Rect:
    return Rect(x=r.x - pad_x, y=r.y - pad_y, w=r.w + 2 * pad_x, h=r.h + 2 * pad_y)


def _hit(a: Rect, b: Rect) -> bool:
    return a.x < b.right and b.x < a.right and a.y < b.bottom and b.y < a.bottom


def label_clear_of_speaker(spec: AdvancedShotSpec, state: AdvancedVisualState) -> bool:
    lab = label_rect(spec, state)
    if lab is None:
        return True
    W, H = spec.frame
    return not _hit(lab, _inflate(state.speaker.rect, SAFE_PAD, SAFE_PAD * H / W))


def resolve_label_speaker(spec: AdvancedShotSpec, state: AdvancedVisualState) -> bool:
    """Smallest adjustment that clears the label from the speaker's safe zone, applied to the state's speaker rect:
    first a vertical shift (kept inside the explainer field for an inset speaker, inside the frame otherwise), then a
    bounded trim of the speaker's top edge. Returns True when the state is clear afterwards."""
    if label_clear_of_speaker(spec, state):
        return True
    lab = label_rect(spec, state)
    assert lab is not None
    sr, xr = state.speaker.rect, state.explainer
    limit = xr.bottom if state.speaker.mode == "inset" else 1.0
    if lab.y + lab.h / 2 <= sr.y + sr.h / 2:  # the label sits above the card: move the card down / trim its top
        need_top = lab.bottom + SAFE_PAD
        shift = min(max(need_top - sr.y, 0.0), max(limit - sr.bottom, 0.0))
        sr.y = round(sr.y + shift, 4)
        if sr.y < need_top:
            trim = min(need_top - sr.y, sr.h * MAX_SHRINK)
            sr.y, sr.h = round(sr.y + trim, 4), round(sr.h - trim, 4)
    else:  # the label hangs below the card: move the card up / trim its bottom
        need_bottom = lab.y - SAFE_PAD
        floor = xr.y if state.speaker.mode == "inset" else 0.0
        shift = min(max(sr.bottom - need_bottom, 0.0), max(sr.y - floor, 0.0))
        sr.y = round(sr.y - shift, 4)
        if sr.bottom > need_bottom:
            sr.h = round(sr.h - min(sr.bottom - need_bottom, sr.h * MAX_SHRINK), 4)
    return label_clear_of_speaker(spec, state)


__all__ = ["LABEL_ANCHOR", "SAFE_PAD", "label_clear_of_speaker", "label_font_px", "label_rect", "resolve_label_speaker"]
