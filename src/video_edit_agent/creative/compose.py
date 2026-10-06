"""Compositing of a dynamic scene: the base video, the generated scene layer and the speaker card.

Driven ONLY by the scene's persisted geometry (`speaker_keyframes`, `layer_mix`, `entry_s`/`exit_s`), never by a
planner. At mix 0 the output is exactly the base frame, so the cut in and out of the stable edit is seamless.
"""
from __future__ import annotations

from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from video_edit_agent.advanced.pipes import FrameEncoder, decode_frames
from video_edit_agent.creative.models import DynamicCreativeScene, SpeakerKeyframe

_MASKS: dict[tuple[int, int, int], np.ndarray] = {}


def _smooth(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def frame_total(scene: DynamicCreativeScene) -> int:
    return max(1, round(scene.duration * scene.fps))


def mix_at(scene: DynamicCreativeScene, t: float) -> float:
    """Layer visibility at scene-relative second `t` (0 = base only, 1 = the scene fully in)."""
    keys = sorted(scene.layer_mix, key=lambda k: k.t)
    if keys:
        if t <= keys[0].t:
            return keys[0].mix
        for a, b in pairwise(keys):
            if t <= b.t:
                span = max(b.t - a.t, 1e-6)
                return a.mix + (b.mix - a.mix) * _smooth((t - a.t) / span)
        return keys[-1].mix
    d = scene.duration
    up = _smooth(t / max(scene.entry_s, 1e-3))
    down = _smooth((d - t) / max(scene.exit_s, 1e-3))
    return min(up, down)


def _lerp(x: float, y: float, p: float) -> float:
    return x + (y - x) * p


def speaker_at(scene: DynamicCreativeScene, t: float) -> SpeakerKeyframe | None:
    keys = sorted(scene.speaker_keyframes, key=lambda k: k.t)
    if not keys:
        return None
    if t <= keys[0].t:
        return keys[0]
    for a, b in pairwise(keys):
        if t <= b.t:
            p = _smooth((t - a.t) / max(b.t - a.t, 1e-6))
            return SpeakerKeyframe(
                t=t, x=_lerp(a.x, b.x, p), y=_lerp(a.y, b.y, p), w=_lerp(a.w, b.w, p), h=_lerp(a.h, b.h, p),
                crop_zoom=_lerp(a.crop_zoom, b.crop_zoom, p), crop_cx=_lerp(a.crop_cx, b.crop_cx, p),
                crop_cy=_lerp(a.crop_cy, b.crop_cy, p), radius=_lerp(a.radius, b.radius, p),
            )
    return keys[-1]


def _mask(w: int, h: int, r: int) -> np.ndarray:
    key = (w, h, r)
    if key not in _MASKS:
        if len(_MASKS) > 8:
            _MASKS.clear()
        s = 3
        m = Image.new("L", (w * s, h * s), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w * s - 1, h * s - 1), radius=r * s, fill=255)
        _MASKS[key] = (np.asarray(m.resize((w, h), Image.LANCZOS), dtype=np.float32) / 255.0)[..., None]
    return _MASKS[key]


def _paste_speaker(out: np.ndarray, base: np.ndarray, k: SpeakerKeyframe, W: int, H: int) -> None:
    cx, cy = round(k.x * W), round(k.y * H)
    cw, ch = max(round(k.w * W), 2), max(round(k.h * H), 2)
    z = max(k.crop_zoom, 1.0)
    crop_h = H / z
    crop_w = crop_h * (cw / ch)
    if crop_w > W:
        crop_w, crop_h = W, W / (cw / ch)
    x0 = int(min(max(k.crop_cx * W - crop_w / 2, 0), W - crop_w))
    y0 = int(min(max(k.crop_cy * H - crop_h / 2, 0), H - crop_h))
    patch = base[y0:y0 + max(int(crop_h), 2), x0:x0 + max(int(crop_w), 2)]
    patch = cv2.resize(patch, (cw, ch), interpolation=cv2.INTER_AREA if patch.shape[1] > cw else cv2.INTER_LINEAR)
    ys, xs = max(cy, 0), max(cx, 0)
    ye, xe = min(cy + ch, H), min(cx + cw, W)
    if ye <= ys or xe <= xs:
        return
    sub = patch[ys - cy:ye - cy, xs - cx:xe - cx].astype(np.float32)
    r = round(k.radius * cw)
    region = out[ys:ye, xs:xe]
    if r > 0:
        m = _mask(cw, ch, r)[ys - cy:ye - cy, xs - cx:xe - cx]
        region[:] = sub * m + region * (1 - m)
    else:
        region[:] = sub


def compose_frame(scene: DynamicCreativeScene, base: np.ndarray, layer: np.ndarray, t: float) -> np.ndarray:
    mix = mix_at(scene, t)
    if mix <= 1e-4:
        return base
    H, W = base.shape[:2]
    out = layer.astype(np.float32)
    k = speaker_at(scene, t)
    if k is not None:
        _paste_speaker(out, base, k, W, H)
    if mix >= 0.9999:
        return np.clip(out, 0, 255).astype(np.uint8)
    return np.clip(base.astype(np.float32) * (1 - mix) + out * mix, 0, 255).astype(np.uint8)


def compose_scene(scene: DynamicCreativeScene, base_clip: Path, out: Path, layer_frames, *, crf: int = 18) -> Path:
    """Encodes the scene clip (canvas size, base audio). `layer_frames` yields the generated layer's RGB frames."""
    W, H, fps, n = scene.canvas_w, scene.canvas_h, scene.fps, frame_total(scene)
    enc = FrameEncoder(Path(out), W, H, fps, audio=Path(base_clip), crf=crf)
    written = 0
    try:
        bases = decode_frames(base_clip, W, H, fps=fps, limit=n)
        for i, (base, layer) in enumerate(zip(bases, layer_frames, strict=False)):
            enc.write(compose_frame(scene, base, layer, i / fps))
            written += 1
    finally:
        res = enc.close()
    if written < n * 0.9:
        raise RuntimeError(f"dynamic scene composed {written}/{n} frames (base clip too short?)")
    return res


__all__ = ["compose_frame", "compose_scene", "frame_total", "mix_at", "speaker_at"]
