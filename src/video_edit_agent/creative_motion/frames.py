"""Cheap, generic frame access: representative frames and contact sheets for any video.

Used for reference videos (so the model can actually look at them) and for rendered previews (visual QA).
No analysis happens here: no classification, no similarity score. Frames are evenly spread from the beginning
through the middle to the end, which gives distinct moments for any clip.
"""
from __future__ import annotations

from pathlib import Path

from video_edit_agent.core.media import MediaError, probe, run


class FrameExtractionError(RuntimeError):
    pass


def spread_times(duration: float, count: int) -> list[float]:
    """`count` timestamps from near the start to near the end (always includes both ends and the middle)."""
    count = max(1, int(count))
    if duration <= 0:
        return [0.0]
    if count == 1:
        return [duration / 2]
    lo, hi = min(0.05, duration / 4), max(duration - 0.1, duration * 0.9)
    times = [lo + (hi - lo) * i / (count - 1) for i in range(count)]
    return [round(t, 3) for t in times]


def extract_frames(
    video: Path, out_dir: Path, *, times: list[float] | None = None, count: int = 6,
    height: int = 720, prefix: str = "frame",
) -> list[tuple[float, Path]]:
    """Writes one JPEG per timestamp and returns (time, path) pairs for the frames that were produced."""
    video, out_dir = Path(video), Path(out_dir)
    try:
        duration = probe(video).duration
    except MediaError as exc:
        raise FrameExtractionError(f"cannot read {video.name}: {exc}") from exc
    out_dir.mkdir(parents=True, exist_ok=True)
    wanted = times if times is not None else spread_times(duration, count)
    produced: list[tuple[float, Path]] = []
    for i, t in enumerate(wanted, start=1):
        t = max(0.0, min(float(t), max(duration - 0.04, 0.0)))
        target = out_dir / f"{prefix}-{i:02d}.jpg"
        proc = run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
             "-frames:v", "1", "-vf", f"scale=-2:{int(height)}", "-q:v", "3", str(target)],
            timeout=60,
        )
        if proc.returncode == 0 and target.is_file():
            produced.append((t, target))
    if not produced:
        raise FrameExtractionError(f"no frames could be extracted from {video.name}")
    return produced


def contact_sheet(frames: list[tuple[float, Path]], out: Path, *, cols: int = 3, thumb_width: int = 360) -> Path:
    """One image with every frame in a grid, each labelled with its timestamp."""
    from PIL import Image, ImageDraw

    images = []
    for t, p in frames:
        im = Image.open(p).convert("RGB")
        h = max(1, round(im.height * thumb_width / im.width))
        images.append((t, im.resize((thumb_width, h))))
    cols = max(1, min(cols, len(images)))
    rows = -(-len(images) // cols)
    cell_h = max(im.height for _, im in images)
    sheet = Image.new("RGB", (cols * thumb_width, rows * cell_h), (16, 16, 16))
    draw = ImageDraw.Draw(sheet)
    for i, (t, im) in enumerate(images):
        x, y = (i % cols) * thumb_width, (i // cols) * cell_h
        sheet.paste(im, (x, y))
        draw.rectangle((x, y, x + 62, y + 14), fill=(0, 0, 0))
        draw.text((x + 3, y + 2), f"{t:.2f}s", fill=(255, 255, 255))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=88)
    return out


def frames_and_sheet(
    video: Path, out_dir: Path, *, times: list[float] | None = None, count: int = 6, prefix: str = "frame",
    sheet_name: str | None = None, height: int = 720,
) -> tuple[list[tuple[float, Path]], Path]:
    got = extract_frames(video, out_dir, times=times, count=count, prefix=prefix, height=height)
    sheet = contact_sheet(got, Path(out_dir) / (sheet_name or f"{prefix}-sheet.jpg"))
    return got, sheet


__all__ = ["FrameExtractionError", "contact_sheet", "extract_frames", "frames_and_sheet", "spread_times"]
