"""Deterministic, dependency-light backend: Pillow + numpy. Always available, fully offline."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from video_edit_agent.advanced.curves import beat_state, frame_count, headline_state
from video_edit_agent.advanced.fonts import resolve_font
from video_edit_agent.advanced.renderers.base import AdvancedShotRenderer, RendererUnavailable
from video_edit_agent.advanced.spec import ICON_NUMBER, AdvancedShotSpec
from video_edit_agent.language.arabic import is_arabic_text, shape_for_display

SLIDE_PX = 90  # travel of an entrance at intensity 1.0


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """Greedy wrap in LOGICAL order (shaping happens per line, afterwards)."""
    lines: list[str] = []
    cur = ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and draw.textlength(shape_for_display(trial), font=font) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def _text_sprite(
    text: str, font: ImageFont.FreeTypeFont, max_w: int, color: tuple[int, int, int], line_height: float, rtl_align: bool,
) -> Image.Image:
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    lines = _wrap(probe, text, font, max_w)
    step = round(font.size * line_height)
    img = Image.new("RGBA", (max_w, step * len(lines) + 6), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        shaped = shape_for_display(ln)
        w = d.textlength(shaped, font=font)
        right = rtl_align and (is_arabic_text(ln) or True)
        x = max_w - w if right else 0
        d.text((x, i * step), shaped, font=font, fill=(*color, 255))
    return img


def _rounded(size: tuple[int, int], radius: int, fill: tuple[int, int, int, int], border: tuple[int, int, int] | None,
             border_px: int) -> Image.Image:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=fill,
                        outline=(*border, 255) if border and border_px else None, width=border_px)
    return img


class _Sprite:
    def __init__(self, img: Image.Image, x: int, y: int):
        self.img, self.x, self.y = img, x, y


def _paste(base: Image.Image, spr: Image.Image, x: int, y: int, alpha: float) -> None:
    if alpha <= 0.003:
        return
    if alpha < 0.997:
        spr = spr.copy()
        spr.putalpha(spr.getchannel("A").point(lambda v, a=alpha: int(v * a)))
    base.alpha_composite(spr, dest=(max(x, 0), max(y, 0)), source=(max(-x, 0), max(-y, 0)))


class PillowRenderer(AdvancedShotRenderer):
    name = "pillow"

    def is_available(self) -> bool:
        return resolve_font() is not None

    # ------------------------------------------------------------------ layout (static, computed once)

    def _fonts(self, spec: AdvancedShotSpec) -> tuple[ImageFont.FreeTypeFont, ImageFont.FreeTypeFont, ImageFont.FreeTypeFont]:
        ty = spec.typography
        bold = resolve_font(ty.font_family, Path(spec.extra["fonts_dir"]) if spec.extra.get("fonts_dir") else None,
                            bold=True, font_file=ty.font_file)
        if bold is None:
            raise RendererUnavailable("no usable font found")
        return (
            ImageFont.truetype(str(bold), ty.headline_px),
            ImageFont.truetype(str(bold), ty.beat_px),
            ImageFont.truetype(str(bold), max(round(ty.beat_px * 0.8), 20)),
        )

    def _build(self, spec: AdvancedShotSpec):
        W, H = spec.frame
        ex, ey, ew, eh = spec.explainer.px(W, H)
        f_head, f_beat, f_num = self._fonts(spec)
        st, ty = spec.style, spec.typography
        text_c, muted_c, accent_c = _rgb(st.text), _rgb(st.muted), _rgb(st.accent)
        pad = round(ew * 0.06)
        has_badge = st.icon_style == ICON_NUMBER
        badge_d = round(ty.beat_px * 1.25) if has_badge else 0
        gap_badge = round(ty.beat_px * 0.4) if has_badge else 0

        head = _text_sprite(spec.headline, f_head, ew, text_c, ty.line_height, spec.rtl)
        bar_h = max(8, round(ty.headline_px * 0.12))
        beats: list[tuple[Image.Image, Image.Image, int, int]] = []  # (card idle, card active, x, y)
        card_w = ew
        inner_w = card_w - 2 * pad - badge_d - gap_badge
        texts = [(_text_sprite(b.text, f_beat, inner_w, text_c, ty.line_height, spec.rtl)) for b in spec.beats]
        card_hs = [max(txt.height + 2 * pad, badge_d + 2 * pad) for txt in texts]
        gap = round(ty.beat_px * 0.55)
        total = head.height + bar_h + gap * 2 + sum(card_hs) + gap * (len(texts) - 1)
        y0 = ey + max((eh - total) // 2, 0)
        y_head = y0
        y = y0 + head.height + bar_h + gap * 2
        centers: list[tuple[int, int]] = []
        for i, txt in enumerate(texts):
            ch = card_hs[i]
            variants = []
            for active in (False, True):
                card = _rounded((card_w, ch), st.card_radius_px, (*_rgb(st.card_fill), 255),
                                accent_c if active else None, max(st.card_border_px, 3) if active else 0)
                d = ImageDraw.Draw(card)
                if has_badge:
                    # RTL: badge on the right edge, text to its left
                    bx = card_w - pad - badge_d if spec.rtl else pad
                    by = (ch - badge_d) // 2
                    d.ellipse((bx, by, bx + badge_d, by + badge_d), fill=(*accent_c, 255) if active else (*muted_c, 255))
                    num = str(i + 1)
                    tw = d.textlength(num, font=f_num)
                    d.text((bx + (badge_d - tw) / 2, by + (badge_d - f_num.size) / 2 - 2), num, font=f_num,
                           fill=(*_rgb(st.background), 255))
                tx = pad if spec.rtl else pad + badge_d + gap_badge
                card.alpha_composite(txt, dest=(tx, (ch - txt.height) // 2))
                variants.append(card)
            beats.append((variants[0], variants[1], ex, y))
            centers.append((ex + (card_w - pad - badge_d // 2 if spec.rtl else pad + badge_d // 2), y + ch // 2))
            y += ch + gap
        return {"W": W, "H": H, "ex": ex, "ey": ey, "ew": ew, "head": head, "y_head": y_head, "bar_h": bar_h, "beats": beats,
                "centers": centers, "accent": accent_c, "muted": muted_c, "badge_d": badge_d}

    def _background(self, spec: AdvancedShotSpec) -> Image.Image:
        W, H = spec.frame
        a, b = np.array(_rgb(spec.style.background), dtype=np.float32), np.array(_rgb(spec.style.background_2), dtype=np.float32)
        ramp = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
        arr = (a * (1 - ramp) + b * ramp).repeat(W, axis=1).astype(np.uint8)
        return Image.fromarray(arr, "RGB").convert("RGBA")

    # ------------------------------------------------------------------ frames

    def layer_frames(self, spec: AdvancedShotSpec, workdir: Path) -> Iterator[np.ndarray]:
        if spec.states:
            raise RendererUnavailable("multi-state shots render only with the strict HyperFrames backend (no Pillow approximation)")
        L = self._build(spec)
        bg = self._background(spec)
        t0 = spec.window[0]
        k = spec.motion.intensity
        for i in range(frame_count(spec)):
            t = t0 + i / spec.fps
            img = bg.copy()
            ha, hs = headline_state(spec, t)
            dx = -round(hs * SLIDE_PX * k)
            if ha > 0.003:
                bar = Image.new("RGBA", (round(L["ew"] * 0.22), L["bar_h"]), (*L["accent"], 255))
                bx = L["ex"] + (L["ew"] - bar.width if spec.rtl else 0) + dx
                _paste(img, bar, bx, L["y_head"], ha)
                _paste(img, L["head"], L["ex"] + dx, L["y_head"] + L["bar_h"] + round(spec.typography.headline_px * 0.25), ha)
            states = [beat_state(spec, b, t) for b in spec.beats]
            if spec.style.connector and len(L["centers"]) > 1:
                d = ImageDraw.Draw(img)
                for j in range(len(L["centers"]) - 1):
                    a_next = states[j + 1][0]
                    if a_next > 0.02:
                        (x1, y1), (_x2, y2) = L["centers"][j], L["centers"][j + 1]
                        y_end = y1 + (y2 - y1) * a_next
                        d.line((x1, y1 + L["badge_d"] // 2, x1, y_end - L["badge_d"] // 2), fill=L["muted"], width=4)
            for (idle, active, bx, by), (alpha, slide, act) in zip(L["beats"], states, strict=True):
                _paste(img, active if act >= 0.5 else idle, bx - round(slide * SLIDE_PX * k), by, alpha)
            yield np.asarray(img.convert("RGB"))
