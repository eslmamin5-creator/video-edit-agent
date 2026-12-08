"""Behind-subject compositing (spec section 16): places a motion graphic
or B-roll overlay BEHIND the on-camera subject rather than on top of it, by
cutting the subject out of the top layer with the segmentation mask.

Graceful degradation is central here: if segmentation is unavailable, or the
mask confidence is too low, `plan_overlay()` returns a plain foreground
overlay (the pre-existing, always-safe behavior) instead of failing.
"""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from video_edit_agent.core.media import content_hash, probe, run
from video_edit_agent.core.schemas import EDL, EDLClip
from video_edit_agent.creative_motion.frames import spread_times
from video_edit_agent.subject import mask_cache
from video_edit_agent.subject.detect import SubjectDetectionUnavailable
from video_edit_agent.subject.refine import (
    REFINE_VERSION,
    MatteReport,
    refine_alpha,
    refine_matte,
    stabilize_temporal,
    to_canvas,
)
from video_edit_agent.subject.segment import (
    DEFAULT_SAMPLE_FPS,
    SegmentedClip,
    resolve_sample_fps,
    segment_clip,
)
from video_edit_agent.subject.track import MaskTrack

MIN_USABLE_CONFIDENCE = 0.05


@dataclass
class CompositingPlan:
    behind_subject: bool
    mask_frames_path: Path | None
    reason: str


def plan_behind_subject_overlay(
    source_path: Path,
    start: float,
    end: float,
    cache_dir: Path,
    sample_fps: float | None = DEFAULT_SAMPLE_FPS,
) -> CompositingPlan:
    """Attempt to build a behind-subject compositing plan for a clip window.

    Returns `behind_subject=False` (safe fallback to a plain overlay) if:
    - mediapipe/segmentation isn't installed
    - ffmpeg frame extraction failed / clip window is degenerate
    - the resulting masks are essentially empty (no subject detected)
    """
    sample_fps = resolve_sample_fps(sample_fps)
    cached = mask_cache.load(cache_dir, source_path, start, end, sample_fps)
    if cached is not None and cached.masks:
        clip = cached
    else:
        try:
            clip = segment_clip(source_path, start, end, sample_fps)
        except SubjectDetectionUnavailable as exc:
            return CompositingPlan(behind_subject=False, mask_frames_path=None, reason=str(exc))

        if clip.masks:
            mask_cache.save(cache_dir, source_path, start, end, sample_fps, clip)

    if not clip.masks:
        return CompositingPlan(
            behind_subject=False, mask_frames_path=None, reason="no frames extracted for segmentation"
        )

    track = MaskTrack(clip)
    avg_confidence = sum(float(m.mean()) for m in clip.masks) / len(clip.masks)
    if avg_confidence < MIN_USABLE_CONFIDENCE:
        return CompositingPlan(
            behind_subject=False, mask_frames_path=None, reason="no confident subject mask found"
        )

    cache_path = mask_cache.cache_path(cache_dir, source_path, start, end, sample_fps)
    del track  # tracking is used by render-time filter graph construction, not needed further here
    return CompositingPlan(behind_subject=True, mask_frames_path=cache_path, reason="ok")


# --------------------------------------------------------------------------
# Real production compositing (spec Phase 2 section 25)
# --------------------------------------------------------------------------
#
# The base timeline (the concatenated EDL) already contains the on-camera
# subject baked into the full frame together with the background -- there is
# no separately rendered "background-only" plate. So "behind subject"
# compositing is achieved without any matte/keying magic: a graphic overlay
# is drawn on top of the full frame first (which incidentally covers the
# subject), and then a subject-only cutout (RGBA, background transparent via
# the segmentation mask as alpha) is drawn on top of THAT -- restoring the
# subject in front of the graphic. `render/composition.py::build_filter_complex`
# needs no changes for this: ordinary sequential `overlay` filter stacking
# (ffmpeg's overlay filter already respects an RGBA input's alpha channel)
# does the job, as long as the two overlays are appended to the plan in the
# right order (see `core/pipeline.py`).


def find_enclosing_clip(edl: EDL, start: float, end: float) -> EDLClip | None:
    """Finds the single EDL clip whose timeline window fully contains
    [start, end). Behind-subject compositing is only attempted when a motion
    window maps cleanly onto one source clip; if it spans a cut, callers
    should fall back to a plain overlay rather than trying to stitch cutouts
    from two different source clips together."""
    for clip in edl.clips:
        if clip.timeline_in <= start and end <= clip.timeline_out:
            return clip
    return None


def to_source_window(clip: EDLClip, timeline_start: float, timeline_end: float) -> tuple[float, float]:
    """Maps a [timeline_start, timeline_end) window back to source-file time
    for `clip`, accounting for the clip's playback speed."""
    speed = clip.speed if clip.speed else 1.0
    src_start = clip.source_in + (timeline_start - clip.timeline_in) * speed
    src_end = clip.source_in + (timeline_end - clip.timeline_in) * speed
    return src_start, src_end


def _cutout_cache_path(
    cache_dir: Path, source_path: Path, start: float, end: float, sample_fps: float,
    output_size: tuple[int, int] | None = None, refine: bool = False,
) -> Path:
    file_hash = content_hash(source_path)
    size = f"_{output_size[0]}x{output_size[1]}" if output_size else ""
    tag = f"_{REFINE_VERSION}" if refine else ""
    return cache_dir / f"{file_hash}_{start:.3f}_{end:.3f}_{sample_fps:.2f}{size}{tag}_cutout.mov"


def load_subject_clip(
    source_path: Path, start: float, end: float, cache_dir: Path, sample_fps: float | None = DEFAULT_SAMPLE_FPS,
) -> SegmentedClip | None:
    """The sampled subject masks for a source window (cached). None when
    segmentation is unavailable, extracts nothing, or finds no confident subject."""
    sample_fps = resolve_sample_fps(sample_fps)
    clip = mask_cache.load(cache_dir, source_path, start, end, sample_fps)
    if clip is None or not clip.masks:
        try:
            clip = segment_clip(source_path, start, end, sample_fps)
        except SubjectDetectionUnavailable:
            return None
        if not clip.masks:
            return None
        mask_cache.save(cache_dir, source_path, start, end, sample_fps, clip)
    if sum(float(m.mean()) for m in clip.masks) / len(clip.masks) < MIN_USABLE_CONFIDENCE:
        return None
    return clip


def stabilized_clip(clip: SegmentedClip, size: tuple[int, int]) -> SegmentedClip:
    """`clip` framed to the render canvas `size` with the samples blended over
    their neighbours (`refine.stabilize_temporal`). This is the mask the cutout
    and the behind-subject placement search both use, so they agree."""
    framed = [to_canvas(m, size) for m in clip.masks]
    return SegmentedClip(
        source_path=clip.source_path, fps_sampled=clip.fps_sampled, frame_times=list(clip.frame_times),
        masks=stabilize_temporal(framed),
    )


def canvas_frames(clip: SegmentedClip, size: tuple[int, int]) -> list[np.ndarray]:
    """The source frames at the times of `clip`'s mask samples, framed like the render
    canvas (uint8 HxWx3): the picture the colour evidence of the matte is read from.
    Empty when ffmpeg cannot extract them."""
    from PIL import Image

    if not clip.frame_times:
        return []
    width, height = size
    start = clip.frame_times[0]
    duration = len(clip.frame_times) / clip.fps_sampled
    end_t = start + duration
    with tempfile.TemporaryDirectory() as tmp:
        pattern = str(Path(tmp) / "f_%05d.png")
        vf = (
            f"trim=start={start:.6f}:end={end_t:.6f},setpts=PTS-STARTPTS,"
            f"fps={clip.fps_sampled},scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
        )
        result = run(
            [
                "ffmpeg", "-y", "-i", clip.source_path,
                "-vf", vf,
                pattern,
            ],
            timeout=180,
        )
        if result.returncode != 0:
            return []
        frames = [np.array(Image.open(f).convert("RGB")) for f in sorted(Path(tmp).glob("f_*.png"))]
    if not frames:
        return []
    while len(frames) < len(clip.frame_times):  # the last sample can fall past the end of the footage
        frames.append(frames[-1])
    return frames[: len(clip.frame_times)]


def refined_canvas_masks(
    clip: SegmentedClip, size: tuple[int, int],
) -> tuple[list[float], list[np.ndarray], list[MatteReport]]:
    """(sample times, hair-safe alpha at canvas size, what the refinement did to each)
    for the placement search: the stabilised samples through `refine_matte` with the
    picture of each sample as the colour guide, exactly the maths of the cutout (which
    then runs it on every output frame). Without frames there is no colour guide, so
    the reports say `evidence_used=False` and the gate rejects the matte."""
    stable = stabilized_clip(clip, size)
    frames = canvas_frames(clip, size)
    masks: list[np.ndarray] = []
    reports: list[MatteReport] = []
    for i, m in enumerate(stable.masks):
        alpha, report = refine_matte(m, frames[i] if i < len(frames) else None)
        masks.append(alpha)
        reports.append(report)
    return list(stable.frame_times), masks, reports


def render_subject_cutout(
    source_path: Path,
    start: float,
    end: float,
    cache_dir: Path,
    sample_fps: float | None = DEFAULT_SAMPLE_FPS,
    output_fps: float = 30.0,
    output_size: tuple[int, int] | None = None,
    refine: bool = False,
) -> Path | None:
    """Produces (and caches) an RGBA video of just the on-camera subject cut
    out of `source_path` between [start, end), using the segmentation mask
    (interpolated onto every output frame via `MaskTrack`) as the alpha
    channel. Encoded with `qtrle` (lossless, alpha-capable) so it can be
    layered back into the ffmpeg filter graph as a normal overlay input.

    `output_size` scales-to-cover and centre-crops the frames to the render
    canvas so the cutout is not stored at source (4K) resolution. `refine` runs
    the deterministic, hair-safe matte (`subject/refine.py`: temporal blend, core
    clean-up, colour evidence for hair the model missed, outward feather); it needs
    `output_size`. The RGB of every cutout frame is the ORIGINAL source frame; only the
    alpha comes from the matte.

    Returns None (never raises) if segmentation is unavailable, extraction
    fails, or no usable mask was found -- callers must fall back to a plain
    foreground overlay (spec section 26) and log the fallback.
    """
    sample_fps = resolve_sample_fps(sample_fps)
    if end <= start:
        return None

    refine = refine and output_size is not None
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_path = _cutout_cache_path(cache_dir, source_path, start, end, sample_fps, output_size, refine)
    if out_path.exists():
        return out_path

    clip = load_subject_clip(source_path, start, end, cache_dir, sample_fps)
    if clip is None:
        return None
    if refine:
        clip = stabilized_clip(clip, output_size)
    track = MaskTrack(clip)

    from PIL import Image

    frame_filter = f"trim=start={start:.6f}:end={end:.6f},setpts=PTS-STARTPTS,fps={output_fps}"
    if output_size is not None:
        w, h = output_size
        frame_filter += f",scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        frame_pattern = str(tmp_path / "src_%05d.png")
        extract = run(
            [
                "ffmpeg", "-y", "-i", str(source_path),
                "-vf", frame_filter, frame_pattern,
            ],
            timeout=180,
        )
        if extract.returncode != 0:
            return None
        frame_files = sorted(tmp_path.glob("src_*.png"))
        if not frame_files:
            return None

        rgba_dir = tmp_path / "rgba"
        rgba_dir.mkdir()
        for i, frame_path in enumerate(frame_files):
            t = start + i / output_fps
            mask = track.mask_at(t)
            image = Image.open(frame_path).convert("RGB")
            if refine and mask is not None:
                mask = refine_alpha(mask, np.array(image))
            if mask is None:
                alpha = np.zeros((image.height, image.width), dtype=np.uint8)
            elif mask.shape[:2] != (image.height, image.width):
                mask_img = Image.fromarray((np.clip(mask, 0.0, 1.0) * 255).astype(np.uint8)).resize(
                    (image.width, image.height), Image.BILINEAR
                )
                alpha = np.array(mask_img)
            else:
                alpha = (np.clip(mask, 0.0, 1.0) * 255).astype(np.uint8)
            rgba = np.dstack([np.array(image), alpha])
            Image.fromarray(rgba, mode="RGBA").save(rgba_dir / f"rgba_{i:05d}.png")

        encode = run(
            [
                "ffmpeg", "-y", "-framerate", str(output_fps), "-i", str(rgba_dir / "rgba_%05d.png"),
                "-c:v", "qtrle", str(out_path),
            ],
            timeout=300,
        )
        if encode.returncode != 0 or not out_path.exists():
            return None

    return out_path


@dataclass
class MatteEdgeQAResult:
    qa_sheet_path: Path
    timestamps_s: list[float]
    frame_count: int
    background_modes: tuple[str, ...] = ("original", "checkerboard", "magenta")


def _qa_label_font(thumb_width: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    size = max(11, min(18, thumb_width // 24))
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _draw_panel_label(
    draw: ImageDraw.ImageDraw,
    panel_x: int,
    panel_w: int,
    panel_h: int,
    text: str,
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
) -> None:
    if not text or panel_w < 8 or panel_h < 8:
        return
    margin = min(6, max(2, panel_w // 20), max(2, panel_h // 20))
    pad_x = 5
    pad_y = 3
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    text_w = max(1, right - left)
    text_h = max(1, bottom - top)
    x0 = panel_x + margin
    y0 = margin
    x1 = min(panel_x + panel_w - 2, x0 + text_w + 2 * pad_x)
    y1 = min(panel_h - 2, y0 + text_h + 2 * pad_y)
    if x1 <= x0 or y1 <= y0:
        return
    draw.rounded_rectangle((x0, y0, x1, y1), radius=4, fill=(14, 14, 18))
    draw.text((x0 + pad_x - left, y0 + pad_y - top), text, fill=(248, 248, 248), font=font)


def composite_matte_qa_row(
    source_rgb: np.ndarray,
    matte_rgba: np.ndarray,
    *,
    label: str = "",
    thumb_width: int = 360,
    checker_size: int = 16,
    magenta_rgb: tuple[int, int, int] = (255, 0, 255),
) -> Image.Image:
    """Build a 3-panel RGB QA strip: `[Original | Checkerboard | Magenta]`."""
    if thumb_width < 1:
        raise ValueError("thumb_width must be >= 1")
    if checker_size < 1:
        raise ValueError("checker_size must be >= 1")

    src_img = Image.fromarray(np.asarray(source_rgb, dtype=np.uint8)).convert("RGB")
    matte_img = Image.fromarray(np.asarray(matte_rgba, dtype=np.uint8)).convert("RGBA")

    src_w, src_h = src_img.size
    thumb_h = max(1, round(src_h * thumb_width / max(1, src_w)))
    target_size = (thumb_width, thumb_h)
    if src_img.size != target_size:
        src_img = src_img.resize(target_size, Image.Resampling.LANCZOS)
    if matte_img.size != target_size:
        matte_img = matte_img.resize(target_size, Image.Resampling.BILINEAR)

    matte_f = np.asarray(matte_img, dtype=np.float32)
    fg_rgb = matte_f[:, :, :3]
    alpha = matte_f[:, :, 3:4] / 255.0

    yy = np.arange(thumb_h)[:, None] // checker_size
    xx = np.arange(thumb_width)[None, :] // checker_size
    checker_gray = np.where(((yy + xx) % 2) == 0, 220.0, 60.0).astype(np.float32)
    checker_bg = np.repeat(checker_gray[:, :, None], 3, axis=2)

    magenta_bg = np.empty((thumb_h, thumb_width, 3), dtype=np.float32)
    magenta_bg[:, :, 0] = float(magenta_rgb[0])
    magenta_bg[:, :, 1] = float(magenta_rgb[1])
    magenta_bg[:, :, 2] = float(magenta_rgb[2])

    on_checker = np.clip(np.rint(fg_rgb * alpha + checker_bg * (1.0 - alpha)), 0, 255).astype(np.uint8)
    on_magenta = np.clip(np.rint(fg_rgb * alpha + magenta_bg * (1.0 - alpha)), 0, 255).astype(np.uint8)

    row = Image.new("RGB", (thumb_width * 3, thumb_h))
    row.paste(src_img, (0, 0))
    row.paste(Image.fromarray(on_checker, mode="RGB"), (thumb_width, 0))
    row.paste(Image.fromarray(on_magenta, mode="RGB"), (thumb_width * 2, 0))

    draw = ImageDraw.Draw(row)
    font = _qa_label_font(thumb_width)
    orig_label = f"orig {label}".strip()
    for panel_idx, panel_label in enumerate((orig_label, "checkerboard", "magenta")):
        _draw_panel_label(draw, panel_idx * thumb_width, thumb_width, thumb_h, panel_label, font)
    return row


def _extract_matte_rgba_frame(matte_video: Path, timestamp: float, out_png: Path) -> bool:
    """Extract one RGBA frame from `matte_video` at `timestamp`.

    For `.webm` VP9 alpha files, `-c:v libvpx-vp9` must precede `-i` so ffmpeg
    decodes the alpha plane (`yuva420p` -> `rgba`); falls back to standard
    decode for non-webm inputs or if `libvpx-vp9` fails.
    """
    t_str = f"{max(0.0, timestamp):.3f}"
    attempts: list[list[str]] = []
    if matte_video.suffix.lower() == ".webm":
        attempts.append(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-c:v", "libvpx-vp9", "-i", str(matte_video),
                "-ss", t_str, "-frames:v", "1", "-pix_fmt", "rgba", str(out_png),
            ]
        )
    attempts.append(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(matte_video),
            "-ss", t_str, "-frames:v", "1", "-pix_fmt", "rgba", str(out_png),
        ]
    )
    for cmd in attempts:
        proc = run(cmd, timeout=60)
        if proc.returncode == 0 and out_png.is_file():
            return True
    return False


def build_matte_edge_qa_sheet(
    source_video: Path,
    matte_video: Path,
    out_path: Path,
    *,
    start: float = 0.0,
    end: float | None = None,
    count: int = 4,
    thumb_width: int = 360,
    checker_size: int = 16,
    magenta_rgb: tuple[int, int, int] = (255, 0, 255),
) -> MatteEdgeQAResult:
    """Build a multi-row JPEG contact sheet inspecting matte edges against
    original, high-contrast checkerboard, and magenta backgrounds."""
    source_video = Path(source_video)
    matte_video = Path(matte_video)
    out_path = Path(out_path)

    if not source_video.exists():
        raise FileNotFoundError(f"source_video not found: {source_video}")
    if not matte_video.exists():
        raise FileNotFoundError(f"matte_video not found: {matte_video}")
    if count < 1:
        raise ValueError("count must be >= 1")

    if end is not None:
        if end <= start:
            raise ValueError("end must be greater than start")
        duration = float(end - start)
    else:
        duration = float(probe(matte_video).duration)

    max_offset = max(duration - 0.04, 0.0)
    raw_offsets = spread_times(duration, count)
    offsets = [max(0.0, min(float(t), max_offset)) for t in raw_offsets]

    rows: list[Image.Image] = []
    extracted_times: list[float] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for idx, offset_t in enumerate(offsets):
            src_t = max(0.0, start + offset_t)
            matte_png = tmp_dir / f"matte_{idx:03d}.png"
            src_png = tmp_dir / f"src_{idx:03d}.png"

            if not _extract_matte_rgba_frame(matte_video, offset_t, matte_png):
                continue

            src_proc = run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(source_video),
                    "-ss", f"{src_t:.3f}", "-frames:v", "1", str(src_png),
                ],
                timeout=60,
            )
            if src_proc.returncode != 0 or not src_png.is_file():
                continue

            with Image.open(src_png) as src_im:
                src_rgb = np.array(src_im.convert("RGB"))
            with Image.open(matte_png) as matte_im:
                matte_rgba = np.array(matte_im.convert("RGBA"))

            rows.append(
                composite_matte_qa_row(
                    src_rgb,
                    matte_rgba,
                    label=f"t={src_t:.2f}s",
                    thumb_width=thumb_width,
                    checker_size=checker_size,
                    magenta_rgb=magenta_rgb,
                )
            )
            extracted_times.append(round(src_t, 3))

    if not rows:
        raise RuntimeError(f"No frame pairs could be extracted from {source_video} and {matte_video}")

    total_w = rows[0].width
    total_h = sum(r.height for r in rows)
    sheet = Image.new("RGB", (total_w, total_h))
    y_cursor = 0
    for row in rows:
        sheet.paste(row, (0, y_cursor))
        y_cursor += row.height

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="JPEG", quality=90)
    return MatteEdgeQAResult(
        qa_sheet_path=out_path,
        timestamps_s=extracted_times,
        frame_count=len(rows),
    )
