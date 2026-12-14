"""Production Brief Compiler (`edit/creative/production_brief.md` + `.json`).

Compiles creative direction (`edit/creative/brief.md`, `reference_analysis.json`,
`workspace/public/meta.json`, `workspace/public/transcript.json`, and optional
`moments.json`) into a structured, beat-level production specification before
Remotion TSX authoring.

Design rules:
- Zero restricted visual-style vocabularies: `medium` and `speaker_treatment`
  are completely free-form descriptive strings driven by meaning, reference,
  brand, and rhythm.
- Non-negotiable dialect preservation: spoken Arabic dialect is NEVER
  translated, rewritten, or formalized. Both `timing.transcript_sync` and
  `on_screen_text` are validated against the verbatim spoken transcript using
  `video_edit_agent.language.dialect_guard.check_no_dialect_substitution()`.
- No private absolute paths persisted in `production_brief.json` or
  `production_brief.md`.
- Strictly structural, timing (`meta.json`), reference-link, and dialect
  validation — no automated taste or aesthetic scoring.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import reference_analysis as ref_analysis_mod
from video_edit_agent.creative_motion.arabic_typography import (
    apply_behind_subject_kashida,
    behind_subject_typography_layout,
)
from video_edit_agent.language import dialect_guard

SCHEMA_VERSION = 1
PRODUCTION_BRIEF_MD = "production_brief.md"
PRODUCTION_BRIEF_JSON = "production_brief.json"
STATUS_COMPLETE = "complete"
STATUS_DRAFT = "draft"
VALID_STATUSES = (STATUS_COMPLETE, STATUS_DRAFT)

REQUIRED_BEAT_FIELDS = (
    "beat_id",
    "timing",
    "meaning",
    "visual_purpose",
    "medium",
    "composition",
    "speaker_treatment",
    "assets",
    "layering_depth_opacity",
    "color_treatment",
    "motion_choreography",
    "sound_cues",
    "transitions",
    "remotion_constraints",
    "rejected_shortcuts",
    "scene_acceptance_criteria",
)

MOTION_LIFECYCLE_KEYS = ("entrance", "build", "hold", "exit")
TIMING_REQUIRED_KEYS = ("start_s", "end_s", "start_frame", "end_frame", "transcript_sync")

_FREE_TEXT_BEAT_FIELDS = (
    "meaning",
    "visual_purpose",
    "medium",
    "composition",
    "speaker_treatment",
    "layering_depth_opacity",
    "color_treatment",
    "transitions",
    "remotion_constraints",
)
_STRING_LIST_BEAT_FIELDS = ("rejected_shortcuts", "scene_acceptance_criteria")
_ASSET_PATH_KEYS = ("candidate_source", "source_path", "path", "file", "public_path")
_SOUND_PATH_KEYS = ("asset", "file", "path", "public_path", "source")

_ARABIC_RUN_RE = re.compile(
    r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]"
    r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff\s]*"
)
_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]")
_MULTIWORD_LATIN_RE = re.compile(
    r"\b[A-Za-z][A-Za-z0-9.+/_-]*(?:[ \t]+[A-Za-z0-9][A-Za-z0-9.+/_-]*)+\b"
)
_CTA_OUTRO_EN_RE = re.compile(
    r"\b(?:outro|cta|call[\s_-]?to[\s_-]?action|end[\s_-]?card|closing|sign[\s_-]?off|follow|subscribe)\b",
    re.IGNORECASE,
)
_CTA_OUTRO_AR_RE = re.compile(r"(?:ختام|نهاية|تابع|اشترك|تواصل|كول تو أكشن)")
_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_EMBEDDED_WIN_PATH_RE = re.compile(r"""(?:^|[\s"'(\[])[A-Za-z]:[\\/]""")
_EMBEDDED_UNC_PATH_RE = re.compile(r"""(?:^|[\s"'(\[])\\\\[^\s\\]+\\""")

SUGGESTED_OUTRO_TAIL_RANGE = (1.5, 2.0)


@dataclass
class ValidationIssue:
    level: str  # "error" | "warning"
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"level": self.level, "code": self.code, "message": self.message}


# --- path, time & text helpers -------------------------------------------------------------


def production_brief_md_path(creative_dir: Path) -> Path:
    return Path(creative_dir) / PRODUCTION_BRIEF_MD


def production_brief_json_path(creative_dir: Path) -> Path:
    return Path(creative_dir) / PRODUCTION_BRIEF_JSON


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_numeric(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _norm_arabic(text: str) -> str:
    nfc = unicodedata.normalize("NFC", text)
    return re.sub(r"\s+", " ", _DIACRITICS_RE.sub("", nfc)).strip()


def _looks_like_absolute_path(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return False
    if stripped.startswith(("/", "\\")):
        return True
    if stripped.lower().startswith("file://"):
        return True
    if _WIN_DRIVE_RE.match(stripped):
        return True
    if PurePosixPath(stripped).is_absolute() or PureWindowsPath(stripped).is_absolute():
        return True
    if _EMBEDDED_WIN_PATH_RE.search(stripped):
        return True
    return bool(_EMBEDDED_UNC_PATH_RE.search(stripped))


def _segment_overlaps(seg: dict[str, Any], start_s: float, end_s: float) -> bool:
    raw_s = seg.get("start")
    raw_e = seg.get("end")
    if not _is_numeric(raw_s) or not _is_numeric(raw_e):
        return False
    sf, ef = float(raw_s), float(raw_e)
    if ef <= sf:
        return start_s <= sf < end_s
    return ef > start_s and sf < end_s


def _overlapping_transcript_text(
    segments: list[dict[str, Any]],
    start_s: float,
    end_s: float,
) -> str:
    parts: list[str] = []
    for seg in segments:
        if _segment_overlaps(seg, start_s, end_s):
            text = seg.get("text")
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
    return " ".join(parts)


def find_multiword_latin_in_arabic(text: str) -> list[str]:
    """Detect multi-word Latin phrases embedded inside Arabic text (which require `white-space: nowrap`)."""
    if not isinstance(text, str) or not text.strip():
        return []
    if not _ARABIC_CHAR_RE.search(text):
        return []
    seen: set[str] = set()
    phrases: list[str] = []
    for match in _MULTIWORD_LATIN_RE.finditer(text):
        phrase = " ".join(match.group(0).split())
        if len(phrase.split()) >= 2 and phrase not in seen:
            seen.add(phrase)
            phrases.append(phrase)
    return phrases


def _beat_multiword_latin_phrases(beat: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    timing = beat.get("timing")
    if isinstance(timing, dict) and isinstance(timing.get("transcript_sync"), str):
        texts.append(timing["transcript_sync"])
    on_screen = beat.get("on_screen_text")
    if isinstance(on_screen, list):
        texts.extend(x for x in on_screen if isinstance(x, str))
    bs = beat.get("behind_subject")
    if isinstance(bs, str):
        texts.append(bs)
    elif isinstance(bs, dict):
        for k in ("text", "word", "cue", "display_text"):
            if isinstance(bs.get(k), str):
                texts.append(bs[k])
    elif isinstance(bs, list):
        for item in bs:
            if isinstance(item, str):
                texts.append(item)
            elif isinstance(item, dict):
                for k in ("text", "word", "cue", "display_text"):
                    if isinstance(item.get(k), str):
                        texts.append(item[k])
    seen: set[str] = set()
    out: list[str] = []
    for t in texts:
        for phrase in find_multiword_latin_in_arabic(t):
            if phrase not in seen:
                seen.add(phrase)
                out.append(phrase)
    return out


def _apply_nowrap_constraint_if_needed(beat: dict[str, Any]) -> None:
    phrases = _beat_multiword_latin_phrases(beat)
    if not phrases:
        return
    existing = str(beat.get("remotion_constraints") or "").strip()
    if "white-space: nowrap" in existing.lower() or "whitespace: \"nowrap\"" in existing.lower() or "whitespace: 'nowrap'" in existing.lower():
        return
    sample = ", ".join(f"'{p}'" for p in phrases[:4])
    rule = (
        f'Multi-word Latin inside Arabic ({sample}): wrap inside <span dir="ltr"> or <bdi dir="ltr"> '
        'with white-space: nowrap (style={{whiteSpace: "nowrap"}}) to prevent BiDi line-break scrambling.'
    )
    beat["remotion_constraints"] = f"{existing} {rule}".strip() if existing else rule


def _is_cta_or_outro_beat(beat: dict[str, Any]) -> bool:
    if not isinstance(beat, dict):
        return False
    if beat.get("is_cta") is True or str(beat.get("role") or "").strip().lower() in ("cta", "outro"):
        return True
    fields = [
        str(beat.get("beat_id") or ""),
        str(beat.get("meaning") or ""),
        str(beat.get("visual_purpose") or ""),
        str(beat.get("medium") or ""),
    ]
    joined = " ".join(fields)
    return bool(_CTA_OUTRO_EN_RE.search(joined) or _CTA_OUTRO_AR_RE.search(joined))


def _extract_last_word_end_s(
    transcript: dict[str, Any] | None,
    *,
    fallback_duration_s: float = 0.0,
) -> float:
    max_end: float | None = None
    if isinstance(transcript, dict) and isinstance(transcript.get("segments"), list):
        for seg in transcript["segments"]:
            if not isinstance(seg, dict):
                continue
            words = seg.get("words")
            if isinstance(words, list) and words:
                for w in words:
                    if isinstance(w, dict) and _is_numeric(w.get("end")):
                        val = float(w["end"])
                        max_end = val if max_end is None else max(max_end, val)
            if _is_numeric(seg.get("end")):
                val = float(seg["end"])
                max_end = val if max_end is None else max(max_end, val)
    if max_end is not None:
        return max(0.0, max_end)
    if isinstance(transcript, dict) and _is_numeric(transcript.get("duration")):
        return max(0.0, float(transcript["duration"]))
    return max(0.0, float(fallback_duration_s))


def extract_last_caption_end_s(
    captions: list[dict[str, Any]] | dict[str, Any] | None = None,
    *,
    transcript: dict[str, Any] | None = None,
) -> float:
    """Return the end timestamp (seconds) of the last caption line (`last_caption_end_s`)."""
    blocks: list[Any] = []
    if isinstance(captions, list):
        blocks = captions
    elif isinstance(captions, dict):
        for key in ("captions", "blocks", "items"):
            val = captions.get(key)
            if isinstance(val, list):
                blocks = val
                break
    max_end: float | None = None
    for blk in blocks:
        if not isinstance(blk, dict):
            continue
        raw_end = blk.get("end", blk.get("end_s"))
        if _is_numeric(raw_end):
            val = float(raw_end)
            max_end = val if max_end is None else max(max_end, val)
    if max_end is not None:
        return max(0.0, max_end)
    return _extract_last_word_end_s(transcript, fallback_duration_s=0.0)


def compute_recommended_duration_frames(
    meta: dict[str, Any],
    *,
    last_word_end_s: float,
    outro_tail_s: float = 0.0,
) -> int:
    """Calculate `max(meta.durationInFrames, ceil((last_word_end_s + outro_tail_s) * fps))`."""
    fps = float(meta["fps"])
    base_frames = int(meta["durationInFrames"])
    tail = max(0.0, float(outro_tail_s))
    if tail <= 0.0:
        return max(base_frames, math.ceil(float(last_word_end_s) * fps))
    return max(base_frames, math.ceil((float(last_word_end_s) + tail) * fps))


def _check_dialect_against_transcript(
    *,
    candidate: str,
    overlap_text: str,
    full_text: str,
) -> dialect_guard.GuardResult:
    if overlap_text:
        res = dialect_guard.check_no_dialect_substitution(overlap_text, candidate)
        if not res.ok:
            return res
    if full_text and full_text != overlap_text:
        res = dialect_guard.check_no_dialect_substitution(full_text, candidate)
        if not res.ok:
            return res
    return dialect_guard.GuardResult(ok=True)


# --- timing & beat template ----------------------------------------------------------------


def seconds_to_frame_bounds(
    start_s: float,
    end_s: float,
    fps: float,
    duration_in_frames: int,
) -> tuple[int, int]:
    """Convert `[start_s, end_s)` seconds to inclusive Remotion frame bounds `(start_frame, end_frame)`."""
    if (
        not _is_numeric(start_s)
        or not _is_numeric(end_s)
        or not _is_numeric(fps)
        or not _is_int(duration_in_frames)
    ):
        raise ValueError("seconds_to_frame_bounds requires finite numeric timing values")
    if float(fps) <= 0:
        raise ValueError(f"fps must be positive, got {fps}")
    if int(duration_in_frames) <= 0:
        raise ValueError(f"duration_in_frames must be positive, got {duration_in_frames}")
    if float(end_s) <= float(start_s):
        raise ValueError(f"end_s ({end_s}) must be greater than start_s ({start_s})")

    fps_f = float(fps)
    total = int(duration_in_frames)
    a = max(0, math.floor(float(start_s) * fps_f))
    b = min(total - 1, max(a, math.ceil(float(end_s) * fps_f) - 1))
    return a, b


def empty_beat_template(
    beat_id: str,
    *,
    start_s: float = 0.0,
    end_s: float = 1.0,
    fps: float = 30.0,
    duration_in_frames: int = 30,
    transcript_sync: str = "",
    meaning: str = "",
) -> dict[str, Any]:
    """Create a beat specification dict with all required fields initialized cleanly."""
    start_frame, end_frame = seconds_to_frame_bounds(start_s, end_s, fps, duration_in_frames)
    return {
        "beat_id": str(beat_id),
        "timing": {
            "start_s": round(float(start_s), 3),
            "end_s": round(float(end_s), 3),
            "start_frame": start_frame,
            "end_frame": end_frame,
            "transcript_sync": transcript_sync,
        },
        "meaning": meaning,
        "visual_purpose": "",
        "medium": "",
        "composition": "",
        "speaker_treatment": "",
        "assets": [],
        "layering_depth_opacity": "",
        "color_treatment": "",
        "motion_choreography": {
            "entrance": "",
            "build": "",
            "hold": "",
            "exit": "",
            "easing_dynamics": "",
        },
        "sound_cues": "",
        "transitions": "",
        "remotion_constraints": "",
        "rejected_shortcuts": [],
        "scene_acceptance_criteria": [],
        "on_screen_text": [],
        "reference_links": [],
    }


# --- markdown rendering & persistence ------------------------------------------------------


def _fmt_text(value: Any, *, fallback: str = "(pending)") -> str:
    if isinstance(value, str):
        text = value.strip()
        return text if text else fallback
    if value is None:
        return fallback
    return str(value)


def _format_meta_summary(meta: Any) -> str:
    if not isinstance(meta, dict) or not meta:
        return "none"
    parts: list[str] = []
    width = meta.get("width")
    height = meta.get("height")
    if width is not None and height is not None:
        parts.append(f"{width}x{height}")
    fps = meta.get("fps")
    if fps is not None:
        parts.append(f"{fps} fps")
    dur_s = meta.get("duration_s")
    if dur_s is not None:
        parts.append(f"{dur_s}s")
    dur_f = meta.get("durationInFrames")
    if dur_f is not None:
        parts.append(f"{dur_f} frames")
    return ", ".join(parts) if parts else "none"


def _md_cell(value: str, *, max_len: int = 80) -> str:
    cleaned = " ".join(value.replace("|", "\\|").split())
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned or "—"


def _ceil_frame(seconds: float, fps: float) -> int:
    return max(0, math.ceil(float(seconds) * float(fps) - 1e-6))


def _normalize_behind_subject_entries(
    raw: Any,
    *,
    frame_height: int = 1920,
    fps: float = 30.0,
) -> list[dict[str, Any]]:
    """Normalize `beat["behind_subject"]` (str, dict, or list) with Arabic kashida and forehead Y."""
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    out: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, str):
            text = item.strip()
            if not text:
                continue
            layout = behind_subject_typography_layout(text, frame_height=frame_height)
            out.append(
                {
                    "text": text,
                    "display_text": layout.text,
                    "y_ratio": layout.y_ratio,
                    "y_px": layout.y_px,
                    "y_percent": layout.y_percent,
                    "anchor": layout.anchor,
                }
            )
            continue
        if not isinstance(item, dict):
            continue
        entry = copy.deepcopy(item)
        raw_text = entry.get("text") or entry.get("word") or entry.get("cue") or ""
        text = str(raw_text).strip()
        if not text:
            continue
        head_top = entry.get("head_top_ratio")
        layout = behind_subject_typography_layout(
            text,
            frame_height=frame_height,
            head_top_ratio=float(head_top) if _is_numeric(head_top) else None,
        )
        entry["text"] = text
        if not isinstance(entry.get("display_text"), str) or not entry["display_text"].strip():
            entry["display_text"] = apply_behind_subject_kashida(text)
        if _is_numeric(entry.get("y_ratio")):
            yr = round(float(entry["y_ratio"]), 4)
            entry["y_ratio"] = yr
            entry.setdefault("y_px", round(yr * frame_height))
            entry.setdefault("y_percent", f"{round(yr * 100.0, 1)}%")
        else:
            entry["y_ratio"] = layout.y_ratio
            entry["y_px"] = layout.y_px
            entry["y_percent"] = layout.y_percent
        entry.setdefault("anchor", layout.anchor)
        if _is_numeric(entry.get("start_s")) and "start_frame" not in entry and fps > 0:
            entry["start_frame"] = _ceil_frame(float(entry["start_s"]), fps)
        if _is_numeric(entry.get("end_s")) and "end_frame" not in entry and fps > 0:
            entry["end_frame"] = _ceil_frame(float(entry["end_s"]), fps)
        out.append(entry)
    return out


def _normalize_sound_cue_entries(raw: Any, *, fps: float = 30.0) -> list[dict[str, Any]]:
    """Normalize structured `sound_cues` list entries (auto-filling frame from `time_s`)."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, str):
            text = item.strip()
            if text:
                out.append({"cue": text})
            continue
        if not isinstance(item, dict):
            continue
        entry = copy.deepcopy(item)
        raw_t = entry.get("time_s")
        if raw_t is None:
            raw_t = entry.get("at_s")
        if raw_t is None:
            raw_t = entry.get("start_s")
        if _is_numeric(raw_t):
            t_val = round(float(raw_t), 3)
            entry["time_s"] = t_val
            if "frame" not in entry and fps > 0:
                entry["frame"] = _ceil_frame(t_val, fps)
        out.append(entry)
    return out


def _format_sound_cues_inline(sound_cues: Any) -> str:
    if isinstance(sound_cues, str):
        return _fmt_text(sound_cues)
    if isinstance(sound_cues, list):
        parts: list[str] = []
        for item in sound_cues:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            elif isinstance(item, dict):
                cue_name = str(
                    item.get("cue") or item.get("asset") or item.get("file") or item.get("name") or "sfx"
                ).strip()
                raw_t = item.get("time_s", item.get("at_s", item.get("start_s")))
                t_part = f"`{float(raw_t):.2f}s`" if _is_numeric(raw_t) else ""
                f_part = f"f{item['frame']}" if _is_int(item.get("frame")) else ""
                vol = item.get("volume")
                v_part = f"vol={vol}" if _is_numeric(vol) else ""
                purpose = str(item.get("purpose") or item.get("notes") or "").strip()
                meta_bits = [b for b in (t_part, f_part, v_part) if b]
                prefix = f"{' '.join(meta_bits)} " if meta_bits else ""
                suffix = f" ({purpose})" if purpose else ""
                parts.append(f"{prefix}{cue_name}{suffix}".strip())
        return "; ".join(parts) if parts else "(pending)"
    return _fmt_text(sound_cues)


def render_production_brief_markdown(doc: dict[str, Any]) -> str:
    """Render a production brief document into human-readable Markdown with Scenes Table,
    Behind-Subject Kashida cues, and Sound Cues timeline."""
    title = doc.get("title")
    title_str = title.strip() if isinstance(title, str) and title.strip() else ""
    heading = f"# Production Brief — {title_str}" if title_str else "# Production Brief"

    src_refs = doc.get("source_reference_ids")
    if isinstance(src_refs, list) and src_refs:
        refs_summary = ", ".join(f"`{r}`" for r in src_refs if str(r).strip()) or "none"
    else:
        refs_summary = "none"

    brief_sha = doc.get("brief_sha256")
    brief_sha_str = f"`{brief_sha}`" if isinstance(brief_sha, str) and brief_sha.strip() else "none"

    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    canvas_height = int(meta["height"]) if _is_int(meta.get("height")) and int(meta["height"]) > 0 else 1920
    meta_fps = float(meta["fps"]) if _is_numeric(meta.get("fps")) and float(meta["fps"]) > 0 else 30.0

    outro_tail_s = float(doc.get("outro_tail_s") or 0.0) if _is_numeric(doc.get("outro_tail_s")) else 0.0
    rec_frames = doc.get("recommended_duration_frames")
    cta_safe_start_s = doc.get("cta_safe_start_s")

    lines: list[str] = [
        heading,
        "",
        f"- **Schema Version**: {doc.get('version', SCHEMA_VERSION)}",
        f"- **Status**: `{doc.get('status', '')}`",
        f"- **Created At**: {doc.get('created_at', '')}",
        f"- **Brief SHA-256**: {brief_sha_str}",
        f"- **Source Reference IDs**: {refs_summary}",
        f"- **Meta**: {_format_meta_summary(doc.get('meta'))}",
        f"- **Outro Tail**: `{outro_tail_s:.2f}s`"
        + (f" (recommended frames: `{rec_frames}`)" if _is_int(rec_frames) else ""),
    ]
    if _is_numeric(cta_safe_start_s):
        lines.append(f"- **CTA Safe Start**: `{float(cta_safe_start_s):.3f}s` (after last caption line)")
    lines += [
        "",
        "## Creative Direction Summary",
        "",
        _fmt_text(doc.get("creative_direction_summary")),
        "",
    ]

    beats = doc.get("beats")
    if not isinstance(beats, list) or not beats:
        lines += ["## Beats", "", "No beats defined.", ""]
        return "\n".join(lines)

    # Summary Scenes Table
    lines += [
        "## Scenes Table",
        "",
        "| Beat | Time (s) | Frames | Medium | Behind-Subject (Kashida / Y) | Sound Cues |",
        "|---|---|---|---|---|---|",
    ]
    behind_subject_rows: list[str] = []
    sound_timeline_rows: list[str] = []

    for idx, beat in enumerate(beats, start=1):
        if not isinstance(beat, dict):
            continue
        bid = _fmt_text(beat.get("beat_id"), fallback=f"beat-{idx:02d}")
        timing = beat.get("timing") if isinstance(beat.get("timing"), dict) else {}
        start_s = timing.get("start_s", "?")
        end_s = timing.get("end_s", "?")
        start_f = timing.get("start_frame", "?")
        end_f = timing.get("end_frame", "?")

        bs_entries = _normalize_behind_subject_entries(
            beat.get("behind_subject"), frame_height=canvas_height, fps=meta_fps
        )
        if bs_entries:
            bs_cell = "; ".join(
                f"`{e['display_text']}` (y={e['y_percent']})" for e in bs_entries
            )
            for e in bs_entries:
                t_win = (
                    f"`{e['start_s']}s–{e['end_s']}s`"
                    if _is_numeric(e.get("start_s")) and _is_numeric(e.get("end_s"))
                    else f"`{start_s}s–{end_s}s`"
                )
                matte_str = f"`{e['matte']}`" if isinstance(e.get("matte"), str) and e["matte"].strip() else "—"
                behind_subject_rows.append(
                    f"| `{bid}` | {t_win} | {_md_cell(e['text'])} | `{e['display_text']}` | "
                    f"`{e['y_percent']}` (`{e['y_px']}px`) | {matte_str} |"
                )
        else:
            bs_cell = "—"

        sc_raw = beat.get("sound_cues")
        sc_inline = _format_sound_cues_inline(sc_raw)
        if isinstance(sc_raw, list) and sc_raw:
            for item in _normalize_sound_cue_entries(sc_raw, fps=meta_fps):
                cue_name = str(
                    item.get("cue") or item.get("asset") or item.get("file") or item.get("name") or "sfx"
                ).strip()
                t_str = f"`{item['time_s']}s`" if _is_numeric(item.get("time_s")) else f"`{start_s}s–{end_s}s`"
                f_str = f"`{item['frame']}`" if _is_int(item.get("frame")) else f"`{start_f}`"
                vol_str = f"`{item['volume']}`" if _is_numeric(item.get("volume")) else "—"
                notes = _md_cell(str(item.get("purpose") or item.get("notes") or ""))
                sound_timeline_rows.append(
                    f"| `{bid}` | {t_str} | {f_str} | `{cue_name}` | {vol_str} | {notes} |"
                )
        elif isinstance(sc_raw, str) and sc_raw.strip():
            sound_timeline_rows.append(
                f"| `{bid}` | `{start_s}s–{end_s}s` | `{start_f}–{end_f}` | {_md_cell(sc_raw, max_len=100)} | — | — |"
            )

        lines.append(
            f"| `{bid}` | `{start_s}s–{end_s}s` | `{start_f}–{end_f}` | "
            f"{_md_cell(_fmt_text(beat.get('medium')))} | {_md_cell(bs_cell)} | {_md_cell(sc_inline)} |"
        )

    lines.append("")
    if behind_subject_rows:
        lines += [
            "## Behind-Subject Cues (Kashida & Y Placement)",
            "",
            "| Beat | Window | Original Arabic | Kashida Display | Forehead Y | Matte |",
            "|---|---|---|---|---|---|",
            *behind_subject_rows,
            "",
        ]

    if sound_timeline_rows:
        lines += [
            "## Sound Cues Timeline",
            "",
            "| Beat | Time (s) | Frame | Cue / Description | Volume | Notes |",
            "|---|---|---|---|---|---|",
            *sound_timeline_rows,
            "",
        ]

    lines.append(f"## Beats ({len(beats)})")
    for idx, beat in enumerate(beats, start=1):
        if not isinstance(beat, dict):
            continue
        bid = _fmt_text(beat.get("beat_id"), fallback=f"beat-{idx:02d}")
        timing = beat.get("timing") if isinstance(beat.get("timing"), dict) else {}
        start_s = timing.get("start_s", "?")
        end_s = timing.get("end_s", "?")
        start_f = timing.get("start_frame", "?")
        end_f = timing.get("end_frame", "?")
        transcript_sync = timing.get("transcript_sync")

        lines += [
            "",
            f"### {bid} (`{start_s}s`–`{end_s}s` | frames `{start_f}`–`{end_f}`)",
            "",
            "1. **Timing & Transcript Sync**:",
            f"   - **Time Range**: `{start_s}s` – `{end_s}s` (frames `{start_f}` – `{end_f}`)",
            f"   - **Transcript Sync**: {_fmt_text(transcript_sync, fallback='(none)')}",
            "2. **Meaning & Visual Purpose**:",
            f"   - **Meaning**: {_fmt_text(beat.get('meaning'))}",
            f"   - **Visual Purpose**: {_fmt_text(beat.get('visual_purpose'))}",
            f"3. **Medium**: {_fmt_text(beat.get('medium'))}",
            f"4. **Composition**: {_fmt_text(beat.get('composition'))}",
            f"5. **Speaker Treatment**: {_fmt_text(beat.get('speaker_treatment'))}",
        ]

        assets = beat.get("assets")
        if isinstance(assets, list) and assets:
            lines.append("6. **Assets**:")
            for asset in assets:
                if isinstance(asset, dict):
                    aname = _fmt_text(asset.get("name"), fallback="unnamed")
                    req_label = "required" if asset.get("required") is True else "optional"
                    usage = _fmt_text(asset.get("usage"), fallback="(unspecified)")
                    cand = _fmt_text(asset.get("candidate_source"), fallback="(unspecified)")
                    lines.append(
                        f"   - `{aname}` ({req_label}) — usage: {usage}; candidate source: `{cand}`"
                    )
                else:
                    lines.append(f"   - {asset}")
        else:
            lines.append("6. **Assets**: (none)")

        lines += [
            f"7. **Layering, Depth & Opacity**: {_fmt_text(beat.get('layering_depth_opacity'))}",
            f"8. **Color Treatment**: {_fmt_text(beat.get('color_treatment'))}",
        ]

        mc = beat.get("motion_choreography")
        mc_dict = mc if isinstance(mc, dict) else {}
        lines += [
            "9. **Motion Choreography**:",
            f"   - **Entrance**: {_fmt_text(mc_dict.get('entrance'))}",
            f"   - **Build**: {_fmt_text(mc_dict.get('build'))}",
            f"   - **Hold**: {_fmt_text(mc_dict.get('hold'))}",
            f"   - **Exit**: {_fmt_text(mc_dict.get('exit'))}",
            f"   - **Easing & Dynamics**: {_fmt_text(mc_dict.get('easing_dynamics'), fallback='(not specified)')}",
            f"10. **Sound Cues**: {_format_sound_cues_inline(beat.get('sound_cues'))}",
            f"11. **Transitions**: {_fmt_text(beat.get('transitions'))}",
            f"12. **Remotion Constraints**: {_fmt_text(beat.get('remotion_constraints'))}",
        ]

        rejected = beat.get("rejected_shortcuts")
        if isinstance(rejected, list) and any(isinstance(x, str) and x.strip() for x in rejected):
            lines.append("13. **Rejected Shortcuts**:")
            for item in rejected:
                if isinstance(item, str) and item.strip():
                    lines.append(f"    - {item.strip()}")
        else:
            lines.append("13. **Rejected Shortcuts**: (pending)")

        criteria = beat.get("scene_acceptance_criteria")
        if isinstance(criteria, list) and any(isinstance(x, str) and x.strip() for x in criteria):
            lines.append("14. **Scene Acceptance Criteria**:")
            for item in criteria:
                if isinstance(item, str) and item.strip():
                    lines.append(f"    - {item.strip()}")
        else:
            lines.append("14. **Scene Acceptance Criteria**: (pending)")

        bs_entries = _normalize_behind_subject_entries(
            beat.get("behind_subject"), frame_height=canvas_height, fps=meta_fps
        )
        if bs_entries:
            lines.append("- **Behind-Subject (Kashida & Forehead Y)**:")
            for e in bs_entries:
                lines.append(
                    f"  - `{e['display_text']}` (verbatim: `{e['text']}`, y=`{e['y_percent']}` / `{e['y_px']}px`)"
                )

        on_screen = beat.get("on_screen_text")
        if isinstance(on_screen, list) and any(isinstance(x, str) and x.strip() for x in on_screen):
            lines.append("- **On-Screen Text**:")
            for item in on_screen:
                if isinstance(item, str) and item.strip():
                    lines.append(f"  - {item.strip()}")

        ref_links = beat.get("reference_links")
        if isinstance(ref_links, list) and any(isinstance(x, str) and x.strip() for x in ref_links):
            linked = ", ".join(
                f"`{item.strip()}`" for item in ref_links if isinstance(item, str) and item.strip()
            )
            lines.append(f"- **Reference Links**: {linked}")

    lines.append("")
    return "\n".join(lines)


def load_production_brief(creative_dir: Path) -> dict[str, Any] | None:
    p = production_brief_json_path(creative_dir)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_production_brief(
    creative_dir: Path,
    doc: dict[str, Any],
    *,
    write_json: bool = True,
) -> tuple[Path, Path | None]:
    cdir = Path(creative_dir)
    cdir.mkdir(parents=True, exist_ok=True)
    md_path = production_brief_md_path(cdir)
    md_path.write_text(render_production_brief_markdown(doc), encoding="utf-8")
    json_path: Path | None = None
    if write_json:
        json_path = production_brief_json_path(cdir)
        json_path.write_text(
            json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return md_path, json_path


# --- structural, timing, reference & dialect validator -------------------------------------


def validate_production_brief(
    doc: dict[str, Any] | None,
    *,
    meta: dict[str, Any] | None = None,
    transcript: dict[str, Any] | None = None,
    reference_analysis: dict[str, Any] | None = None,
    captions: list[dict[str, Any]] | dict[str, Any] | None = None,
    allowed_extra_text: str = "",
    outro_tail_s: float | None = None,
    require_complete: bool = True,
) -> list[ValidationIssue]:
    """Validate structural completeness, timing bounds, reference linkage, path safety,
    and Arabic dialect preservation. Performs zero aesthetic/taste scoring."""
    issues: list[ValidationIssue] = []
    if not isinstance(doc, dict):
        issues.append(
            ValidationIssue(
                "error",
                "invalid-document",
                "production_brief.json is missing or not a JSON object",
            )
        )
        return issues

    version = doc.get("version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        issues.append(
            ValidationIssue(
                "error",
                "invalid-version",
                f"expected schema version {SCHEMA_VERSION}, got {version!r}",
            )
        )

    created_at = doc.get("created_at")
    if not isinstance(created_at, str) or not created_at.strip():
        issues.append(
            ValidationIssue(
                "error",
                "invalid-created-at",
                "top-level 'created_at' must be a non-empty string",
            )
        )

    status = doc.get("status")
    if status not in VALID_STATUSES:
        issues.append(
            ValidationIssue(
                "error",
                "invalid-status",
                f"'status' must be one of {VALID_STATUSES}, got {status!r}",
            )
        )

    # Top-level path safety check
    for key, val in doc.items():
        if key == "beats":
            continue
        if (
            isinstance(key, str)
            and (key == "path" or key.endswith(("_path", "_dir")))
            and isinstance(val, str)
            and _looks_like_absolute_path(val)
        ):
            issues.append(
                ValidationIssue(
                    "error",
                    "absolute-path",
                    f"top-level field '{key}' must not persist an absolute path: '{val}'",
                )
            )

    if status == STATUS_DRAFT and require_complete:
        issues.append(
            ValidationIssue(
                "error",
                "incomplete-brief",
                f"production brief status is '{STATUS_DRAFT}' and must be completed before execution",
            )
        )

    beats = doc.get("beats")
    if not isinstance(beats, list) or len(beats) == 0:
        issues.append(
            ValidationIssue(
                "error",
                "invalid-beats",
                "'beats' must be a non-empty list",
            )
        )
        return issues

    # Reference IDs lookup when reference_analysis is provided
    known_ref_ids: set[str] | None = None
    if isinstance(reference_analysis, dict) and isinstance(reference_analysis.get("references"), list):
        known_ref_ids = {
            r["ref_id"].strip()
            for r in reference_analysis["references"]
            if isinstance(r, dict) and isinstance(r.get("ref_id"), str) and r["ref_id"].strip()
        }

    # Transcript preparation when provided
    has_transcript = isinstance(transcript, dict) and isinstance(transcript.get("segments"), list)
    transcript_segments: list[dict[str, Any]] = []
    full_transcript_text = ""
    if has_transcript:
        transcript_segments = [s for s in transcript["segments"] if isinstance(s, dict)]
        full_transcript_text = " ".join(
            s["text"].strip()
            for s in transcript_segments
            if isinstance(s.get("text"), str) and s["text"].strip()
        )
    allowed_arabic_corpus = _norm_arabic(f"{full_transcript_text} {allowed_extra_text}")

    # Meta parameters when provided
    meta_fps: float | None = None
    meta_duration_s: float | None = None
    meta_duration_frames: int | None = None
    if isinstance(meta, dict):
        if _is_numeric(meta.get("fps")) and float(meta["fps"]) > 0:
            meta_fps = float(meta["fps"])
        if _is_numeric(meta.get("duration_s")):
            meta_duration_s = float(meta["duration_s"])
        if _is_int(meta.get("durationInFrames")) and int(meta["durationInFrames"]) > 0:
            meta_duration_frames = int(meta["durationInFrames"])

    # Resolve optional outro_tail_s tolerance (default 0.0 for backwards compatibility)
    eff_outro_tail_s = 0.0
    if outro_tail_s is not None:
        if not _is_numeric(outro_tail_s) or float(outro_tail_s) < 0:
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-outro-tail",
                    f"outro_tail_s must be a non-negative number, got {outro_tail_s!r}",
                )
            )
        else:
            eff_outro_tail_s = float(outro_tail_s)
    elif "outro_tail_s" in doc and doc.get("outro_tail_s") is not None:
        raw_tail = doc.get("outro_tail_s")
        if not _is_numeric(raw_tail) or float(raw_tail) < 0:
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-outro-tail",
                    f"top-level 'outro_tail_s' must be a non-negative number, got {raw_tail!r}",
                )
            )
        else:
            eff_outro_tail_s = float(raw_tail)

    effective_duration_s: float | None = (
        meta_duration_s + eff_outro_tail_s if meta_duration_s is not None else None
    )
    effective_duration_frames: int | None = meta_duration_frames
    if meta_duration_frames is not None and eff_outro_tail_s > 0.0 and meta_fps is not None:
        last_word_end = _extract_last_word_end_s(
            transcript,
            fallback_duration_s=meta_duration_s or 0.0,
        )
        rec_from_words = compute_recommended_duration_frames(
            {"fps": meta_fps, "durationInFrames": meta_duration_frames},
            last_word_end_s=last_word_end,
            outro_tail_s=eff_outro_tail_s,
        )
        max_with_meta_tail = (
            math.ceil((meta_duration_s + eff_outro_tail_s) * meta_fps)
            if meta_duration_s is not None
            else meta_duration_frames + math.ceil(eff_outro_tail_s * meta_fps)
        )
        effective_duration_frames = max(meta_duration_frames, rec_from_words, max_with_meta_tail)

    last_caption_end_s = extract_last_caption_end_s(captions, transcript=transcript)
    if last_caption_end_s <= 0.0 and _is_numeric(doc.get("cta_safe_start_s")):
        last_caption_end_s = max(0.0, float(doc["cta_safe_start_s"]))

    complete_check = require_complete or status == STATUS_COMPLETE
    seen_beat_ids: set[str] = set()

    for idx, beat in enumerate(beats):
        if not isinstance(beat, dict):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-beat-entry",
                    f"beats[{idx}] must be an object",
                )
            )
            continue

        # Identify beat and check duplicates
        bid = f"beats[{idx}]"
        if "beat_id" in beat:
            raw_id = beat.get("beat_id")
            if isinstance(raw_id, str) and raw_id.strip():
                bid = raw_id.strip()
                if bid in seen_beat_ids:
                    issues.append(
                        ValidationIssue(
                            "error",
                            "duplicate-beat-id",
                            f"duplicate beat_id '{bid}'",
                        )
                    )
                seen_beat_ids.add(bid)
            elif isinstance(raw_id, str):
                issues.append(
                    ValidationIssue(
                        "error",
                        "empty-beat-field",
                        f"{bid}: 'beat_id' must be a non-empty string",
                    )
                )
            else:
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-beat-field",
                        f"{bid}: 'beat_id' must be a string",
                    )
                )

        # Required beat keys
        for field_name in REQUIRED_BEAT_FIELDS:
            if field_name not in beat:
                issues.append(
                    ValidationIssue(
                        "error",
                        "missing-beat-field",
                        f"{bid}: missing required field '{field_name}'",
                    )
                )

        # Timing validation
        beat_start_s: float | None = None
        beat_end_s: float | None = None
        transcript_sync_val: str | None = None
        overlap_text = ""

        if "timing" in beat:
            timing = beat.get("timing")
            if not isinstance(timing, dict):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-timing",
                        f"{bid}: 'timing' must be an object",
                    )
                )
            else:
                for tkey in TIMING_REQUIRED_KEYS:
                    if tkey not in timing:
                        issues.append(
                            ValidationIssue(
                                "error",
                                "invalid-timing",
                                f"{bid}: timing is missing required key '{tkey}'",
                            )
                        )

                raw_start_s = timing.get("start_s")
                raw_end_s = timing.get("end_s")
                seconds_valid = False
                if _is_numeric(raw_start_s) and _is_numeric(raw_end_s):
                    sf, ef = float(raw_start_s), float(raw_end_s)
                    if 0 <= sf < ef:
                        seconds_valid = True
                        beat_start_s, beat_end_s = sf, ef
                    else:
                        issues.append(
                            ValidationIssue(
                                "error",
                                "invalid-timing",
                                f"{bid}: timing seconds must satisfy 0 <= start_s < end_s, got {sf}..{ef}",
                            )
                        )
                elif "start_s" in timing and "end_s" in timing:
                    issues.append(
                        ValidationIssue(
                            "error",
                            "invalid-timing",
                            f"{bid}: timing 'start_s' and 'end_s' must be finite numbers",
                        )
                    )

                raw_start_f = timing.get("start_frame")
                raw_end_f = timing.get("end_frame")
                frames_valid = False
                start_f_val = 0
                end_f_val = 0
                if _is_int(raw_start_f) and _is_int(raw_end_f):
                    start_f_val, end_f_val = int(raw_start_f), int(raw_end_f)
                    if 0 <= start_f_val <= end_f_val:
                        frames_valid = True
                    else:
                        issues.append(
                            ValidationIssue(
                                "error",
                                "invalid-timing",
                                f"{bid}: timing frames must satisfy 0 <= start_frame <= end_frame, "
                                f"got {start_f_val}..{end_f_val}",
                            )
                        )
                elif "start_frame" in timing and "end_frame" in timing:
                    issues.append(
                        ValidationIssue(
                            "error",
                            "invalid-timing",
                            f"{bid}: timing 'start_frame' and 'end_frame' must be integers",
                        )
                    )

                if has_transcript and seconds_valid and beat_start_s is not None and beat_end_s is not None:
                    overlap_text = _overlapping_transcript_text(
                        transcript_segments, beat_start_s, beat_end_s
                    )

                if "transcript_sync" in timing:
                    raw_sync = timing.get("transcript_sync")
                    if not isinstance(raw_sync, str):
                        issues.append(
                            ValidationIssue(
                                "error",
                                "invalid-timing",
                                f"{bid}: timing 'transcript_sync' must be a string",
                            )
                        )
                    else:
                        transcript_sync_val = raw_sync
                        if complete_check and overlap_text and not raw_sync.strip():
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "empty-beat-field",
                                    f"{bid}: 'timing.transcript_sync' cannot be empty when spoken "
                                    "transcript overlaps this beat",
                                )
                            )

                # Bounds & frame-sync checks against meta.json (+ optional outro_tail_s)
                if (
                    seconds_valid
                    and beat_start_s is not None
                    and beat_end_s is not None
                    and effective_duration_s is not None
                    and beat_end_s > effective_duration_s + 0.05
                ):
                    tail_note = f" + outro_tail_s ({eff_outro_tail_s}s)" if eff_outro_tail_s > 0 else ""
                    issues.append(
                        ValidationIssue(
                            "error",
                            "beat-timing-out-of-bounds",
                            f"{bid}: end_s ({beat_end_s}s) exceeds clean video duration "
                            f"({meta_duration_s}s{tail_note})",
                        )
                    )
                if (
                    frames_valid
                    and effective_duration_frames is not None
                    and end_f_val >= effective_duration_frames
                ):
                    issues.append(
                        ValidationIssue(
                            "error",
                            "beat-frame-out-of-bounds",
                            f"{bid}: end_frame ({end_f_val}) must be < durationInFrames "
                            f"({effective_duration_frames})",
                        )
                    )
                if (
                    seconds_valid
                    and frames_valid
                    and beat_start_s is not None
                    and beat_end_s is not None
                    and meta_fps is not None
                    and effective_duration_frames is not None
                ):
                    exp_a, exp_b = seconds_to_frame_bounds(
                        beat_start_s, beat_end_s, meta_fps, effective_duration_frames
                    )
                    if abs(start_f_val - exp_a) > 1 or abs(end_f_val - exp_b) > 1:
                        issues.append(
                            ValidationIssue(
                                "error",
                                "beat-frame-mismatch",
                                f"{bid}: frames {start_f_val}..{end_f_val} do not match expected "
                                f"{exp_a}..{exp_b} for {beat_start_s}s..{beat_end_s}s at {meta_fps} fps",
                            )
                        )

                # CTA / outro caption overlap check against cta_safe_start_s (last_caption_end_s)
                if (
                    seconds_valid
                    and beat_start_s is not None
                    and last_caption_end_s > 0.0
                    and _is_cta_or_outro_beat(beat)
                    and beat_start_s < last_caption_end_s - 0.05
                ):
                    issues.append(
                        ValidationIssue(
                            "warning",
                            "cta-caption-overlap",
                            f"{bid}: CTA/outro beat starts at {beat_start_s:.2f}s before last caption "
                            f"ends ({last_caption_end_s:.2f}s); delay CTA until cta_safe_start_s "
                            f"({last_caption_end_s:.2f}s) or keep CTA clear of the bottom caption zone",
                        )
                    )

        # Free-text string fields (never constrained by any style vocabulary)
        for field_name in _FREE_TEXT_BEAT_FIELDS:
            if field_name not in beat:
                continue
            val = beat[field_name]
            if not isinstance(val, str):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-beat-field",
                        f"{bid}: '{field_name}' must be a string",
                    )
                )
            elif complete_check and not val.strip():
                issues.append(
                    ValidationIssue(
                        "error",
                        "empty-beat-field",
                        f"{bid}: '{field_name}' cannot be empty",
                    )
                )

        # Sound cues: free-text string OR structured list of timed SFX cues
        if "sound_cues" in beat:
            sc_val = beat["sound_cues"]
            if isinstance(sc_val, str):
                if complete_check and not sc_val.strip():
                    issues.append(
                        ValidationIssue(
                            "error",
                            "empty-beat-field",
                            f"{bid}: 'sound_cues' cannot be empty",
                        )
                    )
            elif isinstance(sc_val, list):
                if complete_check and not sc_val:
                    issues.append(
                        ValidationIssue(
                            "error",
                            "empty-beat-field",
                            f"{bid}: 'sound_cues' cannot be empty",
                        )
                    )
                for sc_idx, sc_item in enumerate(sc_val):
                    if isinstance(sc_item, str):
                        continue
                    if not isinstance(sc_item, dict):
                        issues.append(
                            ValidationIssue(
                                "error",
                                "invalid-beat-field",
                                f"{bid}: sound_cues[{sc_idx}] must be a string or object",
                            )
                        )
                        continue
                    raw_t = sc_item.get("time_s", sc_item.get("at_s", sc_item.get("start_s")))
                    if raw_t is not None:
                        if not _is_numeric(raw_t) or float(raw_t) < 0:
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "invalid-sound-cue-timing",
                                    f"{bid}: sound_cues[{sc_idx}] has invalid negative or non-numeric time_s",
                                )
                            )
                        elif effective_duration_s is not None and float(raw_t) > effective_duration_s + 0.05:
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "sound-cue-out-of-bounds",
                                    f"{bid}: sound_cues[{sc_idx}] time_s ({raw_t}s) exceeds clean video duration ({effective_duration_s}s)",
                                )
                            )
                    for skey in _SOUND_PATH_KEYS:
                        sval = sc_item.get(skey)
                        if isinstance(sval, str) and _looks_like_absolute_path(sval):
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "absolute-path",
                                    f"{bid}: sound_cues[{sc_idx}].{skey} must not contain an absolute path",
                                )
                            )
            else:
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-beat-field",
                        f"{bid}: 'sound_cues' must be a string or list of timed cues",
                    )
                )

        # Optional behind_subject cues (kashida + forehead Y placement)
        if "behind_subject" in beat and beat["behind_subject"] is not None:
            bs_raw = beat["behind_subject"]
            if not isinstance(bs_raw, (str, dict, list)):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-behind-subject",
                        f"{bid}: 'behind_subject' must be a string, object, or list",
                    )
                )
            else:
                bs_items = bs_raw if isinstance(bs_raw, list) else [bs_raw]
                for bs_idx, bs_item in enumerate(bs_items):
                    if isinstance(bs_item, dict):
                        for pkey in ("matte", "path", "file"):
                            pval = bs_item.get(pkey)
                            if isinstance(pval, str) and _looks_like_absolute_path(pval):
                                issues.append(
                                    ValidationIssue(
                                        "error",
                                        "absolute-path",
                                        f"{bid}: behind_subject[{bs_idx}].{pkey} must not contain an absolute path",
                                    )
                                )
                        bs_text = bs_item.get("text") or bs_item.get("word") or bs_item.get("cue")
                    elif isinstance(bs_item, str):
                        bs_text = bs_item
                    else:
                        issues.append(
                            ValidationIssue(
                                "error",
                                "invalid-behind-subject",
                                f"{bid}: behind_subject[{bs_idx}] must be a string or object",
                            )
                        )
                        continue
                    if isinstance(bs_text, str) and bs_text.strip() and has_transcript and (overlap_text or full_transcript_text):
                        res = _check_dialect_against_transcript(
                            candidate=bs_text,
                            overlap_text=overlap_text,
                            full_text=full_transcript_text,
                        )
                        if not res.ok:
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "dialect-substitution",
                                    f"{bid}: behind_subject failed dialect guard — {res.reason}",
                                )
                            )

        # Motion choreography lifecycle
        if "motion_choreography" in beat:
            mc = beat["motion_choreography"]
            if not isinstance(mc, dict):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-motion-choreography",
                        f"{bid}: 'motion_choreography' must be an object",
                    )
                )
            else:
                for phase in MOTION_LIFECYCLE_KEYS:
                    if phase not in mc:
                        issues.append(
                            ValidationIssue(
                                "error",
                                "missing-motion-phase",
                                f"{bid}: motion_choreography is missing phase '{phase}'",
                            )
                        )
                    else:
                        pval = mc[phase]
                        if not isinstance(pval, str):
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "invalid-motion-phase",
                                    f"{bid}: motion_choreography.{phase} must be a string",
                                )
                            )
                        elif complete_check and not pval.strip():
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "empty-motion-phase",
                                    f"{bid}: motion_choreography.{phase} cannot be empty",
                                )
                            )
                if (
                    "easing_dynamics" in mc
                    and mc["easing_dynamics"] is not None
                    and not isinstance(mc["easing_dynamics"], str)
                ):
                    issues.append(
                        ValidationIssue(
                            "error",
                            "invalid-motion-phase",
                            f"{bid}: motion_choreography.easing_dynamics must be a string",
                        )
                    )

        # Assets validation & path safety
        if "assets" in beat:
            assets = beat["assets"]
            if not isinstance(assets, list):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-assets",
                        f"{bid}: 'assets' must be a list",
                    )
                )
            else:
                for aidx, asset in enumerate(assets):
                    if not isinstance(asset, dict):
                        issues.append(
                            ValidationIssue(
                                "error",
                                "invalid-asset-entry",
                                f"{bid}: assets[{aidx}] must be an object",
                            )
                        )
                        continue
                    aname = asset.get("name")
                    req = asset.get("required")
                    usage = asset.get("usage")
                    cand = asset.get("candidate_source")
                    if (
                        not isinstance(aname, str)
                        or not aname.strip()
                        or not isinstance(req, bool)
                        or not isinstance(usage, str)
                        or not usage.strip()
                        or not isinstance(cand, str)
                        or not cand.strip()
                    ):
                        issues.append(
                            ValidationIssue(
                                "error",
                                "invalid-asset-entry",
                                f"{bid}: assets[{aidx}] requires non-empty str 'name', bool "
                                "'required', non-empty str 'usage', and non-empty str 'candidate_source'",
                            )
                        )
                    for pkey in _ASSET_PATH_KEYS:
                        pval = asset.get(pkey)
                        if isinstance(pval, str) and _looks_like_absolute_path(pval):
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "absolute-path",
                                    f"{bid}: assets[{aidx}].{pkey} must not contain an absolute path: '{pval}'",
                                )
                            )

        # String-list fields: rejected_shortcuts & scene_acceptance_criteria
        for field_name in _STRING_LIST_BEAT_FIELDS:
            if field_name not in beat:
                continue
            items = beat[field_name]
            if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-beat-field",
                        f"{bid}: '{field_name}' must be a list of strings",
                    )
                )
            elif complete_check and not any(x.strip() for x in items):
                issues.append(
                    ValidationIssue(
                        "error",
                        "empty-beat-field",
                        f"{bid}: '{field_name}' must contain at least one non-empty item",
                    )
                )

        # Reference linkage check
        if "reference_links" in beat and beat["reference_links"] is not None:
            ref_links = beat["reference_links"]
            if not isinstance(ref_links, list) or not all(isinstance(x, str) for x in ref_links):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-reference-links",
                        f"{bid}: 'reference_links' must be a list of strings",
                    )
                )
            elif known_ref_ids is not None:
                for raw_ref in ref_links:
                    rid = raw_ref.strip()
                    if rid and rid not in known_ref_ids:
                        issues.append(
                            ValidationIssue(
                                "error",
                                "unknown-reference-id",
                                f"{bid}: reference_links cites unknown reference id '{rid}'",
                            )
                        )

        # On-screen text type check
        on_screen_items: list[str] = []
        if "on_screen_text" in beat and beat["on_screen_text"] is not None:
            ost = beat["on_screen_text"]
            if not isinstance(ost, list) or not all(isinstance(x, str) for x in ost):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-on-screen-text",
                        f"{bid}: 'on_screen_text' must be a list of strings",
                    )
                )
            else:
                on_screen_items = ost

        # Dialect preservation guard (NON-NEGOTIABLE)
        if has_transcript and (overlap_text or full_transcript_text):
            if transcript_sync_val and transcript_sync_val.strip():
                res = _check_dialect_against_transcript(
                    candidate=transcript_sync_val,
                    overlap_text=overlap_text,
                    full_text=full_transcript_text,
                )
                if not res.ok:
                    issues.append(
                        ValidationIssue(
                            "error",
                            "dialect-substitution",
                            f"{bid}: timing.transcript_sync failed dialect guard — {res.reason}",
                        )
                    )

            for item in on_screen_items:
                if not item.strip():
                    continue
                res = _check_dialect_against_transcript(
                    candidate=item,
                    overlap_text=overlap_text,
                    full_text=full_transcript_text,
                )
                if not res.ok:
                    issues.append(
                        ValidationIssue(
                            "error",
                            "dialect-substitution",
                            f"{bid}: on_screen_text failed dialect guard — {res.reason}",
                        )
                    )
                for match in _ARABIC_RUN_RE.finditer(item):
                    run_norm = _norm_arabic(match.group(0))
                    if len(run_norm) >= 2 and run_norm not in allowed_arabic_corpus:
                        issues.append(
                            ValidationIssue(
                                "warning",
                                "arabic-text-not-from-speech",
                                f"{bid}: on_screen_text Arabic '{run_norm}' is not in the spoken "
                                "transcript or allowed text; confirm with the user and never rewrite dialect",
                            )
                        )

    return issues


# --- compiler ------------------------------------------------------------------------------


def _load_json_dict(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _extract_brief_header(brief_text: str) -> tuple[str, str]:
    extracted_title = ""
    para_lines: list[str] = []
    collecting = False

    for raw_line in brief_text.splitlines():
        stripped = raw_line.strip()
        if not extracted_title and stripped.startswith("# "):
            extracted_title = stripped[2:].strip()
            continue
        if not stripped:
            if collecting:
                break
            continue
        if stripped.startswith("#"):
            if collecting:
                break
            continue
        collecting = True
        para_lines.append(stripped)
        if sum(len(x) for x in para_lines) >= 320:
            break

    summary = " ".join(para_lines).strip()
    if len(summary) > 400:
        summary = summary[:397].rstrip() + "..."
    return extracted_title, summary


def _normalize_supplied_beats(
    beats: list[dict[str, Any]],
    *,
    fps: float,
    duration_in_frames: int,
    frame_height: int = 1920,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for raw_beat in beats:
        beat = copy.deepcopy(raw_beat)
        if isinstance(beat, dict) and isinstance(beat.get("timing"), dict):
            timing = beat["timing"]
            missing_start_f = "start_frame" not in timing or timing.get("start_frame") is None
            missing_end_f = "end_frame" not in timing or timing.get("end_frame") is None
            if missing_start_f or missing_end_f:
                raw_s = timing.get("start_s")
                raw_e = timing.get("end_s")
                if (
                    _is_numeric(raw_s)
                    and _is_numeric(raw_e)
                    and float(raw_e) > float(raw_s)
                    and fps > 0
                    and duration_in_frames > 0
                ):
                    exp_a, exp_b = seconds_to_frame_bounds(
                        float(raw_s), float(raw_e), fps, duration_in_frames
                    )
                    if missing_start_f:
                        timing["start_frame"] = exp_a
                    if missing_end_f:
                        timing["end_frame"] = exp_b
        if isinstance(beat, dict):
            if "behind_subject" in beat and beat["behind_subject"] is not None:
                beat["behind_subject"] = _normalize_behind_subject_entries(
                    beat["behind_subject"], frame_height=frame_height, fps=fps
                )
            if isinstance(beat.get("sound_cues"), list):
                beat["sound_cues"] = _normalize_sound_cue_entries(beat["sound_cues"], fps=fps)
            _apply_nowrap_constraint_if_needed(beat)
        normalized.append(beat)
    return normalized


def _scaffold_beats(
    creative_dir: Path,
    *,
    fps: float,
    duration_s: float,
    duration_in_frames: int,
    transcript: dict[str, Any] | None,
    source_reference_ids: list[str],
) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    if isinstance(transcript, dict) and isinstance(transcript.get("segments"), list):
        segments = [s for s in transcript["segments"] if isinstance(s, dict)]

    # Priority 1: scaffold from moments.json when non-empty
    moments_data = moments_mod.load(creative_dir)
    raw_moments = moments_data.get("moments") if isinstance(moments_data, dict) else []
    if isinstance(raw_moments, list) and raw_moments:
        beats_from_moments: list[dict[str, Any]] = []
        for idx, m in enumerate(raw_moments, start=1):
            if not isinstance(m, dict):
                continue
            raw_s = m.get("start")
            raw_e = m.get("end")
            if not _is_numeric(raw_s) or not _is_numeric(raw_e):
                continue
            s = max(0.0, float(raw_s))
            e = float(raw_e)
            if duration_s > 0:
                e = min(duration_s, e)
            if e <= s:
                continue
            bid = str(m.get("id") or f"beat-{idx:02d}").strip() or f"beat-{idx:02d}"
            sync_text = _overlapping_transcript_text(segments, s, e) if segments else ""
            meaning = str(m.get("concept") or "").strip()
            visual_purpose = str(m.get("why") or "").strip()
            beat = empty_beat_template(
                bid,
                start_s=s,
                end_s=e,
                fps=fps,
                duration_in_frames=duration_in_frames,
                transcript_sync=sync_text,
                meaning=meaning,
            )
            if visual_purpose:
                beat["visual_purpose"] = visual_purpose
            if source_reference_ids:
                beat["reference_links"] = list(source_reference_ids)
            _apply_nowrap_constraint_if_needed(beat)
            beats_from_moments.append(beat)
        if beats_from_moments:
            return beats_from_moments

    # Priority 2: scaffold from verbatim transcript segments
    if segments:
        beats_from_transcript: list[dict[str, Any]] = []
        for idx, seg in enumerate(segments, start=1):
            raw_s = seg.get("start")
            raw_e = seg.get("end")
            if not _is_numeric(raw_s) or not _is_numeric(raw_e):
                continue
            s = max(0.0, float(raw_s))
            e = float(raw_e)
            if duration_s > 0:
                e = min(duration_s, e)
            if e <= s:
                continue
            verbatim = seg.get("text") if isinstance(seg.get("text"), str) else ""
            beat = empty_beat_template(
                f"beat-{idx:02d}",
                start_s=s,
                end_s=e,
                fps=fps,
                duration_in_frames=duration_in_frames,
                transcript_sync=verbatim,
                meaning="",
            )
            if source_reference_ids:
                beat["reference_links"] = list(source_reference_ids)
            _apply_nowrap_constraint_if_needed(beat)
            beats_from_transcript.append(beat)
        if beats_from_transcript:
            return beats_from_transcript

    # Priority 3: single beat spanning full clean timeline
    span_end = duration_s if duration_s > 0 else max(1.0 / fps, 0.1)
    beat = empty_beat_template(
        "beat-01",
        start_s=0.0,
        end_s=span_end,
        fps=fps,
        duration_in_frames=duration_in_frames,
        transcript_sync="",
        meaning="",
    )
    if source_reference_ids:
        beat["reference_links"] = list(source_reference_ids)
    return [beat]


def _load_json_any(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def compile_production_brief(
    creative_dir: Path,
    *,
    beats: list[dict[str, Any]] | None = None,
    title: str | None = None,
    creative_direction_summary: str | None = None,
    status: str | None = None,
    outro_tail_s: float | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Compile and persist `edit/creative/production_brief.md` and `.json`.

    When `beats` is omitted, reuses an existing complete brief matching the
    current `brief.md` SHA-256 (unless `overwrite=True`), or scaffolds a draft
    from `moments.json` -> `transcript.json` -> full clean timeline with
    spoken transcript copied verbatim.
    """
    cdir = Path(creative_dir)
    ws = cdir / "workspace"
    meta_path = ws / "public" / "meta.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"workspace meta.json not found: {meta_path}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    fps = float(meta["fps"])
    duration_s = float(meta["duration_s"])
    duration_in_frames = int(meta["durationInFrames"])
    meta_summary: dict[str, Any] = {
        "fps": fps,
        "duration_s": duration_s,
        "durationInFrames": duration_in_frames,
    }
    if "width" in meta:
        meta_summary["width"] = meta["width"]
    if "height" in meta:
        meta_summary["height"] = meta["height"]

    transcript = _load_json_dict(ws / "public" / "transcript.json")
    captions_raw = _load_json_any(ws / "public" / "captions.json")
    if captions_raw is None:
        captions_raw = _load_json_any(cdir / "caption_blocks.json")

    if outro_tail_s is not None and (not _is_numeric(outro_tail_s) or float(outro_tail_s) < 0):
        raise ValueError(f"outro_tail_s must be a non-negative number, got {outro_tail_s!r}")
    eff_outro_tail_s = round(float(outro_tail_s), 3) if outro_tail_s is not None else 0.0
    last_word_end_s = _extract_last_word_end_s(transcript, fallback_duration_s=duration_s)
    recommended_duration_frames = compute_recommended_duration_frames(
        meta_summary,
        last_word_end_s=last_word_end_s,
        outro_tail_s=eff_outro_tail_s,
    )
    last_caption_end_s = extract_last_caption_end_s(captions_raw, transcript=transcript)
    eff_frames_for_beats = max(
        duration_in_frames,
        recommended_duration_frames,
        math.ceil((duration_s + eff_outro_tail_s) * fps) if eff_outro_tail_s > 0.0 else duration_in_frames,
    )

    source_reference_ids: list[str] = []
    ref_doc = ref_analysis_mod.load_reference_analysis(cdir)
    if isinstance(ref_doc, dict) and isinstance(ref_doc.get("references"), list):
        for entry in ref_doc["references"]:
            if (
                isinstance(entry, dict)
                and isinstance(entry.get("ref_id"), str)
                and entry["ref_id"].strip()
            ):
                source_reference_ids.append(entry["ref_id"].strip())

    brief_path = cdir / "brief.md"
    if not brief_path.is_file() and beats is None:
        raise FileNotFoundError("edit/creative/brief.md not found; write brief.md first")

    brief_sha256: str | None = None
    extracted_title = ""
    extracted_summary = ""
    if brief_path.is_file():
        brief_sha256 = _compute_file_sha256(brief_path)
        brief_text = brief_path.read_text(encoding="utf-8", errors="replace")
        extracted_title, extracted_summary = _extract_brief_header(brief_text)

    if beats is None and not overwrite:
        existing = load_production_brief(cdir)
        if (
            isinstance(existing, dict)
            and existing.get("status") == STATUS_COMPLETE
            and existing.get("brief_sha256") == brief_sha256
        ):
            if not production_brief_md_path(cdir).is_file():
                save_production_brief(cdir, existing, write_json=False)
            return existing

    if beats is not None:
        raw_height = meta.get("height")
        frame_h = int(raw_height) if _is_int(raw_height) and int(raw_height) > 0 else 1920
        compiled_beats = _normalize_supplied_beats(
            beats,
            fps=fps,
            duration_in_frames=eff_frames_for_beats,
            frame_height=frame_h,
        )
        doc_status = status or STATUS_COMPLETE
    else:
        compiled_beats = _scaffold_beats(
            cdir,
            fps=fps,
            duration_s=duration_s,
            duration_in_frames=eff_frames_for_beats,
            transcript=transcript,
            source_reference_ids=source_reference_ids,
        )
        doc_status = status or STATUS_DRAFT

    has_cta = any(_is_cta_or_outro_beat(b) for b in compiled_beats if isinstance(b, dict))
    suggested_tail = 1.75 if has_cta else 0.0

    doc: dict[str, Any] = {
        "version": SCHEMA_VERSION,
        "status": doc_status,
        "created_at": _utc_now_iso(),
        "title": title if title is not None else extracted_title,
        "brief_sha256": brief_sha256,
        "source_reference_ids": source_reference_ids,
        "meta": meta_summary,
        "outro_tail_s": eff_outro_tail_s,
        "suggested_outro_tail_s": suggested_tail,
        "recommended_duration_frames": recommended_duration_frames,
        "cta_safe_start_s": round(last_caption_end_s, 3),
        "creative_direction_summary": (
            creative_direction_summary
            if creative_direction_summary is not None
            else extracted_summary
        ),
        "beats": compiled_beats,
    }
    save_production_brief(cdir, doc, write_json=True)
    return doc


__all__ = [
    "MOTION_LIFECYCLE_KEYS",
    "PRODUCTION_BRIEF_JSON",
    "PRODUCTION_BRIEF_MD",
    "REQUIRED_BEAT_FIELDS",
    "SCHEMA_VERSION",
    "STATUS_COMPLETE",
    "STATUS_DRAFT",
    "SUGGESTED_OUTRO_TAIL_RANGE",
    "TIMING_REQUIRED_KEYS",
    "VALID_STATUSES",
    "ValidationIssue",
    "compile_production_brief",
    "compute_recommended_duration_frames",
    "empty_beat_template",
    "extract_last_caption_end_s",
    "find_multiword_latin_in_arabic",
    "load_production_brief",
    "production_brief_json_path",
    "production_brief_md_path",
    "render_production_brief_markdown",
    "save_production_brief",
    "seconds_to_frame_bounds",
    "validate_production_brief",
]
