"""StyleDNA: a reusable, brand-independent description of a reference visual style.

References (screenshots, short clips, GIFs) are *measured*, never copied: the DNA holds abstract properties
(density, type scale, pacing, easing character, ...) that an advanced shot is then built from around the user's own
content and brand. Each field records whether it was measured from the references or left at a neutral default
(`evidence`), so the interpretation shown to the user is honest about what the agent actually saw.

Interpretation must be approved by the user before the first advanced shot is built (`approve`); the approval is
tied to the reference fingerprint, so changing `refs/` invalidates it.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from video_edit_agent.advanced.refs import RefsInventory, discover_refs

STYLE_FILENAME = "style_dna.json"
DNA_VERSION = 1

NEUTRAL_ID = "neutral"


class StyleDNA(BaseModel):
    dna_version: int = DNA_VERSION
    dna_id: str = NEUTRAL_ID
    source: str = "neutral"  # refs | neutral
    refs: list[str] = Field(default_factory=list)
    composition_density: str = "balanced"  # airy | balanced | dense
    typography_scale: str = "large"  # medium | large | xlarge
    headline_ratio: float = 0.05  # headline cap height as a share of the frame height
    font_weight: str = "bold"  # regular | bold | heavy
    text_alignment: str = "start"  # start | center
    primary_placement: str = "left"  # where the explainer sits
    secondary_placement: str = "right"  # where the speaker sits
    accent_usage: str = "sparse"  # none | sparse | moderate | heavy
    card_radius: str = "soft"  # sharp | soft | round
    card_radius_px: int = 30
    borders_shadows: str = "both"  # none | border | shadow | both
    motion_speed: str = "medium"  # calm | medium | fast
    easing_character: str = "smooth"  # smooth | snappy | springy
    transition_style: str = "slide"  # slide | fade | scale
    avg_state_seconds: float = 2.4
    safe_zones: dict[str, float] = Field(default_factory=lambda: {"top": 0.08, "bottom": 0.14, "side": 0.05})
    speaker_graphic_balance: float = 0.46  # share of the frame width the speaker keeps
    depth: str = "layered"  # flat | layered
    uses_icons: bool = True
    uses_diagrams: bool = True
    uses_fullscreen_transitions: bool = False
    # multi-state extensions: generic, derived from the fields above, and marked "derived"/"default" in `evidence`
    state_density: float = 4.2  # visual states per 10 s of explainer
    state_cadence: str = "steady"  # steady | accelerating
    depth_progression: str = "deepening"  # flat | deepening (layers recede further as the sequence advances)
    transition_continuity: str = "continuous"  # continuous | cut
    palette: list[str] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)  # field -> "measured" | "default"
    approved: bool = False
    approved_id: str = ""
    notes: list[str] = Field(default_factory=list)


def neutral_dna() -> StyleDNA:
    return StyleDNA(evidence={}, notes=["no reference folder: neutral defaults"])


# --------------------------------------------------------------------------
# Measurement
# --------------------------------------------------------------------------


def _to_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _palette(frames: list[np.ndarray], k: int = 5) -> list[str]:
    from PIL import Image

    out: list[str] = []
    for fr in frames[:6]:
        img = Image.fromarray(fr).resize((96, 96))
        q = img.quantize(colors=k, method=Image.Quantize.MEDIANCUT)
        pal = q.getpalette() or []
        counts = sorted(q.getcolors() or [], reverse=True)
        for _n, idx in counts[:3]:
            c = _to_hex((pal[idx * 3], pal[idx * 3 + 1], pal[idx * 3 + 2]))
            if c not in out:
                out.append(c)
    return out[:8]


def _chroma(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return (max(r, g, b) - min(r, g, b)) / 255.0


def _text_scale(frames: list[np.ndarray]) -> float:
    """Median height (share of frame height) of text-like connected components -- a coarse type-scale probe."""
    import cv2

    heights: list[float] = []
    for fr in frames:
        gray = cv2.cvtColor(fr, cv2.COLOR_RGB2GRAY)
        h, w = gray.shape
        edges = cv2.Canny(gray, 80, 200)
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)
        n, _lab, stats, _c = cv2.connectedComponentsWithStats(edges, 8)
        for i in range(1, n):
            cw, ch, area = stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT], stats[i, cv2.CC_STAT_AREA]
            if 0.012 * h <= ch <= 0.2 * h and 0.3 <= cw / max(ch, 1) <= 12 and area / max(cw * ch, 1) > 0.18 and cw < 0.8 * w:
                heights.append(ch / h)
    return float(np.median(heights)) if len(heights) >= 3 else 0.0


def _edge_density(frames: list[np.ndarray]) -> tuple[float, float, float]:
    """(overall, left-half, right-half) edge density in 0..1."""
    import cv2

    tot, left, right = [], [], []
    for fr in frames:
        e = cv2.Canny(cv2.cvtColor(fr, cv2.COLOR_RGB2GRAY), 80, 200) > 0
        w = e.shape[1]
        tot.append(e.mean())
        left.append(e[:, : w // 2].mean())
        right.append(e[:, w // 2:].mean())
    return float(np.mean(tot)), float(np.mean(left)), float(np.mean(right))


def _face_side(frames: list[np.ndarray]) -> str | None:
    import cv2

    cascade_cls = getattr(cv2, "CascadeClassifier", None)
    haarcascades = getattr(getattr(cv2, "data", None), "haarcascades", None)
    if cascade_cls is None or not haarcascades:
        return None
    cascade = cascade_cls(haarcascades + "haarcascade_frontalface_default.xml")
    xs: list[float] = []
    for fr in frames:
        gray = cv2.cvtColor(fr, cv2.COLOR_RGB2GRAY)
        for (x, _y, w, _h) in cascade.detectMultiScale(gray, 1.1, 5, minSize=(max(24, gray.shape[1] // 14),) * 2):
            xs.append((x + w / 2) / gray.shape[1])
    if len(xs) < 1:
        return None
    m = float(np.median(xs))
    return "right" if m > 0.55 else "left" if m < 0.45 else "center"


def _read_frames_video(path: Path, max_frames: int = 60, step_s: float = 0.2) -> tuple[list[np.ndarray], float, float]:
    """(frames, sampling step in seconds, duration)."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = n / fps if n > 0 else 0.0
        stride = max(1, round(step_s * fps))
        frames: list[np.ndarray] = []
        i = 0
        while len(frames) < max_frames:
            ok, bgr = cap.read()
            if not ok:
                break
            if i % stride == 0:
                small = cv2.resize(bgr, (240, max(2, round(240 * bgr.shape[0] / bgr.shape[1]))), interpolation=cv2.INTER_AREA)
                frames.append(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
            i += 1
        return frames, stride / fps, dur or len(frames) * stride / fps
    finally:
        cap.release()


def _read_frames_gif(path: Path, max_frames: int = 60) -> tuple[list[np.ndarray], float, float]:
    from PIL import Image, ImageSequence

    frames: list[np.ndarray] = []
    total = 0.0
    with Image.open(path) as im:
        for fr in ImageSequence.Iterator(im):
            total += (fr.info.get("duration", 100) or 100) / 1000.0
            if len(frames) < max_frames:
                rgb = fr.convert("RGB")
                rgb.thumbnail((240, 240))
                frames.append(np.asarray(rgb))
    step = total / max(len(frames), 1) if frames else 0.1
    return frames, step, total


def _read_image(path: Path) -> np.ndarray | None:
    from PIL import Image

    try:
        with Image.open(path) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((480, 480))
            return np.asarray(rgb)
    except OSError:
        return None


def _motion_profile(frames: list[np.ndarray], step: float) -> dict[str, float]:
    import cv2

    if len(frames) < 3:
        return {}
    diffs = []
    for a, b in itertools.pairwise(frames):
        sa, sb = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY), cv2.cvtColor(b, cv2.COLOR_RGB2GRAY)
        diffs.append(float(np.abs(sa.astype(np.int16) - sb.astype(np.int16)).mean()) / 255.0)
    d = np.asarray(diffs)
    cut_thr = max(0.18, float(np.median(d)) * 5)
    cuts = int((d > cut_thr).sum())
    energy = float(np.median(d)) / max(step, 1e-3)  # change per second
    peak_ratio = float(d.max() / max(d.mean(), 1e-6))
    total = step * len(frames)
    return {"energy": energy, "cuts": cuts, "state_s": total / (cuts + 1), "peak_ratio": peak_ratio,
            "fullscreen_flash": float(((d > 0.35)).sum())}


def extract_style_dna(inv: RefsInventory) -> StyleDNA:
    """The StyleDNA of a reference folder. An empty/absent folder yields the neutral DNA."""
    if inv.empty:
        return neutral_dna()
    still_frames: list[np.ndarray] = []
    for p in inv.images:
        fr = _read_image(p)
        if fr is not None:
            still_frames.append(fr)
    motion_frames: list[np.ndarray] = []
    profiles: list[dict[str, float]] = []
    for p in inv.videos:
        try:
            fr, step, _dur = _read_frames_video(p)
        except Exception:  # noqa: BLE001, S112 - one unreadable clip never blocks the rest
            continue
        motion_frames += fr[::3]
        profiles.append(_motion_profile(fr, step))
    for p in inv.gifs:
        try:
            fr, step, _dur = _read_frames_gif(p)
        except Exception:  # noqa: BLE001, S112
            continue
        motion_frames += fr[::3]
        profiles.append(_motion_profile(fr, step))
    profiles = [p for p in profiles if p]
    frames = still_frames + motion_frames
    dna = StyleDNA(dna_id=f"refs-{inv.fingerprint()}", source="refs", refs=[p.name for p in inv.all_files])
    if not frames:
        dna.notes.append("references could not be decoded: neutral defaults kept")
        return dna.model_copy(update={"dna_id": NEUTRAL_ID, "source": "neutral"})
    ev: dict[str, str] = {}

    density, left, right = _edge_density(frames)
    dna.composition_density = "airy" if density < 0.035 else "dense" if density > 0.09 else "balanced"
    ev["composition_density"] = "measured"
    graphic_side = "left" if left > right * 1.15 else "right" if right > left * 1.15 else None
    face_side = _face_side(frames)
    if face_side in ("left", "right"):
        dna.secondary_placement, dna.primary_placement = face_side, "left" if face_side == "right" else "right"
        ev["secondary_placement"] = ev["primary_placement"] = "measured"
    elif graphic_side is not None:
        dna.primary_placement, dna.secondary_placement = graphic_side, "right" if graphic_side == "left" else "left"
        ev["secondary_placement"] = ev["primary_placement"] = "measured"

    scale = _text_scale(frames)
    if scale > 0:
        dna.headline_ratio = round(min(max(scale, 0.02), 0.12), 4)
        dna.typography_scale = "medium" if scale < 0.03 else "xlarge" if scale > 0.06 else "large"
        ev["typography_scale"] = "measured"

    pal = _palette(frames)
    dna.palette = pal
    ev["palette"] = "measured"
    chromas = sorted((_chroma(c) for c in pal), reverse=True)
    if chromas:
        strong = sum(1 for c in chromas if c > 0.45)
        dna.accent_usage = "none" if strong == 0 else "sparse" if strong <= 1 else "moderate" if strong <= 3 else "heavy"
        ev["accent_usage"] = "measured"
    dna.depth = "layered" if len({c for c in pal}) >= 4 and density > 0.03 else "flat"
    ev["depth"] = "measured"

    if profiles:
        energy = float(np.mean([p["energy"] for p in profiles]))
        peak = float(np.mean([p["peak_ratio"] for p in profiles]))
        dna.motion_speed = "calm" if energy < 0.08 else "fast" if energy > 0.35 else "medium"
        dna.easing_character = "snappy" if peak > 7 else "smooth"
        dna.avg_state_seconds = round(float(np.mean([p["state_s"] for p in profiles])), 2)
        dna.uses_fullscreen_transitions = sum(p["fullscreen_flash"] for p in profiles) >= 2
        dna.transition_style = "scale" if dna.easing_character == "snappy" and dna.motion_speed == "fast" else "slide"
        ev.update({k: "measured" for k in ("motion_speed", "easing_character", "avg_state_seconds", "transition_style",
                                           "uses_fullscreen_transitions")})
    else:
        dna.notes.append("still references only: motion character left at the neutral default")
    dna.card_radius_px = {"sharp": 8, "soft": 30, "round": 56}[dna.card_radius]
    dna.speaker_graphic_balance = 0.44 if dna.composition_density == "dense" else 0.5 if dna.composition_density == "airy" else 0.46
    if profiles:
        dna.state_density = round(10.0 / max(dna.avg_state_seconds, 0.5), 2)
        dna.transition_continuity = "cut" if dna.uses_fullscreen_transitions else "continuous"
        ev.update({"state_density": "derived", "transition_continuity": "derived"})
    dna.depth_progression = "deepening" if dna.depth == "layered" else "flat"
    ev["depth_progression"] = "derived"
    dna.evidence = ev
    return dna


# --------------------------------------------------------------------------
# Persistence, approval, interpretation
# --------------------------------------------------------------------------


def style_path(review_dir: Path) -> Path:
    return Path(review_dir) / STYLE_FILENAME


def save_style(review_dir: Path, dna: StyleDNA) -> Path:
    p = style_path(review_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(dna.model_dump(mode="json"), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if not p.exists() or p.read_text(encoding="utf-8") != text:
        p.write_text(text, encoding="utf-8")
    return p


def load_style(review_dir: Path) -> StyleDNA | None:
    p = style_path(review_dir)
    if not p.exists():
        return None
    return StyleDNA.model_validate_json(p.read_text(encoding="utf-8"))


def resolve_style(project_root: Path, review_dir: Path, refs_path: Path | str | list | None = None) -> StyleDNA:
    """The project's StyleDNA: the saved (possibly approved/revised) one while the references are unchanged,
    else a fresh extraction. No `refs/` folder -> neutral."""
    inv = discover_refs(project_root, refs_path)
    saved = load_style(review_dir)
    fresh_id = NEUTRAL_ID if inv.empty else f"refs-{inv.fingerprint()}"
    if saved is not None and saved.dna_id == fresh_id:
        return saved
    return extract_style_dna(inv)


def needs_approval(dna: StyleDNA) -> bool:
    """Reference-derived styles must be approved before the first shot is built; the neutral default needs none."""
    return dna.source == "refs" and not dna.approved


def approve(review_dir: Path, dna: StyleDNA) -> StyleDNA:
    dna = dna.model_copy(update={"approved": True, "approved_id": dna.dna_id})
    save_style(review_dir, dna)
    return dna


_STYLE_STEPS: dict[str, tuple[str, ...]] = {
    "motion_speed": ("calm", "medium", "fast"),
    "typography_scale": ("medium", "large", "xlarge"),
    "composition_density": ("airy", "balanced", "dense"),
}


def revise_style(dna: StyleDNA, request: str) -> StyleDNA:
    """A natural-language tweak of the interpretation ("أهدى", "الخط أكبر", "faster") -> a new, UN-approved DNA."""
    import re

    req = request.lower()
    out = dna.model_copy(deep=True)

    def step(field: str, delta: int) -> None:
        order = _STYLE_STEPS[field]
        i = order.index(getattr(out, field))
        setattr(out, field, order[min(max(i + delta, 0), len(order) - 1)])

    if re.search(r"أهدى|اهدى|هادي|calm|slower|أبطأ", req):
        step("motion_speed", -1)
    elif re.search(r"أسرع|اسرع|faster|snappier", req):
        step("motion_speed", +1)
    if re.search(r"خط\S*\s*أكبر|كبر|bigger text|larger text", req):
        step("typography_scale", +1)
    elif re.search(r"خط\S*\s*أصغر|صغر الخط|smaller text", req):
        step("typography_scale", -1)
    if re.search(r"أخف|اخف|أنضف|airier|less busy|simpler", req):
        step("composition_density", -1)
    elif re.search(r"أزحم|denser|more busy", req):
        step("composition_density", +1)
    out.approved, out.approved_id = False, ""
    out.notes = [*out.notes, f"revised: {request.strip()}"]
    return out


def typography_to_px(dna: StyleDNA, frame_h: int) -> tuple[int, int]:
    """(headline_px, beat_px) for a frame height, from the type scale -- large enough to read on a phone."""
    base = {"medium": 0.044, "large": 0.052, "xlarge": 0.062}[dna.typography_scale]
    return round(base * frame_h * 1.0), round(base * frame_h * 0.6)


def describe(dna: StyleDNA, lang: str = "ar") -> str:
    """The interpretation shown to the user BEFORE the first shot (localized; measured vs default is explicit)."""
    from video_edit_agent.localization.interface import t

    measured = [k for k, v in dna.evidence.items() if v == "measured"]
    head = t("adv_style_head_refs", lang, n=len(dna.refs)) if dna.source == "refs" else t("adv_style_head_neutral", lang)
    parts: dict[str, Any] = {
        "density": t(f"adv_val_{dna.composition_density}", lang),
        "type": t(f"adv_val_{dna.typography_scale}", lang),
        "motion": t(f"adv_val_{dna.motion_speed}", lang),
        "easing": t(f"adv_val_{dna.easing_character}", lang),
        "state": f"{dna.avg_state_seconds:g}",
        "accent": t(f"adv_val_acc_{dna.accent_usage}", lang),
        "explainer": t(f"adv_val_{dna.primary_placement}", lang),
        "speaker": t(f"adv_val_{dna.secondary_placement}", lang),
        "balance": f"{round(dna.speaker_graphic_balance * 100)}",
    }
    body = t("adv_style_body", lang, **parts)
    tail = t("adv_style_measured", lang, n=len(measured)) if measured else t("adv_style_defaults", lang)
    return "\n".join([head, body, tail, t("adv_style_ask", lang)])
