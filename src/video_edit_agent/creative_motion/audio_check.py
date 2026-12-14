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
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from video_edit_agent.core.media import run

INTENT_FILE = "intent.json"
CLIPPING_PEAK_DBFS = -0.3
SFX_OVERPOWER_MEAN_DELTA_DB = 4.5
_ABS_TOL = 0.5   # seconds
_REL_TOL = 0.05  # 5 %

_VOL_MAX_RE = re.compile(r"max_volume:\s*([+-]?\d+(?:\.\d+)?|[+-]?inf)\s*dB\b", re.IGNORECASE)
_VOL_MEAN_RE = re.compile(r"mean_volume:\s*([+-]?\d+(?:\.\d+)?|[+-]?inf)\s*dB\b", re.IGNORECASE)
_EBUR_I_RE = re.compile(r"^\s*I:\s*([+-]?\d+(?:\.\d+)?|[+-]?inf)\s*LUFS\b", re.MULTILINE | re.IGNORECASE)
_EBUR_PEAK_RE = re.compile(r"^\s*Peak:\s*([+-]?\d+(?:\.\d+)?|[+-]?inf)\s*dBFS\b", re.MULTILINE | re.IGNORECASE)
_SILENCE_MARKERS = (
    "intentionally_silent",
    "intentionally silent",
    "intentional silence",
    "صمت مقصود",
)


@dataclass
class AudioMetrics:
    max_volume_dbfs: float | None = None
    mean_volume_dbfs: float | None = None
    integrated_lufs: float | None = None
    true_peak_dbfs: float | None = None

    def as_dict(self) -> dict[str, float | None]:
        return {
            "max_volume_dbfs": self.max_volume_dbfs,
            "mean_volume_dbfs": self.mean_volume_dbfs,
            "integrated_lufs": self.integrated_lufs,
            "true_peak_dbfs": self.true_peak_dbfs,
        }


@dataclass
class AudioCheck:
    ok: bool
    expected_audio: bool
    has_audio: bool
    audio_duration_s: float | None = None
    video_duration_s: float | None = None
    intentionally_silent: bool = False
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    voice_clarity_ok: bool = True
    render_metrics: AudioMetrics | None = None
    reference_metrics: AudioMetrics | None = None

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "expected_audio": self.expected_audio,
            "has_audio": self.has_audio,
            "audio_duration_s": self.audio_duration_s,
            "video_duration_s": self.video_duration_s,
            "intentionally_silent": self.intentionally_silent,
            "problems": list(self.problems),
            "warnings": list(self.warnings),
            "voice_clarity_ok": self.voice_clarity_ok,
            "render_metrics": self.render_metrics.as_dict() if self.render_metrics is not None else None,
            "reference_metrics": self.reference_metrics.as_dict() if self.reference_metrics is not None else None,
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


def _text_mentions_silence(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _SILENCE_MARKERS)


def _json_documents_silence(obj: object) -> bool:
    if isinstance(obj, str):
        return _text_mentions_silence(obj)
    if isinstance(obj, list):
        return any(_json_documents_silence(item) for item in obj)
    if isinstance(obj, dict):
        if obj.get("intentionally_silent") is True:
            return True
        return any(_json_documents_silence(val) for val in obj.values())
    return False


def has_documented_silence_intent(creative_dir: Path | None) -> bool:
    if creative_dir is None:
        return False
    cdir = Path(creative_dir)
    if is_intentionally_silent(cdir):
        return True
    pb_json = cdir / "production_brief.json"
    if pb_json.is_file():
        try:
            doc = json.loads(pb_json.read_text(encoding="utf-8"))
            if _json_documents_silence(doc):
                return True
        except (OSError, ValueError):
            pass
    pb_md = cdir / "production_brief.md"
    if pb_md.is_file():
        try:
            if _text_mentions_silence(pb_md.read_text(encoding="utf-8", errors="replace")):
                return True
        except OSError:
            pass
    return False


def _parse_finite_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def measure_audio_levels(path: Path) -> AudioMetrics:
    p = Path(path)
    if not p.is_file():
        return AudioMetrics()
    try:
        r = run(
            [
                "ffmpeg",
                "-hide_banner",
                "-nostats",
                "-i",
                str(p),
                "-vn",
                "-af",
                "volumedetect,ebur128=peak=true",
                "-f",
                "null",
                "-",
            ],
            timeout=60,
        )
    except (OSError, ValueError):
        return AudioMetrics()
    if r.returncode != 0:
        return AudioMetrics()
    output = "\n".join(part for part in (r.stderr, r.stdout) if part)
    max_m = _VOL_MAX_RE.search(output)
    mean_m = _VOL_MEAN_RE.search(output)
    summary_idx = output.rfind("Summary:")
    summary = output[summary_idx:] if summary_idx != -1 else output
    i_m = _EBUR_I_RE.search(summary)
    peak_m = _EBUR_PEAK_RE.search(summary)
    return AudioMetrics(
        max_volume_dbfs=_parse_finite_float(max_m.group(1)) if max_m else None,
        mean_volume_dbfs=_parse_finite_float(mean_m.group(1)) if mean_m else None,
        integrated_lufs=_parse_finite_float(i_m.group(1)) if i_m else None,
        true_peak_dbfs=_parse_finite_float(peak_m.group(1)) if peak_m else None,
    )


def check_voice_clarity(
    rendered: Path,
    clean_video: Path | None = None,
    *,
    creative_dir: Path | None = None,
    allow_silent: bool = False,
    clipping_threshold_dbfs: float = CLIPPING_PEAK_DBFS,
    overpower_delta_db: float = SFX_OVERPOWER_MEAN_DELTA_DB,
) -> tuple[bool, list[str], AudioMetrics, AudioMetrics | None]:
    if allow_silent or (creative_dir is not None and is_intentionally_silent(creative_dir)):
        return True, [], AudioMetrics(), None

    render_metrics = measure_audio_levels(Path(rendered))
    ref_metrics = (
        measure_audio_levels(Path(clean_video))
        if clean_video is not None and Path(clean_video).is_file()
        else None
    )

    ok = True
    warnings: list[str] = []

    peaks = [v for v in (render_metrics.max_volume_dbfs, render_metrics.true_peak_dbfs) if v is not None]
    if peaks and max(peaks) >= clipping_threshold_dbfs:
        ok = False
        warnings.append(
            f"Rendered audio peaks at {max(peaks):.1f} dBFS (>= {clipping_threshold_dbfs:.1f} dBFS): "
            "clipping risk. Lower secondary <Audio> volume or overall mix gain."
        )

    if ref_metrics is not None:
        ref_audible = (
            (ref_metrics.mean_volume_dbfs is not None and ref_metrics.mean_volume_dbfs > -70.0)
            or (ref_metrics.integrated_lufs is not None and ref_metrics.integrated_lufs > -65.0)
        )
        if ref_audible:
            if render_metrics.integrated_lufs is not None and ref_metrics.integrated_lufs is not None:
                render_level = render_metrics.integrated_lufs
                ref_level = ref_metrics.integrated_lufs
                unit = "LUFS"
            elif render_metrics.mean_volume_dbfs is not None and ref_metrics.mean_volume_dbfs is not None:
                render_level = render_metrics.mean_volume_dbfs
                ref_level = ref_metrics.mean_volume_dbfs
                unit = "dBFS"
            else:
                render_level = ref_level = None
                unit = ""
            if render_level is not None and ref_level is not None and (render_level - ref_level) >= overpower_delta_db:
                ok = False
                warnings.append(
                    f"Rendered mix ({render_level:.1f} {unit}) is {render_level - ref_level:.1f} dB louder than "
                    f"clean speech ({ref_level:.1f} {unit}): secondary SFX/music may overpower speech clarity. "
                    "Lower secondary <Audio> volume and duck under speech."
                )

        if (
            ref_metrics.mean_volume_dbfs is not None
            and ref_metrics.mean_volume_dbfs > -55.0
            and render_metrics.max_volume_dbfs is not None
            and render_metrics.max_volume_dbfs <= -70.0
            and render_metrics.mean_volume_dbfs is not None
            and render_metrics.mean_volume_dbfs <= -75.0
            and not has_documented_silence_intent(creative_dir)
        ):
            ok = False
            warnings.append(
                "Rendered audio is effectively muted/silent while the clean video has audible speech. "
                "Verify speech is not muted, or document intentional silence."
            )

    return ok, warnings, render_metrics, ref_metrics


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


def _outro_tail_from_brief(creative_dir: Path | None) -> float:
    if creative_dir is None:
        return 0.0
    pb_json = Path(creative_dir) / "production_brief.json"
    if not pb_json.is_file():
        return 0.0
    try:
        doc = json.loads(pb_json.read_text(encoding="utf-8"))
        raw = doc.get("outro_tail_s") if isinstance(doc, dict) else None
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw)):
            return max(0.0, float(raw))
    except (OSError, ValueError):
        pass
    return 0.0


def check_render_audio(
    rendered: Path,
    clean_video: Path | None,
    *,
    expect_audio: bool | None = None,
    allow_silent: bool = False,
    creative_dir: Path | None = None,
    outro_tail_s: float | None = None,
    check_clarity: bool = True,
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
    eff_tail = (
        max(0.0, float(outro_tail_s))
        if outro_tail_s is not None
        else _outro_tail_from_brief(creative_dir)
    )
    if a is not None and v is not None:
        effective_v = max(0.0, v - eff_tail)
        if a < effective_v - max(_ABS_TOL, _REL_TOL * v):
            res.ok = False
            res.problems.append(
                f"The audio track is {a:.1f}s but the video is {v:.1f}s: the speech stops early. "
                "Check the <Audio> element covers the whole composition."
            )
    if res.ok and res.has_audio and check_clarity and not allow_silent:
        clarity_ok, clarity_warnings, render_metrics, ref_metrics = check_voice_clarity(
            rendered,
            clean_video,
            creative_dir=creative_dir,
            allow_silent=allow_silent,
        )
        res.voice_clarity_ok = clarity_ok
        res.warnings = clarity_warnings
        res.render_metrics = render_metrics
        res.reference_metrics = ref_metrics
    return res


__all__ = [
    "CLIPPING_PEAK_DBFS",
    "INTENT_FILE",
    "SFX_OVERPOWER_MEAN_DELTA_DB",
    "AudioCheck",
    "AudioMetrics",
    "check_render_audio",
    "check_voice_clarity",
    "has_documented_silence_intent",
    "intent_path",
    "is_intentionally_silent",
    "load_intent",
    "measure_audio_levels",
    "set_intentionally_silent",
]
