"""Easing curves and the shared per-time state of an advanced shot.

Every renderer backend and the compositor read the SAME state functions, so the speaker move and each beat's
entrance are identical whichever backend draws the explainer.
"""
from __future__ import annotations

import math

from video_edit_agent.advanced.spec import AdvancedShotSpec, Beat


def _clamp01(x: float) -> float:
    return 0.0 if x <= 0.0 else min(1.0, x)


def ease_in_out_cubic(x: float) -> float:
    x = _clamp01(x)
    return 4 * x * x * x if x < 0.5 else 1 - math.pow(-2 * x + 2, 3) / 2


def ease_out_cubic(x: float) -> float:
    return 1 - math.pow(1 - _clamp01(x), 3)


def ease_out_back(x: float) -> float:
    x = _clamp01(x)
    c1, c3 = 1.2, 2.2
    return 1 + c3 * math.pow(x - 1, 3) + c1 * math.pow(x - 1, 2)


def smoothstep(x: float) -> float:
    x = _clamp01(x)
    return x * x * (3 - 2 * x)


EASINGS = {
    "ease_in_out_cubic": ease_in_out_cubic,
    "ease_out_cubic": ease_out_cubic,
    "ease_out_back": ease_out_back,
    "smoothstep": smoothstep,
    "linear": _clamp01,
}


def ease(name: str, x: float) -> float:
    return EASINGS.get(name, ease_in_out_cubic)(x)


def speaker_progress(spec: AdvancedShotSpec, t: float) -> float:
    """0 = normal full-frame speaker, 1 = framed split composition."""
    m = spec.motion
    if t <= m.entry_start or t >= m.exit_end:
        return 0.0
    if t < m.entry_end:
        return ease(m.easing, (t - m.entry_start) / max(m.entry_end - m.entry_start, 1e-6))
    if t <= m.exit_start:
        return 1.0
    return 1.0 - ease(m.easing, (t - m.exit_start) / max(m.exit_end - m.exit_start, 1e-6))


def beat_start(spec: AdvancedShotSpec, beat: Beat) -> float:
    return max(beat.anchor_start - spec.motion.beat_lead_s, spec.motion.entry_start)


def beat_enter_duration(spec: AdvancedShotSpec, beat: Beat) -> float:
    return beat.enter_s if beat.enter_s is not None else spec.motion.beat_enter_s


def _exit_alpha(spec: AdvancedShotSpec, t: float, order: int) -> float:
    m = spec.motion
    n = len(spec.beats) + 1
    begin = m.exit_start + (n - 1 - order) * m.exit_stagger_s
    span = max((m.exit_end - m.exit_start) * 0.6, 1e-6)
    return 1.0 - ease("ease_in_out_cubic", (t - begin) / span)


def headline_state(spec: AdvancedShotSpec, t: float) -> tuple[float, float]:
    """(alpha, slide) of the headline: slide 1 = still travelling in, 0 = settled."""
    m = spec.motion
    p = ease("ease_out_cubic", (t - m.headline_start) / max(m.headline_enter_s, 1e-6))
    return p * _exit_alpha(spec, t, 0), 1.0 - p


def beat_state(spec: AdvancedShotSpec, beat: Beat, t: float) -> tuple[float, float, float]:
    """(alpha, slide, active) of a beat: slide 1 = still travelling in, active 1 = being spoken right now."""
    start = beat_start(spec, beat)
    p = ease("ease_out_cubic", (t - start) / max(beat_enter_duration(spec, beat), 1e-6))
    alpha = p * _exit_alpha(spec, t, beat.index + 1)
    nxt = next((b for b in spec.beats if b.index == beat.index + 1), None)
    spoken_until = beat_start(spec, nxt) if nxt is not None else spec.motion.exit_start
    active = 1.0 if start <= t < spoken_until else 0.0
    return alpha, 1.0 - p, active


def frame_count(spec: AdvancedShotSpec) -> int:
    t0, t1 = spec.window
    return max(1, round((t1 - t0) * spec.fps))


def lerp(a: float, b: float, p: float) -> float:
    return a + (b - a) * p


# ---- multi-state (states[] non-empty) -------------------------------------------------------------------------------
# Everything below reads ONLY the persisted states and motion of the spec. A transition interpolates between the
# persisted values of two consecutive states; nothing is derived from the planner.

ELEMENT_FIELDS = ("opacity", "scale", "dx", "dy", "depth", "rot_y", "blur_px", "emphasis")


def _transition_start(spec: AdvancedShotSpec, i: int) -> float:
    return spec.states[i].start - spec.motion.beat_lead_s


def _transition_progress(spec: AdvancedShotSpec, i: int, t: float) -> float:
    s = spec.states[i]
    return ease(spec.motion.easing, (t - _transition_start(spec, i)) / max(s.enter_s, 1e-6))


def active_state_index(spec: AdvancedShotSpec, t: float) -> int:
    a = 0
    for i in range(len(spec.states)):
        if t >= _transition_start(spec, i):
            a = i
    return a


def _exit_progress(spec: AdvancedShotSpec, t: float) -> float:
    """0 = fully present, 1 = gone (the shot's exit window)."""
    m = spec.motion
    return ease("ease_in_out_cubic", (t - m.exit_start) / max(m.exit_end - m.exit_start, 1e-6))


def element_frame(spec: AdvancedShotSpec, t: float) -> list[dict[str, float]]:
    """Per layer (in the order persisted in the first state): the interpolated element values at time `t`."""
    a = active_state_index(spec, t)
    cur = spec.states[a]
    p = _transition_progress(spec, a, t)
    out: list[dict[str, float]] = []
    leave = _exit_progress(spec, t)
    for j, e in enumerate(cur.elements):
        tgt = {f: float(getattr(e, f)) for f in ELEMENT_FIELDS}
        if a == 0:
            src = {**tgt, "opacity": 0.0, "dy": tgt["dy"] + cur.rise_dy}
        else:
            prev = spec.states[a - 1].elements[j]
            src = {f: float(getattr(prev, f)) for f in ELEMENT_FIELDS}
        v = {f: lerp(src[f], tgt[f], p) for f in ELEMENT_FIELDS}
        v["opacity"] = v["opacity"] * (1.0 - leave)
        out.append(v)
    return out


def speaker_geom(spec: AdvancedShotSpec, t: float) -> tuple[float, float, float, float, float, float, float]:
    """(x, y, w, h, crop_center_x, crop_center_y, crop_zoom) of the speaker card at `t` (normalized)."""
    a = active_state_index(spec, t)
    cur = spec.states[a].speaker
    p = _transition_progress(spec, a, t)
    prev = spec.states[a - 1].speaker if a > 0 else cur
    r0, r1 = prev.rect, cur.rect
    return (lerp(r0.x, r1.x, p), lerp(r0.y, r1.y, p), lerp(r0.w, r1.w, p), lerp(r0.h, r1.h, p),
            lerp(prev.crop_center_x, cur.crop_center_x, p), lerp(prev.crop_center_y, cur.crop_center_y, p),
            lerp(prev.crop_zoom, cur.crop_zoom, p))


def explainer_geom(spec: AdvancedShotSpec, t: float) -> tuple[float, float, float, float]:
    a = active_state_index(spec, t)
    p = _transition_progress(spec, a, t)
    r1 = spec.states[a].explainer
    r0 = spec.states[a - 1].explainer if a > 0 else r1
    return lerp(r0.x, r1.x, p), lerp(r0.y, r1.y, p), lerp(r0.w, r1.w, p), lerp(r0.h, r1.h, p)


def background_shift(spec: AdvancedShotSpec, t: float) -> float:
    a = active_state_index(spec, t)
    p = _transition_progress(spec, a, t)
    prev = spec.states[a - 1].background_shift if a > 0 else spec.states[a].background_shift
    return lerp(prev, spec.states[a].background_shift, p)


MARK_FIELDS = ("dx", "dy", "scale", "opacity")
MARK_LAG = 0.35  # marks follow their layer: they start moving once the transition is this far along


def mark_frame(spec: AdvancedShotSpec, t: float) -> list[dict[str, float]]:
    """Per abstract mark: values interpolated between the persisted marks of two consecutive states (marks lag the
    layers slightly so a system visibly unfolds around its surface)."""
    a = active_state_index(spec, t)
    cur = spec.states[a]
    p = smoothstep((_transition_progress(spec, a, t) - MARK_LAG) / (1.0 - MARK_LAG))
    leave = 1.0 - _exit_progress(spec, t)
    out: list[dict[str, float]] = []
    for j, m in enumerate(cur.marks):
        tgt = {f: float(getattr(m, f)) for f in MARK_FIELDS}
        src = {f: float(getattr(spec.states[a - 1].marks[j], f)) for f in MARK_FIELDS} if a > 0 else {**tgt, "opacity": 0.0}
        v = {f: lerp(src[f], tgt[f], p) for f in MARK_FIELDS}
        v["opacity"] *= leave
        out.append(v)
    return out
