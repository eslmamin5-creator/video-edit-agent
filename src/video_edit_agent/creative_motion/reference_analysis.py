"""Durable reference understanding artifact (`edit/creative/reference_analysis.json`).

Turns ephemeral model inspection of reference videos/images into a structured,
provenance-tracked artifact with an optional Gemini Vision path and an
automatic, offline-first local frames fallback (`claude_local_frames`).

Design rules:
- Local-first: Gemini is NEVER called unless `use_gemini=True` is passed
  explicitly; presence of `GEMINI_API_KEY` alone never triggers cloud calls.
- Graceful degradation: missing keys, missing SDKs, API errors, invalid model
  output, or frame-extraction errors degrade cleanly with explicit
  `fallback_reason` and `limitations` entries.
- Structural validation only: `validate_reference_analysis()` checks schema
  integrity and provenance — never taste scores and never Style Enums.
- Secret safety: API keys and key-like tokens are redacted from all error
  messages, limitations, saved JSON, and Markdown summaries.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from video_edit_agent.core.config import GeminiConfig, get_elevenlabs_key, get_gemini_key
from video_edit_agent.creative_motion import frames as frames_mod
from video_edit_agent.providers import gemini_client

SCHEMA_VERSION = 1
ANALYSIS_FILENAME = "reference_analysis.json"
SUMMARY_FILENAME = "reference_analysis.md"

PROVIDER_GEMINI = "gemini"
PROVIDER_LOCAL_FRAMES = "claude_local_frames"
VALID_PROVIDERS = (PROVIDER_GEMINI, PROVIDER_LOCAL_FRAMES)

STATUS_COMPLETE = "complete"
STATUS_PENDING = "pending_claude_review"

VALID_KINDS = ("video", "image", "gif")
VALID_STATUSES = (STATUS_COMPLETE, STATUS_PENDING)

ANALYSIS_FIELDS = (
    "composition",
    "speaker_treatment",
    "environment_behavior",
    "material_language",
    "asset_integration",
    "occlusion_depth",
    "masks_opacity",
    "typography",
    "transitions",
    "motion_grammar",
    "sound",
    "pacing",
    "density",
    "signature_moves",
    "use_adapt_do_not_use",
    "contradiction_audit",
)

_USE_ADAPT_KEYS = ("use", "adapt", "do_not_use")
_SECRET_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z_\-]{10,}"),
    re.compile(r"sk-[0-9A-Za-z_\-]{10,}"),
)
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", flags=re.DOTALL | re.IGNORECASE)


@dataclass
class ValidationIssue:
    level: str  # "error" | "warning"
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"level": self.level, "code": self.code, "message": self.message}


# --- path & hashing helpers ----------------------------------------------------------------


def analysis_json_path(creative_dir: Path) -> Path:
    return Path(creative_dir) / ANALYSIS_FILENAME


def analysis_md_path(creative_dir: Path) -> Path:
    return Path(creative_dir) / SUMMARY_FILENAME


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _is_relative_safe_path(value: str) -> bool:
    if not value or not value.strip():
        return False
    if value.startswith(("/", "\\")):
        return False
    if _WIN_DRIVE_RE.match(value):
        return False
    return not (PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute())


def _to_rel_posix(path: Path, rel_root: Path) -> str:
    p = Path(path)
    root = Path(rel_root)
    try:
        rel = p.resolve().relative_to(root.resolve()).as_posix()
        if _is_relative_safe_path(rel):
            return rel
    except ValueError:
        try:
            rel = Path(os.path.relpath(p.resolve(), root.resolve())).as_posix()
            if _is_relative_safe_path(rel):
                return rel
        except ValueError:
            pass
    return p.name


def _sanitize_rel_path(value: str | Path, rel_root: Path) -> str:
    if isinstance(value, str):
        norm = value.replace("\\", "/")
        if _is_relative_safe_path(norm) and not _WIN_DRIVE_RE.match(value):
            return norm
    return _to_rel_posix(Path(value), rel_root)


def _sanitize_frames(
    frames: list[dict[str, Any]] | None,
    rel_root: Path,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not frames:
        return out
    for item in frames:
        if not isinstance(item, dict):
            continue
        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        raw_time = item.get("time_s")
        time_s: float | int | None
        if raw_time is None or isinstance(raw_time, bool):
            time_s = None
        elif isinstance(raw_time, (int, float)):
            time_s = round(float(raw_time), 3)
        else:
            time_s = None
        out.append({"path": _sanitize_rel_path(raw_path, rel_root), "time_s": time_s})
    return out


# --- secret redaction ----------------------------------------------------------------------


def _active_secret_values() -> list[str]:
    candidates: set[str] = set()
    for env_name in ("GEMINI_API_KEY", "ELEVENLABS_API_KEY"):
        val = os.environ.get(env_name)
        if val:
            if len(val) >= 4:
                candidates.add(val)
            stripped = val.strip()
            if len(stripped) >= 4:
                candidates.add(stripped)
    for getter in (get_gemini_key, get_elevenlabs_key):
        try:
            val = getter()
        except Exception:  # noqa: BLE001 - redaction must never fail
            val = None
        if val:
            if len(val) >= 4:
                candidates.add(val)
            stripped = val.strip()
            if len(stripped) >= 4:
                candidates.add(stripped)
    return sorted(candidates, key=len, reverse=True)


def redact_secrets(text: str) -> str:
    if not text:
        return text
    out = text
    for secret in _active_secret_values():
        if secret in out:
            out = out.replace(secret, "[REDACTED]")
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


def _redact_deep(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_redact_deep(item) for item in value]
    if isinstance(value, dict):
        return {k: _redact_deep(v) for k, v in value.items()}
    return value


# --- schema defaults & persistence ---------------------------------------------------------


def empty_analysis_fields() -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for name in ANALYSIS_FIELDS:
        if name == "signature_moves":
            fields[name] = []
        elif name == "use_adapt_do_not_use":
            fields[name] = {"use": [], "adapt": [], "do_not_use": []}
        else:
            fields[name] = ""
    return fields


def _format_field_markdown(name: str, value: Any) -> list[str]:
    title = name.replace("_", " ").title()
    if name == "use_adapt_do_not_use" and isinstance(value, dict):
        lines = [f"- **{title}**:"]
        for key, label in (("use", "USE"), ("adapt", "ADAPT"), ("do_not_use", "DO NOT USE")):
            items = value.get(key)
            if isinstance(items, list) and items:
                lines.append(f"  - **{label}**:")
                for item in items:
                    lines.append(f"    - {item}")
            else:
                lines.append(f"  - **{label}**: (none)")
        return lines
    if isinstance(value, list):
        if not value:
            return [f"- **{title}**: (pending)"]
        lines = [f"- **{title}**:"]
        for item in value:
            lines.append(f"  - {item}")
        return lines
    if isinstance(value, str):
        text = value.strip()
        return [f"- **{title}**: {text if text else '(pending)'}"]
    if value is None:
        return [f"- **{title}**: (pending)"]
    return [f"- **{title}**: {json.dumps(value, ensure_ascii=False)}"]


def render_markdown_summary(doc: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Reference Analysis Summary",
        "",
        f"- **Schema Version**: {doc.get('version', SCHEMA_VERSION)}",
        f"- **Created At**: {doc.get('created_at', '')}",
    ]
    refs = doc.get("references")
    if not isinstance(refs, list) or not refs:
        lines += ["", "No references recorded.", ""]
        return redact_secrets("\n".join(lines))

    lines.append(f"- **References**: {len(refs)}")
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        ref_id = ref.get("ref_id", "unknown")
        name = ref.get("name", "")
        heading = f"## {ref_id} — {name}" if name else f"## {ref_id}"
        lines += [
            "",
            heading,
            "",
            "### Provenance",
            "",
            f"- **Status**: `{ref.get('status', '')}`",
            f"- **Kind**: `{ref.get('kind', '')}`",
            f"- **Provider**: `{ref.get('provider', '')}`",
            f"- **Model**: `{ref.get('model') or 'none'}`",
            f"- **Fallback Reason**: `{ref.get('fallback_reason') or 'none'}`",
            f"- **Reference SHA-256**: `{ref.get('reference_sha256', '')}`",
            f"- **Created At**: {ref.get('created_at', '')}",
            f"- **Contact Sheet**: `{ref.get('contact_sheet') or 'none'}`",
        ]
        extracted = ref.get("extracted_frames")
        if isinstance(extracted, list) and extracted:
            lines.append(f"- **Extracted Frames** ({len(extracted)}):")
            for frame in extracted:
                if not isinstance(frame, dict):
                    continue
                fpath = frame.get("path", "")
                ts = frame.get("time_s")
                if ts is not None:
                    lines.append(f"  - `{fpath}` ({ts}s)")
                else:
                    lines.append(f"  - `{fpath}`")
        else:
            lines.append("- **Extracted Frames**: none")

        lims = ref.get("limitations")
        if isinstance(lims, list) and lims:
            lines.append("- **Limitations**:")
            for lim in lims:
                lines.append(f"  - {lim}")
        else:
            lines.append("- **Limitations**: none")

        lines += ["", "### Analysis", ""]
        analysis = ref.get("analysis") if isinstance(ref.get("analysis"), dict) else {}
        for field_name in ANALYSIS_FIELDS:
            lines += _format_field_markdown(field_name, analysis.get(field_name))

    lines.append("")
    return redact_secrets("\n".join(lines))


def load_reference_analysis(creative_dir: Path) -> dict[str, Any] | None:
    p = analysis_json_path(creative_dir)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_reference_analysis(
    creative_dir: Path,
    doc: dict[str, Any],
    *,
    write_markdown: bool = True,
) -> tuple[Path, Path | None]:
    cdir = Path(creative_dir)
    cdir.mkdir(parents=True, exist_ok=True)
    clean_doc = _redact_deep(doc)
    json_path = analysis_json_path(cdir)
    json_path.write_text(
        json.dumps(clean_doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    md_path: Path | None = None
    if write_markdown:
        md_path = analysis_md_path(cdir)
        md_path.write_text(render_markdown_summary(clean_doc), encoding="utf-8")
    return json_path, md_path


# --- structural contract validator ---------------------------------------------------------


def _has_content(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(_has_content(item) for item in value)
    if isinstance(value, dict):
        return any(_has_content(v) for v in value.values())
    return True


def validate_reference_analysis(
    doc: dict[str, Any] | None,
    *,
    expected_ref_ids: list[str] | None = None,
    require_complete: bool = False,
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if not isinstance(doc, dict):
        issues.append(
            ValidationIssue(
                "error",
                "invalid-document",
                "reference_analysis.json is missing or not a JSON object",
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

    refs = doc.get("references")
    if not isinstance(refs, list):
        issues.append(
            ValidationIssue(
                "error",
                "invalid-references",
                "'references' must be a list",
            )
        )
        return issues

    seen_ids: set[str] = set()
    for idx, entry in enumerate(refs):
        if not isinstance(entry, dict):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-reference-entry",
                    f"references[{idx}] must be an object",
                )
            )
            continue

        raw_id = entry.get("ref_id")
        if isinstance(raw_id, str) and raw_id.strip():
            rid = raw_id.strip()
            if rid in seen_ids:
                issues.append(
                    ValidationIssue(
                        "error",
                        "duplicate-reference-id",
                        f"duplicate ref_id '{rid}'",
                    )
                )
            seen_ids.add(rid)
        else:
            rid = f"references[{idx}]"
            issues.append(
                ValidationIssue(
                    "error",
                    "missing-ref-id",
                    f"{rid}: 'ref_id' must be a non-empty string",
                )
            )

        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            issues.append(
                ValidationIssue(
                    "error",
                    "missing-ref-name",
                    f"{rid}: 'name' must be a non-empty string",
                )
            )

        kind = entry.get("kind")
        if kind not in VALID_KINDS:
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-kind",
                    f"{rid}: 'kind' must be one of {VALID_KINDS}, got {kind!r}",
                )
            )

        sha = entry.get("reference_sha256")
        if not isinstance(sha, str) or not sha.strip():
            issues.append(
                ValidationIssue(
                    "error",
                    "missing-sha256",
                    f"{rid}: 'reference_sha256' must be a non-empty string",
                )
            )

        provider = entry.get("provider")
        if provider not in VALID_PROVIDERS:
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-provider",
                    f"{rid}: 'provider' must be one of {VALID_PROVIDERS}, got {provider!r}",
                )
            )

        model_val = entry.get("model")
        if model_val is not None and not isinstance(model_val, str):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-model",
                    f"{rid}: 'model' must be a string or null",
                )
            )

        fb_reason = entry.get("fallback_reason")
        if provider == PROVIDER_LOCAL_FRAMES:
            if not isinstance(fb_reason, str) or not fb_reason.strip():
                issues.append(
                    ValidationIssue(
                        "error",
                        "missing-fallback-reason",
                        f"{rid}: 'fallback_reason' is required when provider is '{PROVIDER_LOCAL_FRAMES}'",
                    )
                )
        elif fb_reason is not None and not isinstance(fb_reason, str):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-fallback-reason",
                    f"{rid}: 'fallback_reason' must be a string or null",
                )
            )

        limitations = entry.get("limitations")
        if not isinstance(limitations, list) or not all(isinstance(x, str) for x in limitations):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-limitations",
                    f"{rid}: 'limitations' must be a list of strings",
                )
            )

        extracted = entry.get("extracted_frames")
        if not isinstance(extracted, list):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-extracted-frames",
                    f"{rid}: 'extracted_frames' must be a list",
                )
            )
        else:
            for fidx, frame in enumerate(extracted):
                if not isinstance(frame, dict):
                    issues.append(
                        ValidationIssue(
                            "error",
                            "invalid-extracted-frame",
                            f"{rid}: extracted_frames[{fidx}] must be an object",
                        )
                    )
                    continue
                fpath = frame.get("path")
                if not isinstance(fpath, str) or not fpath.strip():
                    issues.append(
                        ValidationIssue(
                            "error",
                            "invalid-extracted-frame",
                            f"{rid}: extracted_frames[{fidx}].path must be a non-empty string",
                        )
                    )
                elif not _is_relative_safe_path(fpath):
                    issues.append(
                        ValidationIssue(
                            "error",
                            "absolute-path",
                            f"{rid}: extracted_frames[{fidx}].path must be relative, got '{fpath}'",
                        )
                    )
                ts = frame.get("time_s")
                if ts is not None and (isinstance(ts, bool) or not isinstance(ts, (int, float))):
                    issues.append(
                        ValidationIssue(
                            "error",
                            "invalid-extracted-frame",
                            f"{rid}: extracted_frames[{fidx}].time_s must be numeric or null",
                        )
                    )

        sheet = entry.get("contact_sheet")
        if sheet is not None:
            if not isinstance(sheet, str) or not sheet.strip():
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-contact-sheet",
                        f"{rid}: 'contact_sheet' must be a non-empty relative string or null",
                    )
                )
            elif not _is_relative_safe_path(sheet):
                issues.append(
                    ValidationIssue(
                        "error",
                        "absolute-path",
                        f"{rid}: 'contact_sheet' must be relative, got '{sheet}'",
                    )
                )

        entry_created = entry.get("created_at")
        if not isinstance(entry_created, str) or not entry_created.strip():
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-created-at",
                    f"{rid}: 'created_at' must be a non-empty string",
                )
            )

        status = entry.get("status")
        if status not in VALID_STATUSES:
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-status",
                    f"{rid}: 'status' must be one of {VALID_STATUSES}, got {status!r}",
                )
            )

        analysis = entry.get("analysis")
        if not isinstance(analysis, dict):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-analysis",
                    f"{rid}: 'analysis' must be an object",
                )
            )
            continue

        for field_name in ANALYSIS_FIELDS:
            if field_name not in analysis:
                issues.append(
                    ValidationIssue(
                        "error",
                        "missing-analysis-field",
                        f"{rid}: analysis is missing required field '{field_name}'",
                    )
                )

        uadu = analysis.get("use_adapt_do_not_use")
        uadu_valid = isinstance(uadu, dict) and all(
            isinstance(uadu.get(k), list) for k in _USE_ADAPT_KEYS
        )
        if "use_adapt_do_not_use" in analysis and not uadu_valid:
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-use-adapt-do-not-use",
                    f"{rid}: 'use_adapt_do_not_use' must be an object with list keys "
                    "'use', 'adapt', and 'do_not_use'",
                )
            )

        if status == STATUS_COMPLETE:
            for field_name in ANALYSIS_FIELDS:
                if field_name not in analysis:
                    continue
                val = analysis[field_name]
                if field_name == "use_adapt_do_not_use":
                    if uadu_valid:
                        has_item = any(
                            _has_content(item)
                            for k in _USE_ADAPT_KEYS
                            for item in uadu[k]
                        )
                        if not has_item:
                            issues.append(
                                ValidationIssue(
                                    "error",
                                    "empty-analysis-field",
                                    f"{rid}: 'use_adapt_do_not_use' must include at least one "
                                    "non-empty item across use/adapt/do_not_use",
                                )
                            )
                elif not _has_content(val):
                    issues.append(
                        ValidationIssue(
                            "error",
                            "empty-analysis-field",
                            f"{rid}: analysis field '{field_name}' cannot be empty when complete",
                        )
                    )
        elif status == STATUS_PENDING and require_complete:
            issues.append(
                ValidationIssue(
                    "error",
                    "incomplete-analysis",
                    f"{rid}: reference analysis is '{STATUS_PENDING}' and must be completed",
                )
            )

    if expected_ref_ids:
        for expected_id in expected_ref_ids:
            if expected_id not in seen_ids:
                issues.append(
                    ValidationIssue(
                        "error",
                        "missing-reference",
                        f"expected reference '{expected_id}' is missing from reference_analysis",
                    )
                )

    return issues


# --- Gemini prompt & response parsing ------------------------------------------------------


def _build_gemini_prompt(ref_id: str, ref_name: str) -> str:
    return (
        f"Analyze reference video '{ref_name}' (id: {ref_id}) as a Senior Video Editor and "
        "Creative Director. Extract the transferable visual, compositional, kinetic, material, "
        "and audio craft directly from what is shown.\n\n"
        "Strict rules:\n"
        "- Stay strictly reference-led: do NOT label this with a canned style enum or template.\n"
        "- Do NOT copy the reference's logos, brand identity, footage, or literal text — describe "
        "only transferable craft, structure, and visual grammar.\n"
        "- If spoken/written Arabic appears in notes, never translate or formalize spoken dialect.\n"
        "- Return ONLY valid JSON (no prose outside JSON) with all 16 required keys below plus "
        "an optional 'limitations' list of strings:\n"
        "{\n"
        '  "composition": "<framing, layout zones, balance, focal hierarchy>",\n'
        '  "speaker_treatment": "<how the subject/speaker is framed, scaled, integrated>",\n'
        '  "environment_behavior": "<how the shot environment behaves or stays grounded>",\n'
        '  "material_language": "<textures, surfaces, lighting cues, graphic materials>",\n'
        '  "asset_integration": "<how visuals/props/graphics sit inside the frame world>",\n'
        '  "occlusion_depth": "<foreground/midground/background layering and occlusion cues>",\n'
        '  "masks_opacity": "<use of masks, cutouts, feathering, translucency, blending>",\n'
        '  "typography": "<type hierarchy, placement, weight, contrast, readability>",\n'
        '  "transitions": "<how scenes and beats connect across cuts or motion>",\n'
        '  "motion_grammar": "<entrances, builds, holds, exits, easing, anticipation, stagger>",\n'
        '  "sound": "<audio rhythm, accents, voice clarity, music/SFX restraint or silence>",\n'
        '  "pacing": "<shot rhythm, beat cadence, breathing room vs energy>",\n'
        '  "density": "<visual density, rest moments vs dense payoff moments>",\n'
        '  "signature_moves": ["<specific repeatable craft move 1>", "<move 2>"],\n'
        '  "use_adapt_do_not_use": {\n'
        '    "use": ["<grammar element to adopt directly and why>"],\n'
        '    "adapt": ["<element to adapt to the user content/brand and why>"],\n'
        '    "do_not_use": ["<element to reject (e.g. reference brand/content) and why>"]\n'
        "  },\n"
        '  "contradiction_audit": "<any tensions between reference moves and user/brand goals>",\n'
        '  "limitations": ["<optional observation gaps such as audio/resolution limits>"]\n'
        "}\n"
    )


def _parse_gemini_json(raw_text: str) -> dict[str, Any] | None:
    text = (raw_text or "").strip()
    if not text:
        return None
    for candidate in (text,):
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    match = _FENCED_JSON_RE.search(text)
    if match:
        try:
            obj = json.loads(match.group(1))
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    return None


def _coerce_string_list(value: Any) -> list[str] | None:
    if isinstance(value, list):
        return [redact_secrets(str(item).strip()) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [redact_secrets(value.strip())]
    return None


def _normalize_gemini_analysis(
    parsed: dict[str, Any],
) -> tuple[dict[str, Any], list[str]] | None:
    source = parsed.get("analysis") if isinstance(parsed.get("analysis"), dict) else parsed
    if not isinstance(source, dict):
        return None

    normalized: dict[str, Any] = {}
    for field_name in ANALYSIS_FIELDS:
        if field_name not in source:
            return None
        val = source[field_name]
        if field_name == "signature_moves":
            moves = _coerce_string_list(val)
            if not moves:
                return None
            normalized[field_name] = moves
        elif field_name == "use_adapt_do_not_use":
            if not isinstance(val, dict):
                return None
            lowered = {str(k).lower().replace(" ", "_"): v for k, v in val.items()}
            uadu: dict[str, list[str]] = {}
            for key in _USE_ADAPT_KEYS:
                if key not in lowered:
                    return None
                items = _coerce_string_list(lowered[key])
                if items is None:
                    return None
                uadu[key] = items
            if not any(uadu[k] for k in _USE_ADAPT_KEYS):
                return None
            normalized[field_name] = uadu
        else:
            if isinstance(val, str):
                text = val.strip()
            elif isinstance(val, list):
                parts = [str(x).strip() for x in val if str(x).strip()]
                text = "; ".join(parts)
            elif isinstance(val, dict) and val:
                text = json.dumps(val, ensure_ascii=False)
            else:
                text = ""
            if not text:
                return None
            normalized[field_name] = redact_secrets(text)

    raw_lims = parsed.get("limitations")
    limitations: list[str] = []
    if isinstance(raw_lims, list):
        limitations = [redact_secrets(str(x).strip()) for x in raw_lims if str(x).strip()]

    return normalized, limitations


# --- core analysis & workspace preparation -------------------------------------------------


def analyze_reference_file(
    ref_path: Path,
    *,
    ref_id: str,
    kind: str,
    frames_out_dir: Path,
    rel_root: Path,
    use_gemini: bool = False,
    frame_count: int = 10,
    model: str | None = None,
    existing_frames: list[dict[str, Any]] | None = None,
    existing_contact_sheet: str | None = None,
) -> dict[str, Any]:
    ref_path = Path(ref_path)
    frames_out_dir = Path(frames_out_dir)
    rel_root = Path(rel_root)

    reference_sha256 = compute_sha256(ref_path)
    created_at = _utc_now_iso()

    provider = PROVIDER_LOCAL_FRAMES
    resolved_model: str | None = None
    fallback_reason: str | None = None
    limitations: list[str] = []
    status = STATUS_PENDING
    analysis = empty_analysis_fields()

    if not use_gemini:
        fallback_reason = "local_default"
    elif kind != "video":
        fallback_reason = "non_video_local_frames"
        limitations.append(
            "Gemini video analysis applies to video references only; "
            "inspect this non-video reference locally."
        )
    elif not gemini_client.is_available():
        fallback_reason = "missing_api_key" if not get_gemini_key() else "gemini_unavailable"
        limitations.append(
            "Gemini is unavailable; fell back to local frames for Claude review."
        )
    else:
        target_model = model or GeminiConfig().vision_model
        prompt = _build_gemini_prompt(ref_id, ref_path.name)
        try:
            raw_response = gemini_client.analyze_video_segment(
                ref_path, prompt, model=model
            )
        except gemini_client.GeminiUnavailable as exc:
            fallback_reason = "gemini_unavailable"
            limitations.append(redact_secrets(str(exc)))
        except gemini_client.GeminiRequestError as exc:
            fallback_reason = "gemini_request_failed"
            limitations.append(redact_secrets(str(exc)))
        else:
            parsed = _parse_gemini_json(raw_response)
            normalized = _normalize_gemini_analysis(parsed) if parsed is not None else None
            if normalized is None:
                fallback_reason = "gemini_invalid_response"
                limitations.append(
                    "Gemini returned an invalid or incomplete JSON analysis; "
                    "fell back to local frames for Claude review."
                )
            else:
                analysis, model_lims = normalized
                provider = PROVIDER_GEMINI
                resolved_model = target_model
                fallback_reason = None
                limitations = model_lims
                status = STATUS_COMPLETE

    extracted_frames: list[dict[str, Any]] = []
    contact_sheet: str | None = None

    if kind == "video":
        try:
            got, sheet = frames_mod.frames_and_sheet(
                ref_path,
                frames_out_dir,
                count=frame_count,
                prefix="frame",
                sheet_name="sheet.jpg",
            )
            extracted_frames = [
                {"path": _to_rel_posix(p, rel_root), "time_s": round(float(t), 3)}
                for t, p in got
            ]
            contact_sheet = _to_rel_posix(sheet, rel_root)
        except frames_mod.FrameExtractionError as exc:
            limitations.append(redact_secrets(f"Frame extraction failed: {exc}"))
            extracted_frames = _sanitize_frames(existing_frames, rel_root)
            if existing_contact_sheet:
                contact_sheet = _sanitize_rel_path(existing_contact_sheet, rel_root)
    else:
        if existing_frames:
            extracted_frames = _sanitize_frames(existing_frames, rel_root)
        else:
            extracted_frames = [{"path": _to_rel_posix(ref_path, rel_root), "time_s": None}]
        contact_sheet = None

    entry: dict[str, Any] = {
        "ref_id": ref_id,
        "name": ref_path.name,
        "kind": kind,
        "reference_sha256": reference_sha256,
        "provider": provider,
        "model": resolved_model,
        "fallback_reason": fallback_reason,
        "limitations": [redact_secrets(item) for item in limitations],
        "extracted_frames": extracted_frames,
        "contact_sheet": contact_sheet,
        "created_at": created_at,
        "status": status,
        "analysis": analysis,
    }
    return _redact_deep(entry)


def _manifest_existing_frames(ref: dict[str, Any]) -> list[dict[str, Any]] | None:
    raw_frames = ref.get("frames")
    if not isinstance(raw_frames, list) or not raw_frames:
        return None
    raw_times = ref.get("frame_times_s") if isinstance(ref.get("frame_times_s"), list) else []
    out: list[dict[str, Any]] = []
    for i, fp in enumerate(raw_frames):
        if not isinstance(fp, str) or not fp.strip():
            continue
        ts = raw_times[i] if i < len(raw_times) else None
        out.append({"path": fp, "time_s": ts})
    return out or None


def _resolve_manifest_ref_path(ws: Path, ref: dict[str, Any], kind: str) -> Path | None:
    if kind == "video":
        if isinstance(ref.get("file"), str) and ref["file"].strip():
            return ws / ref["file"]
        if isinstance(ref.get("public"), str) and ref["public"].strip():
            return ws / "public" / ref["public"]
        return None
    if isinstance(ref.get("public"), str) and ref["public"].strip():
        return ws / "public" / ref["public"]
    if isinstance(ref.get("file"), str) and ref["file"].strip():
        return ws / ref["file"]
    return None


def prepare_reference_analysis(
    creative_dir: Path,
    manifest: dict[str, Any] | None = None,
    *,
    use_gemini: bool = False,
    frame_count: int = 10,
    model: str | None = None,
    write_markdown: bool = True,
    overwrite: bool = False,
) -> dict[str, Any]:
    cdir = Path(creative_dir)
    if manifest is None:
        mpath = cdir / "manifest.json"
        if mpath.is_file():
            try:
                loaded = json.loads(mpath.read_text(encoding="utf-8"))
                manifest = loaded if isinstance(loaded, dict) else {}
            except (OSError, ValueError):
                manifest = {}
        else:
            manifest = {}

    ws = cdir / "workspace"
    rel_root = ws / "public"

    existing_by_id: dict[str, dict[str, Any]] = {}
    if not overwrite:
        prev_doc = load_reference_analysis(cdir)
        if prev_doc and isinstance(prev_doc.get("references"), list):
            for item in prev_doc["references"]:
                if isinstance(item, dict) and isinstance(item.get("ref_id"), str):
                    existing_by_id[item["ref_id"]] = item

    results: list[dict[str, Any]] = []
    manifest_refs = manifest.get("references")
    if isinstance(manifest_refs, list):
        for idx, ref in enumerate(manifest_refs, start=1):
            if not isinstance(ref, dict):
                continue
            ref_id = str(ref.get("id") or ref.get("ref_id") or f"ref-{idx:02d}")
            kind = str(ref.get("kind") or "video")
            ref_path = _resolve_manifest_ref_path(ws, ref, kind)
            existing_frames = _manifest_existing_frames(ref)
            existing_sheet = (
                ref.get("contact_sheet") if isinstance(ref.get("contact_sheet"), str) else None
            )

            if ref_path is None or not ref_path.is_file():
                missing_name = str(ref.get("name") or ref_id)
                results.append(
                    _redact_deep(
                        {
                            "ref_id": ref_id,
                            "name": missing_name,
                            "kind": kind if kind in VALID_KINDS else "video",
                            "reference_sha256": str(ref.get("sha") or "missing"),
                            "provider": PROVIDER_LOCAL_FRAMES,
                            "model": None,
                            "fallback_reason": "missing_reference_file",
                            "limitations": [
                                f"Reference file for '{ref_id}' could not be found in workspace."
                            ],
                            "extracted_frames": _sanitize_frames(existing_frames, rel_root),
                            "contact_sheet": (
                                _sanitize_rel_path(existing_sheet, rel_root)
                                if existing_sheet
                                else None
                            ),
                            "created_at": _utc_now_iso(),
                            "status": STATUS_PENDING,
                            "analysis": empty_analysis_fields(),
                        }
                    )
                )
                continue

            current_sha = compute_sha256(ref_path)
            prev = existing_by_id.get(ref_id)
            if (
                not overwrite
                and prev is not None
                and prev.get("reference_sha256") == current_sha
                and prev.get("status") == STATUS_COMPLETE
            ):
                results.append(_redact_deep(prev))
                continue

            frames_out_dir = ws / "public" / "refs" / "analysis_frames" / ref_id
            entry = analyze_reference_file(
                ref_path,
                ref_id=ref_id,
                kind=kind,
                frames_out_dir=frames_out_dir,
                rel_root=rel_root,
                use_gemini=use_gemini,
                frame_count=frame_count,
                model=model,
                existing_frames=existing_frames,
                existing_contact_sheet=existing_sheet,
            )
            if isinstance(ref.get("name"), str) and ref["name"].strip():
                entry["name"] = redact_secrets(ref["name"].strip())
            results.append(entry)

    doc: dict[str, Any] = _redact_deep(
        {
            "version": SCHEMA_VERSION,
            "created_at": _utc_now_iso(),
            "references": results,
        }
    )
    save_reference_analysis(cdir, doc, write_markdown=write_markdown)
    return doc


__all__ = [
    "ANALYSIS_FIELDS",
    "ANALYSIS_FILENAME",
    "PROVIDER_GEMINI",
    "PROVIDER_LOCAL_FRAMES",
    "SCHEMA_VERSION",
    "STATUS_COMPLETE",
    "STATUS_PENDING",
    "SUMMARY_FILENAME",
    "VALID_PROVIDERS",
    "ValidationIssue",
    "analysis_json_path",
    "analysis_md_path",
    "analyze_reference_file",
    "compute_sha256",
    "empty_analysis_fields",
    "load_reference_analysis",
    "prepare_reference_analysis",
    "redact_secrets",
    "render_markdown_summary",
    "save_reference_analysis",
    "validate_reference_analysis",
]
