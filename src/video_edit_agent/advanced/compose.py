"""Per-frame composition of an advanced explainer shot.

Inputs: the *base clip* (the normal rendered footage + audio for exactly the shot window, at the canvas size) and
the renderer's explainer layer. The compositor owns the speaker: it eases the full-frame speaker into the right-hand
card (face-safe crop, headroom, deliberate scale), reveals the background/explainer layer around it (a mask, not a cross-fade), and
reverses the move on exit so the cut back to the normal edit is seamless (progress 0 == the untouched base frame).
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from video_edit_agent.advanced.curves import (
    beat_start,
    frame_count,
    lerp,
    smoothstep,
    speaker_geom,
    speaker_progress,
)
from video_edit_agent.advanced.pipes import FrameEncoder, decode_frames
from video_edit_agent.advanced.renderers.base import AdvancedShotRenderer
from video_edit_agent.advanced.spec import AdvancedShotSpec


class ShotCompositor:
    def __init__(self, spec: AdvancedShotSpec):
        self.spec = spec
        W, H = spec.frame
        self.W, self.H = W, H
        x, y, w, h = spec.layout.rect.px(W, H)
        self.card = (x, y, w, h)
        aspect = w / h
        z = max(spec.layout.crop_zoom, 1e-3)
        crop_h = H / z
        crop_w = crop_h * aspect
        if crop_w > W:
            crop_w, crop_h = W, W / aspect
        cx, cy = spec.layout.crop_center_x * W, spec.layout.crop_center_y * H
        x0 = min(max(cx - crop_w / 2, 0), W - crop_w)
        y0 = min(max(cy - crop_h / 2, 0), H - crop_h)
        self.crop = (x0, y0, crop_w, crop_h)
        self._mask_cache: dict[tuple[int, int, int], np.ndarray] = {}

    def _mask(self, w: int, h: int, r: int) -> np.ndarray:
        key = (w, h, r)
        if key not in self._mask_cache:
            if len(self._mask_cache) > 8:
                self._mask_cache.clear()
            s = 3  # supersample for clean edges
            m = Image.new("L", (w * s, h * s), 0)
            ImageDraw.Draw(m).rounded_rectangle((0, 0, w * s - 1, h * s - 1), radius=r * s, fill=255)
            self._mask_cache[key] = (np.asarray(m.resize((w, h), Image.LANCZOS), dtype=np.float32) / 255.0)[..., None]
        return self._mask_cache[key]

    def _crop_rect(self, card_w: float, card_h: float, cx: float, cy: float, zoom: float) -> tuple[float, float, float, float]:
        W, H = self.W, self.H
        z = max(zoom, 1e-3)
        crop_h = H / z
        crop_w = crop_h * (card_w / card_h)
        if crop_w > W:
            crop_w, crop_h = W, W / (card_w / card_h)
        x0 = min(max(cx * W - crop_w / 2, 0), W - crop_w)
        y0 = min(max(cy * H - crop_h / 2, 0), H - crop_h)
        return x0, y0, crop_w, crop_h

    def frame(self, base: np.ndarray, layer: np.ndarray, t: float) -> np.ndarray:
        spec = self.spec
        p = speaker_progress(spec, t)
        if p <= 1e-4:
            return base
        if spec.states:
            gx, gy, gw, gh, gcx, gcy, gz = speaker_geom(spec, t)
            card = (round(gx * self.W), round(gy * self.H), round(gw * self.W), round(gh * self.H))
            return self._draw(base, layer, p, card, self._crop_rect(card[2], card[3], gcx, gcy, gz), 0.0)
        q = 0.0  # semantic pivot: the panel makes a very small counter-move as focus passes to the second layer
        if len(spec.beats) >= 2:
            q = smoothstep((t - (beat_start(spec, spec.beats[1]) - 0.1)) / 0.7)
        return self._draw(base, layer, p, self.card, self.crop, q)

    def _draw(
        self, base: np.ndarray, layer: np.ndarray, p: float, card: tuple[int, int, int, int],
        crop: tuple[float, float, float, float], q: float,
    ) -> np.ndarray:
        spec = self.spec
        W, H = self.W, self.H
        # one continuous reframe: the speaker rect shrinks from the full frame into the card and the background layer
        # shows only outside it, so the full-frame speaker and the small card are never visible together
        out = layer.astype(np.float32)
        cx, cy, cw, ch = card
        rx, ry = round(lerp(0, cx, p) + 7 * q * p), round(lerp(0, cy, p) - 9 * q * p)
        rw, rh = max(round(lerp(W, cw, p)), 2), max(round(lerp(H, ch, p)), 2)
        x0, y0, crw, crh = crop
        bx, by = lerp(0, x0, p), lerp(0, y0, p)
        bw, bh = lerp(W, crw, p), lerp(H, crh, p)
        radius = round(lerp(0, spec.layout.corner_radius_px, p))
        # speaker pixels: crop of the base frame resized into the (animated) card
        sx0, sy0 = round(bx), round(by)
        sx1, sy1 = min(round(bx + bw), W), min(round(by + bh), H)
        patch = base[sy0:sy1, sx0:sx1]
        patch = cv2.resize(patch, (rw, rh), interpolation=cv2.INTER_AREA if patch.shape[1] > rw else cv2.INTER_LINEAR)
        mask = self._mask(rw, rh, radius) if radius > 0 else None
        if spec.layout.shadow and p > 0.02:
            self._shadow(out, rx, ry, rw, rh, radius, p)
        region = out[ry:ry + rh, rx:rx + rw]
        if mask is None:
            region[:] = patch[: region.shape[0], : region.shape[1]]
        else:
            m = mask[: region.shape[0], : region.shape[1]]
            region[:] = patch[: region.shape[0], : region.shape[1]] * m + region * (1 - m)
        if spec.layout.border_px and p > 0.5:
            self._border(out, rx, ry, rw, rh, radius, spec.layout.border_px, p)
        return np.clip(out, 0, 255).astype(np.uint8)

    def _shadow(self, out: np.ndarray, x: int, y: int, w: int, h: int, r: int, p: float) -> None:
        pad = 60
        sh = np.zeros((h + 2 * pad, w + 2 * pad), np.float32)
        sh[pad:pad + h, pad:pad + w] = 1.0
        sh = cv2.GaussianBlur(sh, (0, 0), 22)
        oy = 14
        y0, x0 = y - pad + oy, x - pad
        ys, xs = max(y0, 0), max(x0, 0)
        ye, xe = min(y0 + sh.shape[0], self.H), min(x0 + sh.shape[1], self.W)
        if ye <= ys or xe <= xs:
            return
        a = sh[ys - y0:ye - y0, xs - x0:xe - x0, None] * (0.55 * p)
        out[ys:ye, xs:xe] *= 1 - a

    def _border(self, out: np.ndarray, x: int, y: int, w: int, h: int, r: int, px: int, p: float) -> None:
        s = 3
        m = Image.new("L", (w * s, h * s), 0)
        d = ImageDraw.Draw(m)
        d.rounded_rectangle((0, 0, w * s - 1, h * s - 1), radius=r * s, fill=255)
        d.rounded_rectangle((px * s, px * s, w * s - 1 - px * s, h * s - 1 - px * s), radius=max(r - px, 0) * s, fill=0)
        ring = (np.asarray(m.resize((w, h), Image.LANCZOS), dtype=np.float32) / 255.0)[..., None]
        h_, w_ = out[y:y + h, x:x + w].shape[:2]
        hx = self.spec.style.secondary.lstrip('#')
        sec = np.array([int(hx[i:i + 2], 16) for i in (0, 2, 4)], np.float32)
        col = sec * 0.45 + 255.0 * 0.55  # translucent glass edge: pale secondary, never the accent
        a = ring[:h_, :w_] * 0.55
        out[y:y + h, x:x + w] = out[y:y + h, x:x + w] * (1 - a) + col * a


def compose_shot(
    spec: AdvancedShotSpec, base_clip: Path, out: Path, renderer: AdvancedShotRenderer, workdir: Path, *, crf: int = 18,
) -> Path:
    """Render the shot clip: canvas-size H.264 video covering exactly `spec.window`, with the base clip's audio."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    comp = ShotCompositor(spec)
    W, H = spec.frame
    n = frame_count(spec)
    t0 = spec.window[0]
    enc = FrameEncoder(Path(out), W, H, spec.fps, audio=Path(base_clip), crf=crf)
    written = 0
    try:
        layers = renderer.layer_frames(spec, workdir)
        bases = decode_frames(base_clip, W, H, fps=spec.fps, limit=n)
        for i, (base, layer) in enumerate(zip(bases, layers, strict=False)):
            enc.write(comp.frame(base, layer, t0 + i / spec.fps))
            written += 1
    finally:
        res = enc.close()
    if written < n * 0.9:
        raise RuntimeError(f"advanced shot composed {written}/{n} frames (base clip too short?)")
    return res
