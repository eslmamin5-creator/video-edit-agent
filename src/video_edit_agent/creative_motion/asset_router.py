"""Creative Asset Router & `asset_manifest.json` tracker (`edit/creative/asset_manifest.json`).

Routes every visual asset declared in `edit/creative/production_brief.json`
through the strict 7-tier priority ladder:

    1. `user_asset`              — user-supplied project/workspace assets
    2. `brand_asset`             — approved brand kit assets (`public/brand/`)
    3. `source_frame_extracted`  — stills extracted from `public/clean.mp4` via `frames.py`
    4. `local_matte_cutout`      — local subject cutouts via `tools.make_matte`
    5. `remotion_vector`         — explicit procedural SVG/Canvas/chart/diagram elements
    6. `gemini_generated`        — optional cloud image generation via `gemini_client.generate_image`,
                                   STRICTLY gated on BOTH availability AND recorded human approval
    7. `external_manual`         — external/manual providers (e.g. Higgsfield)

Design rules:
- Anti-silent-degradation: NEVER silently degrade a `required=True` rich visual
  asset (or any beat whose `rejected_shortcuts` forbids generic shapes) into
  `remotion_vector` / generic shapes; record `silent_degradation_blocked=True`,
  escalate, and provide an explicit `fallback_plan`.
- Human-gated cloud generation (D09): `gemini_client.generate_image` is NEVER
  called unless `allow_gemini=True`, `gemini_client.is_available()`,
  `materialize=True`, AND `review.asset_generation_approval(creative_dir, asset_id)`
  returns valid user provenance (`actor == "user"` and non-empty `quote`).
- Graceful degradation without keys (D06): missing `GEMINI_API_KEY` or provider
  errors never crash the pipeline; they record `fallback_reason` and degrade
  cleanly to an explicit non-generic local fallback or `unresolved`.
- Secret safety & path hygiene: API keys are redacted via `redact_secrets`
  before any JSON write or error string; no private absolute paths are persisted
  in `asset_manifest.json`.
- Zero visual-style enums and zero automated taste scores.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from dotenv import dotenv_values

from video_edit_agent.core import config as config_mod
from video_edit_agent.core.env_file import find_project_env_file, resolve_secret
from video_edit_agent.creative_motion import frames as frames_mod
from video_edit_agent.creative_motion import production_brief as pb_mod
from video_edit_agent.creative_motion import review as review_mod
from video_edit_agent.creative_motion import tools as tools_mod
from video_edit_agent.creative_motion.reference_analysis import redact_secrets
from video_edit_agent.creative_motion.runtime import StudioUnavailable
from video_edit_agent.providers import gemini_client

SCHEMA_VERSION = 1
ASSET_MANIFEST_FILENAME = "asset_manifest.json"

TIER_USER_ASSET = "user_asset"
TIER_BRAND_ASSET = "brand_asset"
TIER_SOURCE_FRAME = "source_frame_extracted"
TIER_LOCAL_MATTE = "local_matte_cutout"
TIER_REMOTION_VECTOR = "remotion_vector"
TIER_GEMINI_GENERATED = "gemini_generated"
TIER_EXTERNAL_MANUAL = "external_manual"

TIER_ORDER: tuple[str, ...] = (
    TIER_USER_ASSET,
    TIER_BRAND_ASSET,
    TIER_SOURCE_FRAME,
    TIER_LOCAL_MATTE,
    TIER_REMOTION_VECTOR,
    TIER_GEMINI_GENERATED,
    TIER_EXTERNAL_MANUAL,
)

STATUS_SOURCED = "sourced"
STATUS_GENERATED = "generated"
STATUS_PENDING_APPROVAL = "pending_approval"
STATUS_UNRESOLVED = "unresolved"

VALID_STATUSES: tuple[str, ...] = (
    STATUS_SOURCED,
    STATUS_GENERATED,
    STATUS_PENDING_APPROVAL,
    STATUS_UNRESOLVED,
)

REQUIRED_ASSET_FIELDS: tuple[str, ...] = (
    "asset_id",
    "beat_id",
    "name",
    "required",
    "visual_usage",
    "crop_aspect_resolution",
    "candidate_source",
    "selected_tier",
    "provider",
    "license_note",
    "status",
    "public_path",
    "source_path",
    "fallback_plan",
    "fallback_reason",
    "approval_provenance",
    "visually_inspected",
    "silent_degradation_blocked",
)

_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_EMBEDDED_WIN_PATH_RE = re.compile(r"""(?:^|[\s"'(\[])[A-Za-z]:[\\/]""")
_EMBEDDED_UNC_PATH_RE = re.compile(r"""(?:^|[\s"'(\[])\\\\[^\s\\]+\\""")
_TIER_PREFIX_RE = re.compile(
    r"^(?:user_asset|user|local_user|brand_asset|brand|local_brand|"
    r"source_frame_extracted|source_frame|local_frames|local_matte_cutout|"
    r"local_matte|matte|remotion_vector|remotion|gemini_generated|gemini|"
    r"external_manual|external|manual|file|local)\s*[:=]\s*",
    flags=re.IGNORECASE,
)
_TIME_IN_TEXT_RE = re.compile(r"(?:^|[\s@:=])(\d+(?:\.\d+)?)\s*s\b", flags=re.IGNORECASE)

_SOURCE_FRAME_PHRASES = (
    "source_frame_extracted",
    "source_frame",
    "source frame",
    "extracted frame",
    "extract_frame",
    "extract frame",
    "freeze_frame",
    "freeze frame",
    "freeze-frame",
    "source_still",
    "source still",
    "video still",
    "speaker still",
    "still from",
    "frame from",
    "clean.mp4",
)

_MATTE_PHRASES = (
    "local_matte_cutout",
    "local_matte",
    "matte_cutout",
    "matte",
    "cutout",
    "cut-out",
    "cut out",
    "subject isolation",
    "subject mask",
    "speaker cutout",
    "speaker mask",
    "behind speaker",
    "behind-speaker",
    "alpha webm",
    "foreground subject",
    "rotoscope",
)

_EXTERNAL_MANUAL_PHRASES = (
    "external_manual",
    "manual_external",
    "higgsfield",
    "midjourney",
    "runway",
    "kling",
    "external provider",
    "manual external",
    "licensed stock",
    "stock_purchase",
    "client_shoot",
)

_GEMINI_PHRASES = (
    "gemini_generated",
    "gemini",
    "generate_image",
    "generated_image",
    "ai_generated",
    "ai generated",
    "cloud_generated",
    "cloud image",
    "imagen",
)

_VECTOR_TARGET_PHRASES = (
    "remotion_vector",
    "svg",
    "vector",
    "canvas",
    "chart",
    "bar chart",
    "line chart",
    "sparkline",
    "diagram",
    "flowchart",
    "graph",
    "gauge",
    "meter",
    "progress bar",
    "timeline",
    "callout",
    "arrow",
    "underline",
    "wireframe",
    "grid",
    "procedural",
    "code-drawn",
    "ui component",
    "kinetic typography",
    "kinetic type",
)

_GENERIC_SHORTCUT_PHRASES = (
    "generic shape",
    "generic shapes",
    "generic box",
    "generic boxes",
    "generic icon",
    "generic icons",
    "generic vector",
    "placeholder",
    "cheap shape",
    "basic shape",
    "flat box",
    "simple shape",
    "clipart",
    "أشكال عامة",
    "أشكال بدائية",
    "مربعات",
)

_RICH_VISUAL_PHRASES = (
    "photo",
    "photograph",
    "photographic",
    "photoreal",
    "realistic",
    "illustration",
    "illustrated",
    "3d",
    "cgi",
    "cinematic",
    "portrait",
    "product shot",
    "product photo",
    "product visual",
    "hero image",
    "hero visual",
    "hero object",
    "hero product",
    "key visual",
    "still life",
    "sculpture",
    "diorama",
    "clay",
    "painting",
    "watercolor",
    "oil paint",
    "artwork",
    "macro",
    "studio shot",
    "footage",
    "b-roll",
    "broll",
    "environment",
    "backdrop",
    "background",
    "custom background",
    "visual backdrop",
    "artistic",
    "editorial",
    "key scene",
    "key moment",
    "scene visual",
    "visual scene",
    "custom visual",
    "texture",
    "character",
    "hand-drawn",
    "poster",
    "prop",
    "صورة",
    "لقطة",
    "فوتوغرافي",
    "رسمة",
    "منتج",
    "خلفية",
    "مشهد فني",
    "مشهد بصري",
    "عمل فني",
)


def _compile_phrase_re(phrases: tuple[str, ...]) -> re.Pattern[str]:
    ordered = sorted(phrases, key=len, reverse=True)
    body = "|".join(re.escape(p) for p in ordered)
    return re.compile(rf"(?<![^\W_])(?:{body})(?![^\W_])", flags=re.IGNORECASE | re.UNICODE)


_SOURCE_FRAME_RE = _compile_phrase_re(_SOURCE_FRAME_PHRASES)
_MATTE_RE = _compile_phrase_re(_MATTE_PHRASES)
_EXTERNAL_MANUAL_RE = _compile_phrase_re(_EXTERNAL_MANUAL_PHRASES)
_GEMINI_RE = _compile_phrase_re(_GEMINI_PHRASES)
_VECTOR_TARGET_RE = _compile_phrase_re(_VECTOR_TARGET_PHRASES)
_GENERIC_SHORTCUT_RE = _compile_phrase_re(_GENERIC_SHORTCUT_PHRASES)
_RICH_VISUAL_RE = _compile_phrase_re(_RICH_VISUAL_PHRASES)


@dataclass
class ValidationIssue:
    level: str  # "error" | "warning"
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"level": self.level, "code": self.code, "message": self.message}


# --- path, secret & id helpers --------------------------------------------------------------


def asset_manifest_path(creative_dir: Path) -> Path:
    return Path(creative_dir) / ASSET_MANIFEST_FILENAME


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _redact_deep(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_redact_deep(item) for item in value]
    if isinstance(value, dict):
        return {k: _redact_deep(v) for k, v in value.items()}
    return value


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


def _has_parent_traversal(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    return ".." in PurePosixPath(norm).parts


def _to_safe_rel_posix(path: Path, rel_root: Path, *, prefix: str = "") -> str:
    p = Path(path)
    root = Path(rel_root)
    rel: str | None = None
    try:
        cand = p.resolve().relative_to(root.resolve()).as_posix()
        if not _looks_like_absolute_path(cand) and not _has_parent_traversal(cand):
            rel = cand
    except ValueError:
        rel = None
    if not rel:
        rel = p.name
    if prefix:
        rel = f"{prefix.rstrip('/')}/{rel.lstrip('/')}"
    return rel


def make_asset_id(beat_id: str, name: str) -> str:
    """Build a deterministic asset identifier `f"{beat_id}:{slug}"`."""
    clean_beat = str(beat_id).strip() or "beat"
    slug = re.sub(r"[^\w\-]+", "-", str(name).strip().lower(), flags=re.UNICODE)
    slug = re.sub(r"[-_]+", "-", slug).strip("-") or "asset"
    return f"{clean_beat}:{slug}"


def _safe_filename(identifier: str, *, max_len: int = 72) -> str:
    safe = re.sub(r"[^\w\-]+", "_", identifier, flags=re.UNICODE).strip("_") or "asset"
    if len(safe) > max_len:
        digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:8]
        safe = f"{safe[: max_len - 9].rstrip('_')}_{digest}"
    return safe


def _norm_stem(text: str) -> str:
    cleaned = re.sub(r"[^\w]+", "-", text.strip().lower(), flags=re.UNICODE)
    return re.sub(r"[-_]+", "-", cleaned).strip("-")


def _strip_tier_prefix(text: str) -> str:
    return _TIER_PREFIX_RE.sub("", text.strip()).strip()


def _stage_file(src: Path, dst: Path) -> None:
    """Hard-link when possible, otherwise copy; skips identical destination."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file():
        try:
            if dst.stat().st_size == src.stat().st_size and _compute_file_sha256(dst) == _compute_file_sha256(src):
                return
        except OSError:
            pass
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


# --- persistence ----------------------------------------------------------------------------


def load_asset_manifest(creative_dir: Path) -> dict[str, Any] | None:
    p = asset_manifest_path(creative_dir)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_asset_manifest(creative_dir: Path, doc: dict[str, Any]) -> Path:
    """Persist `edit/creative/asset_manifest.json` after deep-redacting secrets."""
    cdir = Path(creative_dir)
    cdir.mkdir(parents=True, exist_ok=True)
    clean_doc = _redact_deep(doc)
    path = asset_manifest_path(cdir)
    path.write_text(
        json.dumps(clean_doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def mark_visually_inspected(
    creative_dir: Path,
    asset_id: str,
    *,
    inspected: bool = True,
) -> dict[str, Any]:
    """Record whether an asset in `asset_manifest.json` has been visually inspected."""
    cdir = Path(creative_dir)
    doc = load_asset_manifest(cdir)
    if doc is None or not isinstance(doc.get("assets"), list):
        raise FileNotFoundError(f"asset manifest not found in {cdir}")
    target: dict[str, Any] | None = None
    for entry in doc["assets"]:
        if isinstance(entry, dict) and entry.get("asset_id") == asset_id:
            entry["visually_inspected"] = bool(inspected)
            target = entry
            break
    if target is None:
        raise KeyError(f"asset_id not found in asset_manifest.json: {asset_id}")
    doc["updated_at"] = _utc_now_iso()
    save_asset_manifest(cdir, doc)
    return copy.deepcopy(target)


# --- file search & intent classification helpers --------------------------------------------


def _iter_files(
    root: Path,
    *,
    exclude_dirs: tuple[str, ...] = (),
    exclude_names: set[str] | None = None,
    exclude_suffixes: tuple[str, ...] = (".key",),
) -> list[Path]:
    if not root.is_dir():
        return []
    excluded_norm = {d.strip("/\\").lower() for d in exclude_dirs}
    out: list[Path] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if p.name.startswith(".") or p.suffix.lower() in exclude_suffixes:
            continue
        if exclude_names and p.name.lower() in exclude_names:
            continue
        try:
            rel_parts = [part.lower() for part in p.relative_to(root).parts[:-1]]
        except ValueError:
            rel_parts = []
        if any(part in excluded_norm for part in rel_parts):
            continue
        out.append(p)
    return out


def _extract_lookup_hints(raw_asset: dict[str, Any], safe_id: str = "") -> list[str]:
    hints: list[str] = []
    for key in ("public_path", "source_path", "path", "file"):
        val = raw_asset.get(key)
        if isinstance(val, str) and val.strip():
            hints.append(val.strip().replace("\\", "/"))
    cand = raw_asset.get("candidate_source")
    if isinstance(cand, str) and cand.strip():
        stripped = _strip_tier_prefix(cand)
        if stripped:
            hints.append(stripped.replace("\\", "/"))
    name = raw_asset.get("name")
    if isinstance(name, str) and name.strip():
        hints.append(name.strip())
    if safe_id:
        hints.append(safe_id)
    # Deduplicate preserving order
    seen: set[str] = set()
    uniq: list[str] = []
    for h in hints:
        low = h.lower()
        if low not in seen:
            seen.add(low)
            uniq.append(h)
    return uniq


def _match_file_in_roots(
    roots: list[tuple[Path, str]],
    hints: list[str],
    *,
    exclude_dirs_by_root: dict[Path, tuple[str, ...]] | None = None,
    exclude_names: set[str] | None = None,
) -> tuple[Path, Path, str] | None:
    """Search candidate roots strictly in order: exact rel path -> filename -> stem -> slug stem."""
    if not hints:
        return None
    excl_map = exclude_dirs_by_root or {}

    for root, label in roots:
        files = _iter_files(
            root,
            exclude_dirs=excl_map.get(root, ()),
            exclude_names=exclude_names,
        )
        if not files:
            continue

        rel_index: dict[str, Path] = {}
        name_index: dict[str, Path] = {}
        stem_index: dict[str, Path] = {}
        slug_index: dict[str, Path] = {}
        for p in files:
            rel_posix = p.relative_to(root).as_posix().lower()
            rel_index.setdefault(rel_posix, p)
            name_index.setdefault(p.name.lower(), p)
            stem_index.setdefault(p.stem.lower(), p)
            ns = _norm_stem(p.stem)
            if len(ns) >= 2:
                slug_index.setdefault(ns, p)

        # Pass 1: exact relative path match (with or without leading root folder name)
        root_name = root.name.lower()
        for hint in hints:
            clean = hint.strip().replace("\\", "/").lstrip("./")
            if not clean or _looks_like_absolute_path(clean):
                continue
            low = clean.lower()
            candidates = [low]
            if low.startswith(f"{root_name}/"):
                candidates.append(low[len(root_name) + 1 :])
            if low.startswith("public/"):
                sub = low[len("public/") :]
                candidates.append(sub)
                if sub.startswith(f"{root_name}/"):
                    candidates.append(sub[len(root_name) + 1 :])
            for c in candidates:
                if c in rel_index:
                    return rel_index[c], root, label

        # Pass 2: exact filename match
        for hint in hints:
            base = PurePosixPath(hint.replace("\\", "/")).name.lower()
            if base and base in name_index:
                return name_index[base], root, label

        # Pass 3: exact stem match
        for hint in hints:
            base = PurePosixPath(hint.replace("\\", "/")).stem.lower()
            if base and base in stem_index:
                return stem_index[base], root, label

        # Pass 4: normalized slug stem match
        for hint in hints:
            base_stem = PurePosixPath(hint.replace("\\", "/")).stem
            ns = _norm_stem(base_stem)
            if len(ns) >= 2 and ns in slug_index:
                return slug_index[ns], root, label

    return None


def _combined_asset_text(raw_asset: dict[str, Any]) -> str:
    parts = [
        str(raw_asset.get("candidate_source") or ""),
        str(raw_asset.get("name") or ""),
        str(raw_asset.get("visual_usage") or raw_asset.get("usage") or ""),
        str(raw_asset.get("kind") or ""),
    ]
    return " ".join(p for p in parts if p)


def _is_explicit_external_manual(raw_asset: dict[str, Any]) -> bool:
    cand = str(raw_asset.get("candidate_source") or "")
    if _EXTERNAL_MANUAL_RE.search(cand):
        return True
    tier_hint = str(raw_asset.get("tier") or raw_asset.get("preferred_tier") or "").lower()
    return tier_hint == TIER_EXTERNAL_MANUAL


def _is_explicit_gemini(raw_asset: dict[str, Any]) -> bool:
    cand = str(raw_asset.get("candidate_source") or "")
    if _GEMINI_RE.search(cand):
        return True
    tier_hint = str(raw_asset.get("tier") or raw_asset.get("preferred_tier") or "").lower()
    return tier_hint == TIER_GEMINI_GENERATED


def _requests_source_frame(raw_asset: dict[str, Any]) -> bool:
    for k in ("source_frame_time_s", "frame_time_s", "extract_time_s"):
        v = raw_asset.get(k)
        if v is not None and not isinstance(v, bool) and isinstance(v, (int, float)):
            return True
    tier_hint = str(raw_asset.get("tier") or raw_asset.get("preferred_tier") or "").lower()
    if tier_hint == TIER_SOURCE_FRAME:
        return True
    return bool(_SOURCE_FRAME_RE.search(_combined_asset_text(raw_asset)))


def _requests_local_matte(raw_asset: dict[str, Any]) -> bool:
    tier_hint = str(raw_asset.get("tier") or raw_asset.get("preferred_tier") or "").lower()
    if tier_hint == TIER_LOCAL_MATTE:
        return True
    return bool(_MATTE_RE.search(_combined_asset_text(raw_asset)))


def _is_rich_visual_asset(raw_asset: dict[str, Any]) -> bool:
    return bool(_RICH_VISUAL_RE.search(_combined_asset_text(raw_asset)))


def _beat_forbids_generic_shapes(beat: dict[str, Any]) -> bool:
    shortcuts = beat.get("rejected_shortcuts")
    if not isinstance(shortcuts, list):
        return False
    joined = " ".join(str(x) for x in shortcuts if isinstance(x, str))
    return bool(_GENERIC_SHORTCUT_RE.search(joined))


def _beat_explicitly_forbids_vector(beat: dict[str, Any]) -> bool:
    shortcuts = beat.get("rejected_shortcuts")
    if not isinstance(shortcuts, list):
        return False
    joined = " ".join(str(x) for x in shortcuts if isinstance(x, str)).lower()
    return "remotion_vector" in joined or "generic vector" in joined


def _targets_remotion_vector(raw_asset: dict[str, Any]) -> bool:
    tier_hint = str(raw_asset.get("tier") or raw_asset.get("preferred_tier") or "").lower()
    if tier_hint == TIER_REMOTION_VECTOR:
        return True
    cand = str(raw_asset.get("candidate_source") or "")
    if _VECTOR_TARGET_RE.search(cand):
        return True
    name_usage = (
        f"{raw_asset.get('name') or ''} "
        f"{raw_asset.get('visual_usage') or raw_asset.get('usage') or ''}"
    )
    return not cand.strip() and bool(_VECTOR_TARGET_RE.search(name_usage))


def _is_valid_approval_provenance(prov: Any) -> bool:
    if not isinstance(prov, dict):
        return False
    if prov.get("actor") != "user":
        return False
    quote = prov.get("quote")
    return isinstance(quote, str) and bool(quote.strip())


def _extract_frame_time(raw_asset: dict[str, Any], beat: dict[str, Any]) -> float:
    for key in ("source_frame_time_s", "frame_time_s", "extract_time_s", "time_s"):
        val = raw_asset.get(key)
        if not isinstance(val, bool) and isinstance(val, (int, float)):
            return max(0.0, float(val))
    cand = str(raw_asset.get("candidate_source") or "")
    m = _TIME_IN_TEXT_RE.search(cand)
    if m:
        return max(0.0, float(m.group(1)))
    timing = beat.get("timing")
    if isinstance(timing, dict):
        s = timing.get("start_s")
        e = timing.get("end_s")
        if (
            not isinstance(s, bool)
            and not isinstance(e, bool)
            and isinstance(s, (int, float))
            and isinstance(e, (int, float))
            and float(e) > float(s)
        ):
            return round((float(s) + float(e)) / 2.0, 3)
    return 0.0


def _extract_matte_window(raw_asset: dict[str, Any], beat: dict[str, Any]) -> tuple[float, float] | None:
    raw_s = raw_asset.get("matte_start_s")
    raw_e = raw_asset.get("matte_end_s")
    if (
        not isinstance(raw_s, bool)
        and not isinstance(raw_e, bool)
        and isinstance(raw_s, (int, float))
        and isinstance(raw_e, (int, float))
        and float(raw_e) > float(raw_s) >= 0.0
    ):
        return float(raw_s), float(raw_e)
    timing = beat.get("timing")
    if isinstance(timing, dict):
        s = timing.get("start_s")
        e = timing.get("end_s")
        if (
            not isinstance(s, bool)
            and not isinstance(e, bool)
            and isinstance(s, (int, float))
            and isinstance(e, (int, float))
            and float(e) > float(s) >= 0.0
        ):
            return float(s), float(e)
    return None


def _build_gemini_prompt(
    raw_asset: dict[str, Any],
    beat: dict[str, Any],
    *,
    crop_aspect_resolution: str,
) -> str:
    explicit = raw_asset.get("prompt") or raw_asset.get("generation_prompt")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    name = str(raw_asset.get("name") or "").strip()
    usage = str(raw_asset.get("visual_usage") or raw_asset.get("usage") or "").strip()
    parts = [f"Create visual asset: {name}."]
    if usage:
        parts.append(f"Visual usage: {usage}.")
    if crop_aspect_resolution:
        parts.append(f"Target crop/aspect/resolution: {crop_aspect_resolution}.")
    comp = beat.get("composition")
    if isinstance(comp, str) and comp.strip():
        parts.append(f"Scene composition context: {comp.strip()}.")
    return " ".join(parts)


def _try_declared_local_fallback(
    raw_asset: dict[str, Any],
    *,
    ws: Path,
    user_assets_dir: Path | None,
    safe_id: str,
    materialize: bool,
) -> tuple[str, str, str | None, str | None] | None:
    """Resolve an explicitly declared non-generic local fallback file if it exists."""
    fb_hint = raw_asset.get("local_fallback") or raw_asset.get("fallback_source")
    if not isinstance(fb_hint, str) or not fb_hint.strip():
        return None
    if _GENERIC_SHORTCUT_RE.search(fb_hint) or _VECTOR_TARGET_RE.search(fb_hint):
        return None
    hints = [_strip_tier_prefix(fb_hint).replace("\\", "/")]
    pub = ws / "public"
    search_roots: list[tuple[Path, str]] = [
        (pub / "assets", "public_assets"),
        (pub / "user", "public_user"),
        (pub / "brand", "public_brand"),
        (ws / "docs", "docs"),
    ]
    if user_assets_dir is not None and Path(user_assets_dir).is_dir():
        search_roots.append((Path(user_assets_dir), "user_assets_dir"))

    excl = {pub / "assets": ("frames", "generated")}
    hit = _match_file_in_roots(search_roots, hints, exclude_dirs_by_root=excl)
    if hit is None:
        return None
    matched, root, label = hit
    if label == "public_brand":
        rel = _to_safe_rel_posix(matched, pub)
        return TIER_BRAND_ASSET, "local_brand", rel, rel
    if label in ("public_assets", "public_user"):
        rel = _to_safe_rel_posix(matched, pub)
        return TIER_USER_ASSET, "local_user", rel, rel
    src_rel = _to_safe_rel_posix(matched, ws if label == "docs" else root, prefix="" if label == "docs" else "user_assets")
    pub_rel: str | None = None
    if materialize:
        dst = pub / "assets" / matched.name
        if dst.is_file() and _compute_file_sha256(dst) != _compute_file_sha256(matched):
            dst = pub / "assets" / f"{safe_id}_{matched.name}"
        _stage_file(matched, dst)
        pub_rel = _to_safe_rel_posix(dst, pub)
    return TIER_USER_ASSET, "local_user", pub_rel, src_rel


def _make_entry(
    *,
    asset_id: str,
    beat_id: str,
    name: str,
    required: bool,
    visual_usage: str,
    crop_aspect_resolution: str,
    candidate_source: str,
    selected_tier: str | None,
    provider: str | None,
    license_note: str,
    status: str,
    public_path: str | None,
    source_path: str | None,
    fallback_plan: str,
    fallback_reason: str | None,
    approval_provenance: dict[str, Any] | None,
    visually_inspected: bool,
    silent_degradation_blocked: bool,
) -> dict[str, Any]:
    return {
        "asset_id": asset_id,
        "beat_id": beat_id,
        "name": name,
        "required": bool(required),
        "visual_usage": visual_usage,
        "crop_aspect_resolution": crop_aspect_resolution,
        "candidate_source": candidate_source,
        "selected_tier": selected_tier,
        "provider": provider,
        "license_note": license_note,
        "status": status,
        "public_path": public_path,
        "source_path": source_path,
        "fallback_plan": redact_secrets(fallback_plan),
        "fallback_reason": redact_secrets(fallback_reason) if isinstance(fallback_reason, str) else None,
        "approval_provenance": _redact_deep(approval_provenance) if approval_provenance is not None else None,
        "visually_inspected": bool(visually_inspected),
        "silent_degradation_blocked": bool(silent_degradation_blocked),
    }


# --- single-asset 7-tier router -------------------------------------------------------------


def _repo_root() -> Path:
    """Repository root directory (4 levels up from `src/video_edit_agent/creative_motion/asset_router.py`)."""
    return Path(__file__).resolve().parents[3]


def _read_dotenv_nonblank(env_path: Path) -> dict[str, str]:
    if not env_path.is_file():
        return {}
    try:
        raw = dotenv_values(env_path)
    except OSError:
        return {}
    return {
        k.strip(): v.strip()
        for k, v in raw.items()
        if isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
    }


def load_repo_env_fallback(
    creative_dir: Path | None = None,
    *,
    repo_root: Path | None = None,
) -> list[str]:
    """Load missing environment variables from video project `.env` or repo-root `.env`.

    Precedence (highest wins):
      1. Existing non-blank `os.environ`
      2. Nearest `.env` walking up from `creative_dir` (the video project folder)
      3. Repository root `.env` (`repo_root / ".env"`)

    Returns ONLY the list of loaded variable names (never secret values).
    """
    candidates: list[Path] = []
    if creative_dir is not None:
        proj_env = find_project_env_file(Path(creative_dir))
        if proj_env is not None:
            candidates.append(proj_env)
    root_env = (Path(repo_root) if repo_root is not None else _repo_root()) / ".env"
    if root_env.is_file():
        try:
            root_resolved = root_env.resolve()
            if all(c.resolve() != root_resolved for c in candidates):
                candidates.append(root_env)
        except OSError:
            candidates.append(root_env)

    loaded_keys: list[str] = []
    for env_file in candidates:
        for key, value in _read_dotenv_nonblank(env_file).items():
            existing = os.environ.get(key)
            if existing is None or not existing.strip():
                os.environ[key] = value
                loaded_keys.append(key)
    return loaded_keys


def ai_enrichment_status(
    creative_dir: Path | None = None,
    *,
    allow_gemini: bool = True,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Report whether Gemini AI visual enrichment is available (from env, project `.env`, or repo-root `.env`).

    Never returns or logs any secret value. Always confirms that generation stays behind
    the explicit human approval gate and retains a clean local fallback when unavailable.
    """
    if allow_gemini:
        load_repo_env_fallback(creative_dir, repo_root=repo_root)
    key_in_env_or_cwd = bool(config_mod.get_gemini_key())
    key_in_project = False
    if not key_in_env_or_cwd and creative_dir is not None:
        key_in_project = bool(resolve_secret("GEMINI_API_KEY", start=Path(creative_dir)))
    key_in_repo = False
    if not key_in_env_or_cwd and not key_in_project:
        root_env = (Path(repo_root) if repo_root is not None else _repo_root()) / ".env"
        key_in_repo = bool(_read_dotenv_nonblank(root_env).get("GEMINI_API_KEY"))
    key_present = key_in_env_or_cwd or key_in_project or key_in_repo
    available = bool(allow_gemini and gemini_client.is_available())
    return {
        "enabled": available,
        "provider": "gemini" if available else None,
        "key_present": key_present,
        "requires_user_approval": True,
        "prefer_for_key_scenes": available,
        "fallback_mode": "local_clean",
    }


def _route_single_asset(
    cdir: Path,
    ws: Path,
    beat: dict[str, Any],
    raw_asset: dict[str, Any],
    *,
    asset_id: str,
    default_resolution: str,
    user_assets_dir: Path | None,
    cache_dir: Path | None,
    allow_gemini: bool,
    materialize: bool,
    gemini_model: str,
) -> dict[str, Any]:
    beat_id = str(beat.get("beat_id") or "beat").strip() or "beat"
    name = str(raw_asset.get("name") or "unnamed").strip() or "unnamed"
    required = bool(raw_asset.get("required", False))
    visual_usage = str(raw_asset.get("visual_usage") or raw_asset.get("usage") or "").strip()
    crop_aspect_resolution = str(
        raw_asset.get("crop_aspect_resolution")
        or raw_asset.get("aspect_resolution")
        or raw_asset.get("resolution")
        or default_resolution
    ).strip()
    raw_cand = str(raw_asset.get("candidate_source") or "").strip()
    candidate_source = (
        Path(raw_cand).name if _looks_like_absolute_path(raw_cand) else raw_cand
    )
    raw_license = str(raw_asset.get("license_note") or "").strip()
    raw_fallback = str(raw_asset.get("fallback_plan") or "").strip()
    safe_id = _safe_filename(asset_id)

    pub = ws / "public"
    hints = _extract_lookup_hints(raw_asset, safe_id=safe_id)
    forbids_generic = _beat_forbids_generic_shapes(beat)
    rich_visual = _is_rich_visual_asset(raw_asset)

    # ── TIER 1: user_asset ──────────────────────────────────────────────────────────────────
    user_roots: list[tuple[Path, str]] = [
        (pub / "assets", "public_assets"),
        (pub / "user", "public_user"),
        (ws / "docs", "docs"),
    ]
    if user_assets_dir is not None and Path(user_assets_dir).is_dir():
        user_roots.append((Path(user_assets_dir), "user_assets_dir"))

    user_hit = _match_file_in_roots(
        user_roots,
        hints,
        exclude_dirs_by_root={pub / "assets": ("frames", "generated")},
    )
    if user_hit is not None:
        matched, root, label = user_hit
        if label in ("public_assets", "public_user"):
            pub_rel = _to_safe_rel_posix(matched, pub)
            src_rel = pub_rel
        else:
            src_rel = _to_safe_rel_posix(
                matched,
                ws if label == "docs" else root,
                prefix="" if label == "docs" else "user_assets",
            )
            pub_rel = None
            if materialize:
                dst = pub / "assets" / matched.name
                if dst.is_file() and _compute_file_sha256(dst) != _compute_file_sha256(matched):
                    dst = pub / "assets" / f"{safe_id}_{matched.name}"
                _stage_file(matched, dst)
                pub_rel = _to_safe_rel_posix(dst, pub)
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_USER_ASSET,
            provider="local_user",
            license_note=raw_license or "User-supplied project asset.",
            status=STATUS_SOURCED,
            public_path=pub_rel,
            source_path=src_rel,
            fallback_plan=raw_fallback,
            fallback_reason=None,
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=False,
        )

    # ── TIER 2: brand_asset ─────────────────────────────────────────────────────────────────
    brand_dir = pub / "brand"
    brand_exclude = set() if any("profile.json" in h.lower() for h in hints) else {"profile.json"}
    brand_hit = _match_file_in_roots(
        [(brand_dir, "public_brand")],
        hints,
        exclude_names=brand_exclude,
    )
    if brand_hit is None and brand_dir.is_dir():
        combined = _combined_asset_text(raw_asset).lower()
        for role_word, subdir in (("logo", "logos"), ("font", "fonts"), ("brand guide", "guides")):
            if role_word in combined and ("brand" in combined or role_word == "logo"):
                sub_files = _iter_files(brand_dir / subdir)
                if sub_files:
                    brand_hit = (sub_files[0], brand_dir, "public_brand")
                    break
    if brand_hit is not None:
        matched, _root, _label = brand_hit
        pub_rel = _to_safe_rel_posix(matched, pub)
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_BRAND_ASSET,
            provider="local_brand",
            license_note=raw_license or "Approved brand kit asset.",
            status=STATUS_SOURCED,
            public_path=pub_rel,
            source_path=pub_rel,
            fallback_plan=raw_fallback,
            fallback_reason=None,
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=False,
        )

    # ── TIER 3: source_frame_extracted ──────────────────────────────────────────────────────
    frames_dir = pub / "assets" / "frames"
    frame_hit = _match_file_in_roots([(frames_dir, "public_frames")], hints)
    if frame_hit is None and frames_dir.is_dir():
        prefixed = sorted(frames_dir.glob(f"{safe_id}-*"))
        if prefixed and prefixed[0].is_file():
            frame_hit = (prefixed[0], frames_dir, "public_frames")

    if frame_hit is not None:
        matched, _root, _label = frame_hit
        pub_rel = _to_safe_rel_posix(matched, pub)
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_SOURCE_FRAME,
            provider="local_frames",
            license_note=raw_license or "Extracted frame from project source video.",
            status=STATUS_SOURCED,
            public_path=pub_rel,
            source_path="clean.mp4",
            fallback_plan=raw_fallback,
            fallback_reason=None,
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=False,
        )

    if _requests_source_frame(raw_asset):
        clean_video = pub / "clean.mp4"
        if not clean_video.is_file():
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=TIER_SOURCE_FRAME,
                provider="local_frames",
                license_note=raw_license or "Source video frame extraction.",
                status=STATUS_UNRESOLVED,
                public_path=None,
                source_path=None,
                fallback_plan=raw_fallback
                or "Stage workspace/public/clean.mp4 before extracting source frames, or provide a user asset.",
                fallback_reason="missing_clean_video",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=bool(required or rich_visual or forbids_generic),
            )
        if not materialize:
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=TIER_SOURCE_FRAME,
                provider="local_frames",
                license_note=raw_license or "Source video frame extraction (dry-run).",
                status=STATUS_UNRESOLVED,
                public_path=None,
                source_path="clean.mp4",
                fallback_plan=raw_fallback
                or "Run `videoedit studio assets <video>` (without --dry-run) to extract the source frame.",
                fallback_reason="dry_run_not_materialized",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=False,
            )
        target_t = _extract_frame_time(raw_asset, beat)
        try:
            produced = frames_mod.extract_frames(
                clean_video,
                frames_dir,
                times=[target_t],
                prefix=safe_id,
            )
        except (frames_mod.FrameExtractionError, OSError, ValueError, RuntimeError) as exc:
            err_msg = redact_secrets(str(exc))
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=TIER_SOURCE_FRAME,
                provider="local_frames",
                license_note=raw_license or "Source video frame extraction.",
                status=STATUS_UNRESOLVED,
                public_path=None,
                source_path="clean.mp4",
                fallback_plan=raw_fallback
                or f"Source frame extraction failed ({err_msg}). Supply a user image in workspace/public/assets/ or fix ffmpeg/clean.mp4.",
                fallback_reason="frame_extraction_failed",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=bool(required or rich_visual or forbids_generic),
            )
        actual_t, frame_path = produced[0]
        pub_rel = _to_safe_rel_posix(frame_path, pub)
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_SOURCE_FRAME,
            provider="local_frames",
            license_note=raw_license or f"Extracted from clean.mp4 at {actual_t:.2f}s.",
            status=STATUS_SOURCED,
            public_path=pub_rel,
            source_path="clean.mp4",
            fallback_plan=raw_fallback,
            fallback_reason=None,
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=False,
        )

    # ── TIER 4: local_matte_cutout ──────────────────────────────────────────────────────────
    matte_dir = pub / "matte"
    matte_hit = _match_file_in_roots([(matte_dir, "public_matte")], hints)
    if matte_hit is None and _requests_local_matte(raw_asset) and matte_dir.is_dir():
        beat_slug = _safe_filename(beat_id)
        for cand_stem in (safe_id, beat_slug):
            cand_file = matte_dir / f"{cand_stem}.webm"
            if cand_file.is_file():
                matte_hit = (cand_file, matte_dir, "public_matte")
                break

    if matte_hit is not None:
        matched, _root, _label = matte_hit
        pub_rel = _to_safe_rel_posix(matched, pub)
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_LOCAL_MATTE,
            provider="local_matte",
            license_note=raw_license or "Locally generated subject matte cutout from clean.mp4.",
            status=STATUS_SOURCED,
            public_path=pub_rel,
            source_path="clean.mp4",
            fallback_plan=raw_fallback,
            fallback_reason=None,
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=False,
        )

    if _requests_local_matte(raw_asset):
        clean_video = pub / "clean.mp4"
        window = _extract_matte_window(raw_asset, beat)
        if not materialize:
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=TIER_LOCAL_MATTE,
                provider="local_matte",
                license_note=raw_license or "Local subject matte cutout (dry-run).",
                status=STATUS_UNRESOLVED,
                public_path=None,
                source_path="clean.mp4" if clean_video.is_file() else None,
                fallback_plan=raw_fallback
                or "Run `videoedit studio assets <video>` (without --dry-run) to generate the local alpha matte cutout.",
                fallback_reason="dry_run_not_materialized",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=False,
            )
        if not clean_video.is_file() or cache_dir is None or window is None:
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=TIER_LOCAL_MATTE,
                provider="local_matte",
                license_note=raw_license or "Local subject matte cutout.",
                status=STATUS_UNRESOLVED,
                public_path=None,
                source_path="clean.mp4" if clean_video.is_file() else None,
                fallback_plan=raw_fallback
                or "Ensure workspace/public/clean.mp4, beat timing, and cache_dir exist to generate the local matte cutout, or provide a user matte.",
                fallback_reason="missing_matte_inputs",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=bool(required or forbids_generic),
            )
        start_s, end_s = window
        try:
            matte_res = tools_mod.make_matte(
                ws,
                clean_video,
                Path(cache_dir),
                start=start_s,
                end=end_s,
                name=safe_id,
            )
        except (StudioUnavailable, ValueError, OSError, RuntimeError) as exc:
            err_msg = redact_secrets(str(exc))
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=TIER_LOCAL_MATTE,
                provider="local_matte",
                license_note=raw_license or "Local subject matte cutout.",
                status=STATUS_UNRESOLVED,
                public_path=None,
                source_path="clean.mp4",
                fallback_plan=raw_fallback
                or f"Local subject matte unavailable ({err_msg}). Install subject extras or supply a pre-keyed user asset.",
                fallback_reason="matte_unavailable",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=bool(required or forbids_generic),
            )
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_LOCAL_MATTE,
            provider="local_matte",
            license_note=raw_license or f"Locally generated subject matte cutout ({start_s:.2f}s-{end_s:.2f}s).",
            status=STATUS_SOURCED,
            public_path=matte_res.public_name,
            source_path="clean.mp4",
            fallback_plan=raw_fallback,
            fallback_reason=None,
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=False,
        )

    # ── TIER 7 early route for explicitly external/manual providers ─────────────────────────
    if _is_explicit_external_manual(raw_asset):
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_EXTERNAL_MANUAL,
            provider="external_manual",
            license_note=raw_license or "External manual asset; verify license before staging.",
            status=STATUS_UNRESOLVED,
            public_path=None,
            source_path=None,
            fallback_plan=raw_fallback
            or f"Source '{name}' manually via external provider ({candidate_source}), place it under workspace/public/assets/, and re-run `videoedit studio assets <video>`.",
            fallback_reason="manual_external_required",
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=bool(required or rich_visual or forbids_generic),
        )

    # ── TIER 5: remotion_vector (with strict anti-silent-degradation guard) ─────────────────
    explicit_gemini = _is_explicit_gemini(raw_asset)
    wants_vector = _targets_remotion_vector(raw_asset)
    cand_is_generic = bool(_GENERIC_SHORTCUT_RE.search(candidate_source))
    degradation_blocked = False

    if not explicit_gemini and wants_vector:
        blocked_as_rich = rich_visual
        blocked_as_generic_shortcut = cand_is_generic and (required or forbids_generic)
        blocked_by_beat_rule = _beat_explicitly_forbids_vector(beat) and required
        if blocked_as_rich or blocked_as_generic_shortcut or blocked_by_beat_rule:
            degradation_blocked = True
        else:
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=TIER_REMOTION_VECTOR,
                provider="remotion",
                license_note=raw_license or "Procedural Remotion SVG/Canvas graphic authored in workspace TSX.",
                status=STATUS_SOURCED,
                public_path=None,
                source_path=None,
                fallback_plan=raw_fallback,
                fallback_reason=None,
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=False,
            )

    # Any required rich visual or beat forbidding generic shapes that did not resolve locally
    # must explicitly mark that silent degradation to generic shapes was blocked.
    if rich_visual or (required and (forbids_generic or not wants_vector)) or cand_is_generic:
        degradation_blocked = True

    # ── TIER 6: gemini_generated (human-gated, optional, graceful degradation) ──────────────
    if not allow_gemini:
        declared_fb = _try_declared_local_fallback(
            raw_asset,
            ws=ws,
            user_assets_dir=user_assets_dir,
            safe_id=safe_id,
            materialize=materialize,
        )
        if declared_fb is not None:
            fb_tier, fb_provider, fb_pub, fb_src = declared_fb
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=fb_tier,
                provider=fb_provider,
                license_note=raw_license or "Explicit local fallback asset (Gemini disabled).",
                status=STATUS_SOURCED,
                public_path=fb_pub,
                source_path=fb_src,
                fallback_plan=raw_fallback or "Used explicitly declared local fallback because Gemini is disabled.",
                fallback_reason="gemini_disabled",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=False,
            )
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_GEMINI_GENERATED if explicit_gemini else None,
            provider="gemini" if explicit_gemini else None,
            license_note=raw_license or "",
            status=STATUS_UNRESOLVED,
            public_path=None,
            source_path=None,
            fallback_plan=raw_fallback
            or f"Gemini image generation is disabled. Supply '{name}' as a user/brand asset in workspace/public/assets/ or re-run with Gemini enabled and user approval.",
            fallback_reason="gemini_disabled",
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=degradation_blocked,
        )

    if not gemini_client.is_available():
        reason = "missing_api_key" if not config_mod.get_gemini_key() else "gemini_unavailable"
        declared_fb = _try_declared_local_fallback(
            raw_asset,
            ws=ws,
            user_assets_dir=user_assets_dir,
            safe_id=safe_id,
            materialize=materialize,
        )
        if declared_fb is not None:
            fb_tier, fb_provider, fb_pub, fb_src = declared_fb
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=fb_tier,
                provider=fb_provider,
                license_note=raw_license or f"Explicit local fallback asset ({reason}).",
                status=STATUS_SOURCED,
                public_path=fb_pub,
                source_path=fb_src,
                fallback_plan=raw_fallback or f"Used explicitly declared local fallback ({reason}).",
                fallback_reason=reason,
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=False,
            )
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_GEMINI_GENERATED if explicit_gemini else None,
            provider="gemini" if explicit_gemini else None,
            license_note=raw_license or "",
            status=STATUS_UNRESOLVED,
            public_path=None,
            source_path=None,
            fallback_plan=raw_fallback
            or f"Gemini is unavailable ({reason}). Supply '{name}' under workspace/public/assets/ or configure GEMINI_API_KEY and approve cloud generation.",
            fallback_reason=reason,
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=degradation_blocked,
        )

    # Human approval provenance gate (D09): NEVER call generate_image without user approval!
    approval_reader = getattr(review_mod, "asset_generation_approval", None)
    provenance = approval_reader(cdir, asset_id) if callable(approval_reader) else None
    if not _is_valid_approval_provenance(provenance):
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_GEMINI_GENERATED,
            provider="gemini",
            license_note=raw_license or "Pending human approval for Gemini image generation.",
            status=STATUS_PENDING_APPROVAL,
            public_path=None,
            source_path=None,
            fallback_plan=raw_fallback
            or (
                f"Present the asset prompt (`videoedit review asset present <video> {asset_id}`), "
                f"stop and wait for user approval, then record it via "
                f"`videoedit review asset approve <video> {asset_id} --user-quote \"...\"` "
                "(or provide a local asset in workspace/public/assets/)."
            ),
            fallback_reason="missing_human_approval",
            approval_provenance=None,
            visually_inspected=False,
            silent_degradation_blocked=degradation_blocked,
        )

    if not materialize:
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_GEMINI_GENERATED,
            provider="gemini",
            license_note=raw_license or f"Approved for Gemini ({gemini_model}); dry-run did not materialize.",
            status=STATUS_PENDING_APPROVAL,
            public_path=None,
            source_path=None,
            fallback_plan=raw_fallback
            or "User approval recorded; run `videoedit studio assets <video>` (without --dry-run) to generate the image.",
            fallback_reason="dry_run_not_materialized",
            approval_provenance=copy.deepcopy(provenance),
            visually_inspected=False,
            silent_degradation_blocked=degradation_blocked,
        )

    # Both available AND human-approved AND materialize=True -> invoke Gemini image generation.
    out_path = pub / "assets" / "generated" / f"{safe_id}.png"
    prompt = _build_gemini_prompt(raw_asset, beat, crop_aspect_resolution=crop_aspect_resolution)
    try:
        generated_path = gemini_client.generate_image(
            prompt=prompt,
            output_path=out_path,
            model=gemini_model,
        )
    except gemini_client.GeminiUnavailable as exc:
        safe_err = redact_secrets(str(exc))
        declared_fb = _try_declared_local_fallback(
            raw_asset,
            ws=ws,
            user_assets_dir=user_assets_dir,
            safe_id=safe_id,
            materialize=materialize,
        )
        if declared_fb is not None:
            fb_tier, fb_provider, fb_pub, fb_src = declared_fb
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=fb_tier,
                provider=fb_provider,
                license_note=raw_license or "Explicit local fallback asset (Gemini unavailable).",
                status=STATUS_SOURCED,
                public_path=fb_pub,
                source_path=fb_src,
                fallback_plan=raw_fallback or f"Used declared local fallback after GeminiUnavailable: {safe_err}",
                fallback_reason="gemini_unavailable",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=False,
            )
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_GEMINI_GENERATED,
            provider="gemini",
            license_note=raw_license or "",
            status=STATUS_UNRESOLVED,
            public_path=None,
            source_path=None,
            fallback_plan=raw_fallback
            or f"Gemini image generation unavailable ({safe_err}). Supply '{name}' locally under workspace/public/assets/ or retry.",
            fallback_reason="gemini_unavailable",
            approval_provenance=copy.deepcopy(provenance),
            visually_inspected=False,
            silent_degradation_blocked=degradation_blocked,
        )
    except (gemini_client.GeminiRequestError, OSError) as exc:
        safe_err = redact_secrets(str(exc))
        declared_fb = _try_declared_local_fallback(
            raw_asset,
            ws=ws,
            user_assets_dir=user_assets_dir,
            safe_id=safe_id,
            materialize=materialize,
        )
        if declared_fb is not None:
            fb_tier, fb_provider, fb_pub, fb_src = declared_fb
            return _make_entry(
                asset_id=asset_id,
                beat_id=beat_id,
                name=name,
                required=required,
                visual_usage=visual_usage,
                crop_aspect_resolution=crop_aspect_resolution,
                candidate_source=candidate_source,
                selected_tier=fb_tier,
                provider=fb_provider,
                license_note=raw_license or "Explicit local fallback asset (Gemini request error).",
                status=STATUS_SOURCED,
                public_path=fb_pub,
                source_path=fb_src,
                fallback_plan=raw_fallback or f"Used declared local fallback after Gemini error: {safe_err}",
                fallback_reason="gemini_request_error",
                approval_provenance=None,
                visually_inspected=False,
                silent_degradation_blocked=False,
            )
        return _make_entry(
            asset_id=asset_id,
            beat_id=beat_id,
            name=name,
            required=required,
            visual_usage=visual_usage,
            crop_aspect_resolution=crop_aspect_resolution,
            candidate_source=candidate_source,
            selected_tier=TIER_GEMINI_GENERATED,
            provider="gemini",
            license_note=raw_license or "",
            status=STATUS_UNRESOLVED,
            public_path=None,
            source_path=None,
            fallback_plan=raw_fallback
            or f"Gemini image generation failed ({safe_err}). Supply '{name}' locally under workspace/public/assets/ or retry.",
            fallback_reason="gemini_request_error",
            approval_provenance=copy.deepcopy(provenance),
            visually_inspected=False,
            silent_degradation_blocked=degradation_blocked,
        )

    final_path = Path(generated_path) if generated_path is not None else out_path
    try:
        pub_rel = final_path.resolve().relative_to(pub.resolve()).as_posix()
        if _looks_like_absolute_path(pub_rel) or _has_parent_traversal(pub_rel):
            pub_rel = f"assets/generated/{safe_id}.png"
    except ValueError:
        pub_rel = f"assets/generated/{safe_id}.png"

    return _make_entry(
        asset_id=asset_id,
        beat_id=beat_id,
        name=name,
        required=required,
        visual_usage=visual_usage,
        crop_aspect_resolution=crop_aspect_resolution,
        candidate_source=candidate_source,
        selected_tier=TIER_GEMINI_GENERATED,
        provider="gemini",
        license_note=raw_license or f"Generated via Gemini ({gemini_model}) with explicit user approval.",
        status=STATUS_GENERATED,
        public_path=pub_rel,
        source_path=None,
        fallback_plan=raw_fallback,
        fallback_reason=None,
        approval_provenance=copy.deepcopy(provenance),
        visually_inspected=False,
        silent_degradation_blocked=False,
    )


# --- manifest-level routing -----------------------------------------------------------------


def _default_workspace_resolution(ws: Path) -> str:
    meta_path = ws / "public" / "meta.json"
    if not meta_path.is_file():
        return ""
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if isinstance(meta, dict):
        w = meta.get("width")
        h = meta.get("height")
        if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
            return f"{w}x{h}"
    return ""


def _resolve_brief_sha256(cdir: Path, brief_doc: dict[str, Any] | None) -> str | None:
    pb_path = pb_mod.production_brief_json_path(cdir)
    if brief_doc is None:
        return None
    if pb_path.is_file():
        try:
            on_disk = json.loads(pb_path.read_text(encoding="utf-8"))
            if on_disk == brief_doc:
                return _compute_file_sha256(pb_path)
        except (OSError, ValueError):
            pass
    canonical = json.dumps(brief_doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _can_reuse_existing(
    existing: dict[str, Any],
    *,
    ws: Path,
    raw_asset: dict[str, Any],
) -> bool:
    status = existing.get("status")
    if status not in (STATUS_SOURCED, STATUS_GENERATED):
        return False
    raw_cand = str(raw_asset.get("candidate_source") or "").strip()
    expected_cand = Path(raw_cand).name if _looks_like_absolute_path(raw_cand) else raw_cand
    if str(existing.get("candidate_source") or "") != expected_cand:
        return False
    if str(existing.get("name") or "") != str(raw_asset.get("name") or "").strip():
        return False
    pub_path = existing.get("public_path")
    if isinstance(pub_path, str) and pub_path.strip():
        if _looks_like_absolute_path(pub_path) or _has_parent_traversal(pub_path):
            return False
        if not (ws / "public" / pub_path).is_file():
            return False
    elif existing.get("selected_tier") != TIER_REMOTION_VECTOR:
        return False
    return not (
        status == STATUS_GENERATED
        and existing.get("selected_tier") == TIER_GEMINI_GENERATED
        and not _is_valid_approval_provenance(existing.get("approval_provenance"))
    )


def route_assets(
    creative_dir: Path,
    *,
    production_brief: dict[str, Any] | None = None,
    user_assets_dir: Path | None = None,
    cache_dir: Path | None = None,
    allow_gemini: bool = True,
    materialize: bool = True,
    gemini_model: str = "gemini-2.5-flash-image",
    overwrite: bool = False,
) -> dict[str, Any]:
    """Route every asset declared in `production_brief` across the 7-tier priority ladder
    and persist `edit/creative/asset_manifest.json`."""
    cdir = Path(creative_dir)
    if allow_gemini:
        load_repo_env_fallback(cdir)
    ws = cdir / "workspace"
    brief_doc = production_brief if production_brief is not None else pb_mod.load_production_brief(cdir)
    brief_sha = _resolve_brief_sha256(cdir, brief_doc)
    default_res = _default_workspace_resolution(ws)

    existing_doc = load_asset_manifest(cdir)
    existing_by_id: dict[str, dict[str, Any]] = {}
    created_at = _utc_now_iso()
    if isinstance(existing_doc, dict):
        prev_created = existing_doc.get("created_at")
        if isinstance(prev_created, str) and prev_created.strip():
            created_at = prev_created
        if not overwrite and isinstance(existing_doc.get("assets"), list):
            for item in existing_doc["assets"]:
                if isinstance(item, dict) and isinstance(item.get("asset_id"), str):
                    existing_by_id[item["asset_id"]] = item

    routed_assets: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    beats = brief_doc.get("beats") if isinstance(brief_doc, dict) else []
    if isinstance(beats, list):
        for bidx, beat in enumerate(beats, start=1):
            if not isinstance(beat, dict):
                continue
            beat_id = str(beat.get("beat_id") or f"beat-{bidx:02d}").strip() or f"beat-{bidx:02d}"
            beat_assets = beat.get("assets")
            if not isinstance(beat_assets, list):
                continue
            for aidx, raw_asset in enumerate(beat_assets, start=1):
                if not isinstance(raw_asset, dict):
                    continue
                raw_name = str(raw_asset.get("name") or f"asset-{aidx:02d}").strip() or f"asset-{aidx:02d}"
                explicit_id = raw_asset.get("asset_id")
                base_id = (
                    explicit_id.strip()
                    if isinstance(explicit_id, str) and explicit_id.strip()
                    else make_asset_id(beat_id, raw_name)
                )
                asset_id = base_id
                suffix = 2
                while asset_id in seen_ids:
                    asset_id = f"{base_id}-{suffix}"
                    suffix += 1
                seen_ids.add(asset_id)

                prev = existing_by_id.get(asset_id)
                if prev is not None and _can_reuse_existing(prev, ws=ws, raw_asset=raw_asset):
                    reused = copy.deepcopy(prev)
                    reused["required"] = bool(raw_asset.get("required", reused.get("required", False)))
                    if raw_asset.get("visual_usage") or raw_asset.get("usage"):
                        reused["visual_usage"] = str(
                            raw_asset.get("visual_usage") or raw_asset.get("usage")
                        ).strip()
                    routed_assets.append(reused)
                    continue

                entry = _route_single_asset(
                    cdir,
                    ws,
                    beat,
                    raw_asset,
                    asset_id=asset_id,
                    default_resolution=default_res,
                    user_assets_dir=user_assets_dir,
                    cache_dir=cache_dir,
                    allow_gemini=allow_gemini,
                    materialize=materialize,
                    gemini_model=gemini_model,
                )
                if (
                    prev is not None
                    and prev.get("visually_inspected") is True
                    and prev.get("public_path") == entry.get("public_path")
                    and prev.get("selected_tier") == entry.get("selected_tier")
                    and entry.get("status") in (STATUS_SOURCED, STATUS_GENERATED)
                ):
                    entry["visually_inspected"] = True
                routed_assets.append(entry)

    manifest_doc: dict[str, Any] = {
        "version": SCHEMA_VERSION,
        "created_at": created_at,
        "updated_at": _utc_now_iso(),
        "production_brief_sha256": brief_sha,
        "assets": routed_assets,
    }
    save_asset_manifest(cdir, manifest_doc)
    return _redact_deep(manifest_doc)


# --- structural & safety validator ----------------------------------------------------------


def _find_secret_fields(obj: Any, prefix: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, str):
        if redact_secrets(obj) != obj:
            hits.append(prefix or "value")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_find_secret_fields(item, f"{prefix}[{idx}]"))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            sub = f"{prefix}.{k}" if prefix else str(k)
            hits.extend(_find_secret_fields(v, sub))
    return hits


def validate_asset_manifest(
    doc: dict[str, Any] | None,
    *,
    workspace: Path | None = None,
    production_brief: dict[str, Any] | None = None,
) -> list[ValidationIssue]:
    """Validate `asset_manifest.json` schema, path hygiene, secret safety, human approval
    provenance, required-asset readiness, and workspace file existence."""
    issues: list[ValidationIssue] = []
    if not isinstance(doc, dict):
        issues.append(
            ValidationIssue(
                "error",
                "invalid-document",
                "asset_manifest.json is missing or not a JSON object",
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

    for ts_key in ("created_at", "updated_at"):
        val = doc.get(ts_key)
        if not isinstance(val, str) or not val.strip():
            issues.append(
                ValidationIssue(
                    "error",
                    f"invalid-{ts_key.replace('_', '-')}",
                    f"top-level '{ts_key}' must be a non-empty string",
                )
            )

    pb_sha = doc.get("production_brief_sha256")
    if pb_sha is not None and not isinstance(pb_sha, str):
        issues.append(
            ValidationIssue(
                "error",
                "invalid-brief-sha256",
                "top-level 'production_brief_sha256' must be a string or null",
            )
        )

    for key, val in doc.items():
        if key == "assets":
            continue
        if isinstance(val, str) and redact_secrets(val) != val:
            issues.append(
                ValidationIssue(
                    "error",
                    "secret-leak",
                    f"top-level field '{key}' contains an unredacted secret token",
                )
            )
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
                    f"top-level field '{key}' must not persist an absolute path",
                )
            )

    assets = doc.get("assets")
    if not isinstance(assets, list):
        issues.append(
            ValidationIssue(
                "error",
                "invalid-assets",
                "'assets' must be a list",
            )
        )
        return issues

    ws_pub = Path(workspace) / "public" if workspace is not None else None
    seen_ids: set[str] = set()
    seen_beat_names: set[tuple[str, str]] = set()

    for idx, entry in enumerate(assets):
        if not isinstance(entry, dict):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-asset-entry",
                    f"assets[{idx}] must be an object",
                )
            )
            continue

        raw_aid = entry.get("asset_id")
        if isinstance(raw_aid, str) and raw_aid.strip():
            aid = raw_aid.strip()
            if aid in seen_ids:
                issues.append(
                    ValidationIssue(
                        "error",
                        "duplicate-asset-id",
                        f"duplicate asset_id '{aid}'",
                    )
                )
            seen_ids.add(aid)
        else:
            aid = f"assets[{idx}]"
            issues.append(
                ValidationIssue(
                    "error",
                    "missing-asset-id",
                    f"{aid}: 'asset_id' must be a non-empty string",
                )
            )

        for req_key in REQUIRED_ASSET_FIELDS:
            if req_key not in entry:
                issues.append(
                    ValidationIssue(
                        "error",
                        "missing-asset-field",
                        f"{aid}: missing required field '{req_key}'",
                    )
                )

        beat_id = entry.get("beat_id")
        name = entry.get("name")
        if "beat_id" in entry and (not isinstance(beat_id, str) or not beat_id.strip()):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-asset-field",
                    f"{aid}: 'beat_id' must be a non-empty string",
                )
            )
        if "name" in entry and (not isinstance(name, str) or not name.strip()):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-asset-field",
                    f"{aid}: 'name' must be a non-empty string",
                )
            )
        if isinstance(beat_id, str) and isinstance(name, str):
            seen_beat_names.add((beat_id.strip(), name.strip()))

        for bool_key in ("required", "visually_inspected", "silent_degradation_blocked"):
            if bool_key in entry and not isinstance(entry[bool_key], bool):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-asset-field",
                        f"{aid}: '{bool_key}' must be a boolean",
                    )
                )

        for str_key in (
            "visual_usage",
            "crop_aspect_resolution",
            "candidate_source",
            "license_note",
            "fallback_plan",
        ):
            if str_key in entry and not isinstance(entry[str_key], str):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-asset-field",
                        f"{aid}: '{str_key}' must be a string",
                    )
                )

        for opt_str_key in ("provider", "fallback_reason"):
            if opt_str_key in entry and entry[opt_str_key] is not None and not isinstance(entry[opt_str_key], str):
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-asset-field",
                        f"{aid}: '{opt_str_key}' must be a string or null",
                    )
                )

        selected_tier = entry.get("selected_tier")
        if selected_tier is not None and selected_tier not in TIER_ORDER:
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-tier",
                    f"{aid}: 'selected_tier' must be null or one of {TIER_ORDER}, got {selected_tier!r}",
                )
            )

        status = entry.get("status")
        if status not in VALID_STATUSES:
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-status",
                    f"{aid}: 'status' must be one of {VALID_STATUSES}, got {status!r}",
                )
            )

        # Path hygiene checks
        pub_path = entry.get("public_path")
        pub_path_safe = True
        if pub_path is not None:
            if not isinstance(pub_path, str) or not pub_path.strip():
                pub_path_safe = False
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-public-path",
                        f"{aid}: 'public_path' must be a non-empty relative string or null",
                    )
                )
            elif _looks_like_absolute_path(pub_path):
                pub_path_safe = False
                issues.append(
                    ValidationIssue(
                        "error",
                        "absolute-path",
                        f"{aid}: 'public_path' must not be an absolute path: '{pub_path}'",
                    )
                )
            elif _has_parent_traversal(pub_path):
                pub_path_safe = False
                issues.append(
                    ValidationIssue(
                        "error",
                        "unsafe-public-path",
                        f"{aid}: 'public_path' must not traverse outside workspace/public/: '{pub_path}'",
                    )
                )

        src_path = entry.get("source_path")
        if src_path is not None:
            if not isinstance(src_path, str) or not src_path.strip():
                issues.append(
                    ValidationIssue(
                        "error",
                        "invalid-source-path",
                        f"{aid}: 'source_path' must be a non-empty relative string or null",
                    )
                )
            elif _looks_like_absolute_path(src_path):
                issues.append(
                    ValidationIssue(
                        "error",
                        "absolute-path",
                        f"{aid}: 'source_path' must not be an absolute path: '{src_path}'",
                    )
                )

        cand_src = entry.get("candidate_source")
        if isinstance(cand_src, str) and _looks_like_absolute_path(cand_src):
            issues.append(
                ValidationIssue(
                    "error",
                    "absolute-path",
                    f"{aid}: 'candidate_source' must not contain an absolute path",
                )
            )

        # Secret leak detection
        for secret_field in _find_secret_fields(entry):
            issues.append(
                ValidationIssue(
                    "error",
                    "secret-leak",
                    f"{aid}: field '{secret_field}' contains an unredacted secret token",
                )
            )

        # Approval provenance validation (D09)
        prov = entry.get("approval_provenance")
        if prov is not None and not isinstance(prov, dict):
            issues.append(
                ValidationIssue(
                    "error",
                    "invalid-approval-provenance",
                    f"{aid}: 'approval_provenance' must be an object or null",
                )
            )
        if (
            status == STATUS_GENERATED
            and selected_tier == TIER_GEMINI_GENERATED
            and not _is_valid_approval_provenance(prov)
        ):
            issues.append(
                ValidationIssue(
                    "error",
                    "missing-approval-provenance",
                    f"{aid}: generated Gemini asset requires valid human approval_provenance "
                    "(actor == 'user' and non-empty quote)",
                )
            )

        # Required asset readiness warnings
        is_required = entry.get("required") is True
        if is_required and status == STATUS_UNRESOLVED:
            fb_reason = entry.get("fallback_reason") or "unresolved"
            issues.append(
                ValidationIssue(
                    "warning",
                    "required-asset-unresolved",
                    f"{aid}: required asset '{name}' is unresolved ({fb_reason})",
                )
            )
        elif is_required and status == STATUS_PENDING_APPROVAL:
            issues.append(
                ValidationIssue(
                    "warning",
                    "required-asset-pending-approval",
                    f"{aid}: required asset '{name}' is pending human approval before cloud generation",
                )
            )

        # Workspace file existence checks for sourced/generated entries
        if ws_pub is not None and status in (STATUS_SOURCED, STATUS_GENERATED):
            if isinstance(pub_path, str) and pub_path.strip() and pub_path_safe:
                if not (ws_pub / pub_path).is_file():
                    issues.append(
                        ValidationIssue(
                            "error",
                            "missing-public-asset",
                            f"{aid}: public_path '{pub_path}' does not exist under workspace/public/",
                        )
                    )
            elif pub_path is None and status == STATUS_GENERATED:
                issues.append(
                    ValidationIssue(
                        "error",
                        "missing-public-asset",
                        f"{aid}: generated asset must set a valid 'public_path' under workspace/public/",
                    )
                )

    # Production brief coverage cross-check
    if isinstance(production_brief, dict) and isinstance(production_brief.get("beats"), list):
        for bidx, beat in enumerate(production_brief["beats"], start=1):
            if not isinstance(beat, dict) or not isinstance(beat.get("assets"), list):
                continue
            bid = str(beat.get("beat_id") or f"beat-{bidx:02d}").strip() or f"beat-{bidx:02d}"
            for aidx, raw_asset in enumerate(beat["assets"], start=1):
                if not isinstance(raw_asset, dict):
                    continue
                aname = str(raw_asset.get("name") or f"asset-{aidx:02d}").strip() or f"asset-{aidx:02d}"
                exp_id = (
                    raw_asset["asset_id"].strip()
                    if isinstance(raw_asset.get("asset_id"), str) and raw_asset["asset_id"].strip()
                    else make_asset_id(bid, aname)
                )
                if exp_id not in seen_ids and (bid, aname) not in seen_beat_names:
                    issues.append(
                        ValidationIssue(
                            "warning",
                            "missing-brief-asset",
                            f"{exp_id}: asset '{aname}' declared in beat '{bid}' is missing from asset_manifest.json",
                        )
                    )

    return issues


__all__ = [
    "ASSET_MANIFEST_FILENAME",
    "REQUIRED_ASSET_FIELDS",
    "SCHEMA_VERSION",
    "STATUS_GENERATED",
    "STATUS_PENDING_APPROVAL",
    "STATUS_SOURCED",
    "STATUS_UNRESOLVED",
    "TIER_BRAND_ASSET",
    "TIER_EXTERNAL_MANUAL",
    "TIER_GEMINI_GENERATED",
    "TIER_LOCAL_MATTE",
    "TIER_ORDER",
    "TIER_REMOTION_VECTOR",
    "TIER_SOURCE_FRAME",
    "TIER_USER_ASSET",
    "VALID_STATUSES",
    "ValidationIssue",
    "ai_enrichment_status",
    "asset_manifest_path",
    "load_asset_manifest",
    "load_repo_env_fallback",
    "make_asset_id",
    "mark_visually_inspected",
    "redact_secrets",
    "route_assets",
    "save_asset_manifest",
    "validate_asset_manifest",
]
