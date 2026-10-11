"""Did the rendered video keep the speech?

A creative composition that mutes every video layer and forgets an `<Audio>` renders "successfully" with no sound
at all. This is a presence/duration check, never a loudness or style judgement:

  - the render has an audio stream when the clean video it was built from has one,
  - that audio stream's duration is plausible against the rendered video.

A composition that is meant to be silent says so with `videoedit studio silent <video>` (persisted in
`edit/creative/intent.json`), or once with `studio render --allow-silent`.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from video_edit_agent.core.media import run

INTENT_FILE = "intent.json"
_ABS_TOL = 0.5   # seconds
_REL_TOL = 0.05  # 5 %


@dataclass
class AudioCheck:
    ok: bool
    expected_audio: bool
    has_audio: bool
    audio_duration_s: float | None = None
    video_duration_s: float | None = None
    intentionally_silent: bool = False
    problems: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "ok": self.ok, "expected_audio": self.expected_audio, "has_audio": self.has_audio,
            "audio_duration_s": self.audio_duration_s, "video_duration_s": self.video_duration_s,
            "intentionally_silent": self.intentionally_silent, "problems": list(self.problems),
        }


def intent_path(creative_dir: Path) -> Path:
    return Path(creative_dir) / INTENT_FILE


def load_intent(creative_dir: Path) -> dict:
    try:
        data = json.loads(intent_path(creative_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def is_intentionally_silent(creative_dir: Path) -> bool:
    return bool(load_intent(creative_dir).get("intentionally_silent"))


def set_intentionally_silent(creative_dir: Path, silent: bool, reason: str = "") -> Path:
    p = intent_path(creative_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = load_intent(creative_dir)
    data["intentionally_silent"] = bool(silent)
    if reason:
        data["reason"] = reason
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _streams(path: Path) -> tuple[list[dict], float | None]:
    r = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {Path(path).name}: {(r.stderr or '').strip()[-200:]}")
    data = json.loads(r.stdout or "{}")
    try:
        fmt_dur = float(data.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        fmt_dur = None
    return data.get("streams", []), fmt_dur


def _dur(stream: dict, fallback: float | None) -> float | None:
    try:
        return float(stream.get("duration"))
    except (TypeError, ValueError):
        return fallback


def check_render_audio(
    rendered: Path, clean_video: Path | None, *, expect_audio: bool | None = None, allow_silent: bool = False,
) -> AudioCheck:
    """Validates `rendered` against the clean video it was built from. `expect_audio` overrides the default
    (expected exactly when the clean video has an audio stream). A silent intent passes without any audio."""
    streams, fmt_dur = _streams(Path(rendered))
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if expect_audio is None:
        if clean_video is not None and Path(clean_video).is_file():
            expect_audio = any(s.get("codec_type") == "audio" for s in _streams(Path(clean_video))[0])
        else:
            expect_audio = True
    res = AudioCheck(
        ok=True, expected_audio=bool(expect_audio), has_audio=audio is not None,
        video_duration_s=_dur(video, fmt_dur) if video else fmt_dur, intentionally_silent=allow_silent,
    )
    if audio is not None:
        res.audio_duration_s = _dur(audio, fmt_dur)
    if allow_silent or not expect_audio:
        return res
    if audio is None:
        res.ok = False
        res.problems.append(
            "The render has no audio track, but the source video has speech. Add an <Audio> (or an unmuted video "
            "layer) of staticFile('clean.mp4') to the composition. If the video is meant to be silent, declare it: "
            "`videoedit studio silent <video>`."
        )
        return res
    a, v = res.audio_duration_s, res.video_duration_s
    if a is not None and v is not None and a < v - max(_ABS_TOL, _REL_TOL * v):
        res.ok = False
        res.problems.append(
            f"The audio track is {a:.1f}s but the video is {v:.1f}s: the speech stops early. "
            "Check the <Audio> element covers the whole composition."
        )
    return res


__all__ = [
    "INTENT_FILE",
    "AudioCheck",
    "check_render_audio",
    "intent_path",
    "is_intentionally_silent",
    "load_intent",
    "set_intentionally_silent",
]
