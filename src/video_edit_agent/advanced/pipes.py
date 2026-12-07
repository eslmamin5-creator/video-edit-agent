"""Raw-frame ffmpeg pipes (argument arrays only, no shell). `core.media.run` is text-mode, so streaming raw
frames needs `Popen`; the same rules apply: list arguments, never a shell string."""
from __future__ import annotations

import subprocess
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from video_edit_agent.core.media import MediaError


def decode_frames(
    path: Path | str, width: int, height: int, *, fps: float | None = None, start: float | None = None,
    limit: int | None = None, crop: bool = False,
) -> Iterator[np.ndarray]:
    """RGB uint8 frames (H, W, 3) of `path` scaled to width x height."""
    cmd = ["ffmpeg", "-v", "error"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(path)]
    vf = []
    if fps:
        vf.append(f"fps={fps}")
    vf.append(f"scale={width}:{height}")
    cmd += ["-vf", ",".join(vf), "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = width * height * 3
    n = 0
    try:
        while limit is None or n < limit:
            buf = proc.stdout.read(size)  # type: ignore[union-attr]
            if len(buf) < size:
                break
            yield np.frombuffer(buf, np.uint8).reshape(height, width, 3)
            n += 1
    finally:
        proc.kill()
        proc.wait()


class FrameEncoder:
    """Feeds raw RGB frames to ffmpeg and muxes `audio` (already cut to the shot) into an H.264/AAC mp4."""

    def __init__(self, out: Path, width: int, height: int, fps: int, audio: Path | None = None, crf: int = 18):
        self.out = Path(out)
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
               "-r", str(fps), "-i", "-"]
        if audio is not None:
            cmd += ["-i", str(audio), "-map", "0:v", "-map", "1:a?", "-c:a", "aac", "-b:a", "192k", "-shortest"]
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p", "-r", str(fps),
                "-movflags", "+faststart", str(self.out)]
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    def write(self, frame: np.ndarray) -> None:
        try:
            self._proc.stdin.write(np.ascontiguousarray(frame, dtype=np.uint8).tobytes())  # type: ignore[union-attr]
        except (BrokenPipeError, OSError) as exc:
            raise MediaError(f"ffmpeg encoder closed early: {self._proc.stderr.read().decode(errors='replace')[-400:]}") from exc  # type: ignore[union-attr]

    def close(self) -> Path:
        self._proc.stdin.close()  # type: ignore[union-attr]
        err = self._proc.stderr.read().decode(errors="replace")  # type: ignore[union-attr]
        code = self._proc.wait()
        if code != 0 or not self.out.exists():
            raise MediaError(f"ffmpeg encode failed: {err[-600:]}")
        return self.out
