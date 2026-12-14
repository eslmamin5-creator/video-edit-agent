"""Builds (or refreshes) the direct-Remotion creative workspace under `<video dir>/edit/creative/`.

    edit/creative/
      brief.md               written by the model (never overwritten here)
      production_brief.md    mandatory beat-level production brief (compiled from brief.md before TSX)
      production_brief.json  structured companion to production_brief.md (for lint / asset routing)
      reference_analysis.json  durable structured reference analysis (written by `studio refs` / model)
      reference_analysis.md    readable summary of reference_analysis.json
      moments.json           the model's thin registry (never overwritten here)
      request.txt            the user's request, verbatim
      manifest.json          what was staged and which creative-motion version wrote it (no absolute paths)
      workspace/
        INSTRUCTIONS.md      the handoff: inventory, user request, how to use the tools
        guidance/*.md        product-owned creative guidance (copied from the package)
        package.json, tsconfig.json, src/   a normal Remotion project; `src/` is the model's after first write
        public/clean.mp4, meta.json, transcript.json, brand/, refs/   staged inputs (refreshed each init)
        refs/                full reference videos (outside `public/` so they are not bundled into renders)

The clean video is the timeline truth; the transcript is remapped onto it. Originals are never touched.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from video_edit_agent import creative_motion as cm
from video_edit_agent.advanced.refs import (
    FONT_EXTS,
    IMAGE_EXTS,
    LOGO_EXTS,
    RefsInventory,
)
from video_edit_agent.core.env_file import resolve_secret
from video_edit_agent.core.media import probe
from video_edit_agent.core.schemas import EDL, Transcript
from video_edit_agent.creative_motion import frames as frames_mod
from video_edit_agent.sound.registry import load_registry, load_registry_dir

CREATIVE_DIRNAME = "creative"
REMOTION_CONTRACT_DIRNAME = "remotion_contract"
REMOTION_CONTRACT_FILES = (
    "motion_grammar.md",
    "compositing_and_mattes.md",
    "arabic_rtl_and_typography.md",
    "audio_and_sync.md",
    "workspace_and_runtime.md",
)
_MAX_BRAND_FILE_BYTES = 50 * 1024 * 1024
AUDIO_EXTS = frozenset({".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"})
PROJECT_AUDIO_SUBDIRS = frozenset({
    "sfx",
    "audio",
    "sound effect",
    "sound effects",
    "sound_effects",
    "music",
    "bgm",
})
CORE_AUDIO_CATEGORIES: tuple[str, ...] = (
    "whoosh_transition",
    "ui_click_pop",
    "sub_bass_impact",
    "bg_music",
)
_AUDIO_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "sub_bass_impact",
        ("sub", "bass", "boom", "impact", "hit", "slam", "thud", "drop", "punch", "stinger", "cinematic"),
    ),
    (
        "bg_music",
        ("music", "bgm", "bed", "ambient", "ambience", "loop", "track", "soundtrack", "score", "lofi", "synth", "pad", "drone"),
    ),
    (
        "whoosh_transition",
        ("whoosh", "swoosh", "swish", "transition", "slide", "sweep", "whip", "zoom", "riser", "pass"),
    ),
    (
        "ui_click_pop",
        ("click", "pop", "button", "tap", "ui", "ding", "ting", "chime", "bell", "beep", "appear", "notif", "type", "key", "tick", "snap", "correct", "wrong"),
    ),
)
_SKIP_AUDIO_SCAN_DIRS = frozenset({"edit", "output", "renders", "cache"})
USER_SFX_DIR_ENV = "VIDEOEDIT_USER_SFX_DIR"
USER_FONTS_DIR_ENV = "VIDEOEDIT_USER_FONTS_DIR"

PREFERRED_USER_SFX_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("swoosh", "swoosh"),
    ("icon button", "icon_button"),
    ("tech appear", "tech_appear"),
    ("zoom", "zoom"),
    ("ting correct", "ting_correct"),
    ("wrong answer", "wrong_answer"),
    ("paper slide", "paper_slide"),
    ("digital next page transition", "digital_next_page_transition"),
)

GOOGLE_FONTS_OFL_CATALOG: dict[str, tuple[tuple[str, str], ...]] = {
    "lalezar": (
        (
            "Lalezar-Regular.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/lalezar/Lalezar-Regular.ttf",
        ),
    ),
    "ibm plex sans arabic": (
        (
            "IBMPlexSansArabic-Regular.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexsansarabic/IBMPlexSansArabic-Regular.ttf",
        ),
        (
            "IBMPlexSansArabic-Medium.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexsansarabic/IBMPlexSansArabic-Medium.ttf",
        ),
        (
            "IBMPlexSansArabic-Bold.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexsansarabic/IBMPlexSansArabic-Bold.ttf",
        ),
    ),
    "cairo": (
        (
            "Cairo-Variable.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/cairo/Cairo%5Bslnt%2Cwght%5D.ttf",
        ),
    ),
    "tajawal": (
        (
            "Tajawal-Regular.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/tajawal/Tajawal-Regular.ttf",
        ),
        (
            "Tajawal-Medium.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/tajawal/Tajawal-Medium.ttf",
        ),
        (
            "Tajawal-Bold.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/tajawal/Tajawal-Bold.ttf",
        ),
    ),
    "almarai": (
        (
            "Almarai-Regular.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/almarai/Almarai-Regular.ttf",
        ),
        (
            "Almarai-Bold.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/almarai/Almarai-Bold.ttf",
        ),
    ),
    "noto sans arabic": (
        (
            "NotoSansArabic-Variable.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/notosansarabic/NotoSansArabic%5Bwght%5D.ttf",
        ),
    ),
    "noto kufi arabic": (
        (
            "NotoKufiArabic-Variable.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/notokufiarabic/NotoKufiArabic%5Bwght%5D.ttf",
        ),
    ),
    "alexandria": (
        (
            "Alexandria-Variable.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/alexandria/Alexandria%5Bwght%5D.ttf",
        ),
    ),
    "changa": (
        (
            "Changa-Variable.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/changa/Changa%5Bwght%5D.ttf",
        ),
    ),
    "readex pro": (
        (
            "ReadexPro-Variable.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/readexpro/ReadexPro%5BHEXP%2Cwght%5D.ttf",
        ),
    ),
    "rubik": (
        (
            "Rubik-Variable.ttf",
            "https://raw.githubusercontent.com/google/fonts/main/ofl/rubik/Rubik%5Bwght%5D.ttf",
        ),
    ),
}

_GENERIC_FONT_SUBDIRS = frozenset({
    "fonts",
    "font",
    "static",
    "variable",
    "ttf",
    "otf",
    "woff",
    "woff2",
    "regular",
    "bold",
    "medium",
    "light",
    "semibold",
    "extrabold",
    "black",
    "italic",
    "arabic",
})


def creative_dir(edit_dir: Path) -> Path:
    return Path(edit_dir) / CREATIVE_DIRNAME


def workspace_dir(edit_dir: Path) -> Path:
    return creative_dir(edit_dir) / "workspace"


def manifest_path(edit_dir: Path) -> Path:
    return creative_dir(edit_dir) / "manifest.json"


def load_manifest(edit_dir: Path) -> dict | None:
    p = manifest_path(edit_dir)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_sha(path: Path) -> str:
    return file_sha256(path)[:16]


def _execution_contract_relpaths() -> tuple[str, ...]:
    return (
        "02_remotion.md",
        *(f"{REMOTION_CONTRACT_DIRNAME}/{name}" for name in REMOTION_CONTRACT_FILES),
    )


def expected_execution_contract_hashes() -> dict[str, str]:
    """Full sha256 hashes for the shipped Remotion execution contract files under `guidance/`."""
    gdir = cm.guidance_dir()
    out: dict[str, str] = {}
    for rel in _execution_contract_relpaths():
        p = gdir / rel
        if p.is_file():
            out[rel] = file_sha256(p)
    return out


def _place(src: Path, dst: Path) -> None:
    """Hard-link when possible (no duplicate disk use), otherwise copy. Skips an identical existing file."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            if dst.stat().st_size == src.stat().st_size and file_sha(dst) == file_sha(src):
                return
        except OSError:
            pass
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _safe_name(name: str) -> str:
    stem = re.sub(r"[^\w\-. ]+", "_", name, flags=re.UNICODE).strip(" ._") or "file"
    return stem[:60]


# --- transcript on the clean timeline --------------------------------------------------------------------------


def _owner_clip(start: float, end: float, clips: list) -> int | None:
    """Index of the retained range a source-time word belongs to, or None when it lies wholly in a cut.

    A word survives when ANY part of it is inside a retained range, so a word that straddles an edit boundary is
    never dropped. It is given to exactly ONE range (the one holding most of it; the earlier on a tie), so it is
    never duplicated across two adjacent ranges either. A zero-length word belongs to the range containing its
    instant, the boundary instant going to the range that starts there."""
    if end <= start:
        for i, c in enumerate(clips):
            if c.source_in <= start < c.source_out:
                return i
        return None
    best, best_overlap = None, 0.0
    for i, c in enumerate(clips):
        overlap = min(end, c.source_out) - max(start, c.source_in)
        if overlap > best_overlap + 1e-9:
            best, best_overlap = i, overlap
    return best


def clean_timeline_transcript(transcript: Transcript, edl: EDL) -> dict:
    """The words the speaker said, retimed onto the clean (cut) video. Wording is never changed: each word is
    copied verbatim and is kept whole or dropped whole. A word is kept when any part of it lies inside a retained
    range (it is then clamped to that range's edges on the clean timeline) and belongs to exactly one range."""
    segs_out: list[dict] = []
    clips = sorted(edl.clips, key=lambda c: c.timeline_in)
    owner: dict[tuple[int, int], int | None] = {}
    for si, seg in enumerate(transcript.segments):
        for wi, w in enumerate(seg.words or []):
            owner[(si, wi)] = _owner_clip(w.start, w.end, clips)
    for ci, clip in enumerate(clips):
        offset = clip.timeline_in - clip.source_in
        for si, seg in enumerate(transcript.segments):
            if seg.end < clip.source_in or seg.start > clip.source_out:
                continue
            if seg.words:
                kept = [w for wi, w in enumerate(seg.words) if owner[(si, wi)] == ci]
                if not kept:
                    continue
                words = [
                    {
                        "word": w.word,
                        "start": round(min(max(clip.timeline_in, w.start + offset), clip.timeline_out), 3),
                        "end": round(max(min(clip.timeline_out, w.end + offset), clip.timeline_in), 3),
                        "confidence": w.confidence,
                    }
                    for w in kept
                ]
                text = seg.text if len(kept) == len(seg.words) else " ".join(w["word"] for w in words)
                start, end = words[0]["start"], words[-1]["end"]
            else:
                start = round(max(clip.timeline_in, seg.start + offset), 3)
                end = round(min(clip.timeline_out, seg.end + offset), 3)
                if end <= start:
                    continue
                words, text = [], seg.text
            segs_out.append({"id": seg.id, "start": start, "end": end, "text": text, "words": words})
    segs_out.sort(key=lambda s: s["start"])
    return {
        "timeline": "clean",
        "language": transcript.language,
        "provider": transcript.provider,
        "model": transcript.model,
        "duration": round(edl.total_duration, 3),
        "segments": segs_out,
    }


# --- staging -------------------------------------------------------------------------------------------------


def _origin_key(path: Path) -> str:
    try:
        return str(Path(path).resolve())
    except OSError:
        return str(path)


def _stage_documents(documents: list[Path] | None, ws: Path) -> list[dict]:
    """Loose scripts/notes: copied to `docs/` (outside `public/`, so never bundled) and listed by name only."""
    out: list[dict] = []
    for i, src in enumerate(documents or [], start=1):
        rel = f"docs/{_safe_name(src.stem)}{src.suffix.lower()}"
        _place(src, ws / rel)
        out.append({"id": f"doc-{i:02d}", "name": src.name, "file": rel, "sha": file_sha(src)})
    return out


def _stage_references(refs: RefsInventory | None, ws: Path, origins: dict | None = None) -> list[dict]:
    out: list[dict] = []
    if refs is None or refs.empty:
        return out
    pub = ws / "public" / "refs"
    for i, src in enumerate(refs.all_files, start=1):
        ext = src.suffix.lower()
        base = f"ref-{i:02d}-{_safe_name(src.stem)}"
        entry: dict = {"id": f"ref-{i:02d}", "name": src.name, "sha": file_sha(src)}
        origin = (origins or {}).get(_origin_key(src))
        if origin:
            entry["origin"] = origin
        if ext in IMAGE_EXTS or ext == ".gif":
            entry["kind"] = "image" if ext in IMAGE_EXTS else "gif"
            _place(src, pub / f"{base}{ext}")
            entry["public"] = f"refs/{base}{ext}"
        else:
            entry["kind"] = "video"
            _place(src, ws / "refs" / f"{base}{ext}")
            entry["file"] = f"refs/{base}{ext}"
            try:
                got, sheet = frames_mod.frames_and_sheet(
                    src, pub / "frames" / f"ref-{i:02d}", count=6, prefix="frame", sheet_name="sheet.jpg",
                )
                entry["frames"] = [f"refs/frames/ref-{i:02d}/{p.name}" for _, p in got]
                entry["frame_times_s"] = [round(t, 2) for t, _ in got]
                entry["contact_sheet"] = f"refs/frames/ref-{i:02d}/{sheet.name}"
            except frames_mod.FrameExtractionError as exc:
                entry["frames_error"] = str(exc)
        out.append(entry)
    return out


_KIT_ROLE_DIRS = {"font": "fonts", "logo": "logos", "visual_reference": "images", "brand_guide": "guides"}


def _stage_brand(brand_source, ws: Path) -> dict:
    """Copies the brand's own files and writes the resolved profile. Returns a path-free summary.

    Staging never waits for a profile: when a kit exists but its profile is still unresolved, its files are staged
    anyway (the designer can read the logo, fonts and guide itself) and the status says it is unresolved."""
    info: dict = {"present": False}
    if brand_source is None:
        return info
    info.update(
        {"present": brand_source.source != "default", "source": brand_source.source,
         "status": brand_source.status, "name": brand_source.brand.name}
    )
    if brand_source.notes:
        info["notes"] = list(brand_source.notes)
    dest = ws / "public" / "brand"
    if not info["present"]:
        return info
    resolved = not brand_source.blocked
    if resolved:
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "profile.json").write_text(
            json.dumps(brand_source.brand.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8",
        )
    sources: list[tuple[Path, str]] = []
    kit = getattr(brand_source, "kit", None)
    if kit is not None:
        info["origin"] = getattr(kit, "origin", "brand_folder")
        for a in kit.assets:
            sub = _KIT_ROLE_DIRS.get(a.role)
            if sub and a.size <= _MAX_BRAND_FILE_BYTES:
                sources.append((Path(a.path), sub))
    else:
        folder = brand_source.folder
        if folder is not None and Path(folder).is_dir():
            for p in sorted(Path(folder).rglob("*")):
                if not p.is_file() or p.name.startswith(".") or p.name.lower().endswith(".draft.yaml"):
                    continue
                ext = p.suffix.lower()
                if p.stat().st_size > _MAX_BRAND_FILE_BYTES:
                    continue
                if ext in FONT_EXTS:
                    sources.append((p, "fonts"))
                elif ext in LOGO_EXTS:
                    sources.append((p, "logos" if "logo" in p.name.lower() else "images"))
                elif ext == ".pdf":
                    sources.append((p, "guides"))
    fonts_dir = getattr(brand_source.brand, "fonts_dir", None) if resolved else None
    if fonts_dir and Path(fonts_dir).is_dir():
        sources += [(p, "fonts") for p in sorted(Path(fonts_dir).iterdir()) if p.suffix.lower() in FONT_EXTS]
    seen: set[str] = set()
    staged: list[str] = []
    for p, kind in sources:
        rel = f"{kind}/{_safe_name(p.stem)}{p.suffix.lower()}"
        if rel in seen:
            continue
        seen.add(rel)
        _place(p, dest / rel)
        staged.append(f"brand/{rel}")
    info["files"] = staged
    return info


def _is_under(path: Path, parent: Path | None) -> bool:
    if parent is None:
        return False
    try:
        path.resolve().relative_to(Path(parent).resolve())
        return True
    except (OSError, ValueError):
        return False


def _iter_audio_files(root_dir: Path, *, skip_dirs: frozenset[str] = frozenset()) -> list[Path]:
    if not root_dir.is_dir():
        return []
    found: list[Path] = []
    for p in sorted(root_dir.rglob("*")):
        if not p.is_file():
            continue
        try:
            rel_parts = p.relative_to(root_dir).parts
        except ValueError:
            rel_parts = (p.name,)
        if any(part.startswith(".") for part in rel_parts):
            continue
        if skip_dirs and any(part.lower() in skip_dirs for part in rel_parts[:-1]):
            continue
        if p.suffix.lower() in AUDIO_EXTS:
            found.append(p)
    return found


def _unique_sfx_dest_name(src: Path, used_names_lower: set[str]) -> str:
    stem = _safe_name(src.stem)
    ext = src.suffix.lower()
    candidate = f"{stem}{ext}"
    if candidate.lower() not in used_names_lower:
        used_names_lower.add(candidate.lower())
        return candidate
    idx = 2
    while True:
        candidate = f"{stem}_{idx}{ext}"
        if candidate.lower() not in used_names_lower:
            used_names_lower.add(candidate.lower())
            return candidate
        idx += 1


def _update_asset_manifest_audio(creative_dir: Path | None, entries: list[dict]) -> None:
    if creative_dir is None:
        return
    manifest_file = Path(creative_dir) / "asset_manifest.json"
    if not manifest_file.is_file():
        return
    try:
        doc = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(doc, dict):
        return
    doc["audio_assets"] = entries
    manifest_file.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def _resolve_optional_dir_env(
    env_name: str,
    explicit: Path | str | None = None,
    *,
    start: Path | None = None,
) -> Path | None:
    """Resolve an optional local library directory from explicit arg, OS env, or project `.env`."""
    if explicit is not None:
        raw = str(explicit).strip().strip('"').strip("'")
        return Path(raw) if raw else None
    raw_val = os.environ.get(env_name)
    if not raw_val or not raw_val.strip():
        raw_val = resolve_secret(env_name, start=start)
    if not raw_val or not raw_val.strip():
        return None
    cleaned = raw_val.strip().strip('"').strip("'")
    return Path(cleaned) if cleaned else None


def _normalize_media_label(text: str) -> str:
    cleaned = re.sub(r"[_\-/\\]+", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _match_preferred_user_sfx(path: Path, root: Path) -> str | None:
    """Return the matched preferred SFX category key if `path` matches a curated clean SFX type."""
    try:
        rel = path.relative_to(root).with_suffix("").as_posix()
    except ValueError:
        rel = path.stem
    norm = _normalize_media_label(rel)
    for needle, category in PREFERRED_USER_SFX_KEYWORDS:
        if needle in norm:
            return category
    return None


def stage_audio_assets(
    ws: Path,
    *,
    creative_dir: Path | None = None,
    sfx_dir: Path | None = None,
    brand_folder: Path | None = None,
    user_audio_files: list[Path] | None = None,
    project_root: Path | None = None,
    record_in_asset_manifest: bool = True,
    user_sfx_dir: Path | str | None = None,
    include_unmatched_user_sfx: bool = False,
    max_user_sfx: int = 32,
) -> list[dict]:
    """Stage verified user, local-library (`VIDEOEDIT_USER_SFX_DIR`), brand, and licensed SFX audio assets
    into `ws/public/sfx/`.

    Returns path-free manifest entries (never persists private absolute paths).
    """
    pub_sfx = Path(ws) / "public" / "sfx"
    entries: list[dict] = []
    seen_content: set[tuple[int, str]] = set()
    used_names_lower: set[str] = set()

    def _try_stage(
        src: Path,
        *,
        source: str,
        license_label: str,
        category: str | None = None,
        registry_id: str | None = None,
    ) -> None:
        p = Path(src)
        if not p.is_file() or p.name.startswith(".") or p.suffix.lower() not in AUDIO_EXTS:
            return
        try:
            size = p.stat().st_size
            if size > _MAX_BRAND_FILE_BYTES:
                return
            sha = file_sha(p)
        except OSError:
            return
        content_key = (size, sha)
        if content_key in seen_content:
            return
        dest_name = _unique_sfx_dest_name(p, used_names_lower)
        try:
            _place(p, pub_sfx / dest_name)
        except OSError:
            used_names_lower.discard(dest_name.lower())
            return
        seen_content.add(content_key)
        entry: dict = {
            "id": f"audio-{len(entries) + 1:02d}",
            "name": p.name,
            "public": f"sfx/{dest_name}",
            "source": source,
            "license": license_label,
            "sha": sha,
        }
        if category is not None:
            entry["category"] = category
        if registry_id is not None:
            entry["registry_id"] = registry_id
        entries.append(entry)

    # 1. User-supplied audio files + project_root audio/SFX/music folders (case-insensitive)
    for src in user_audio_files or []:
        _try_stage(Path(src), source="user_audio", license_label="user_supplied")
    if project_root is not None:
        pr = Path(project_root)
        if pr.is_dir():
            try:
                children = sorted(pr.iterdir(), key=lambda c: c.name.lower())
            except OSError:
                children = []
            for child in children:
                if not child.is_dir() or child.name.lower() not in PROJECT_AUDIO_SUBDIRS:
                    continue
                default_cat = "bg_music" if child.name.lower() in ("music", "bgm") else None
                for p in _iter_audio_files(child, skip_dirs=_SKIP_AUDIO_SCAN_DIRS):
                    _try_stage(
                        p,
                        source="user_audio",
                        license_label="user_supplied",
                        category=default_cat,
                    )

    # 1b. Optional user local SFX library via VIDEOEDIT_USER_SFX_DIR (Unicode/Arabic paths supported)
    resolved_user_sfx = _resolve_optional_dir_env(
        USER_SFX_DIR_ENV, user_sfx_dir, start=project_root
    )
    if resolved_user_sfx is not None and resolved_user_sfx.is_dir():
        discovered = _iter_audio_files(resolved_user_sfx, skip_dirs=_SKIP_AUDIO_SCAN_DIRS)
        preferred_matches: list[tuple[Path, str]] = []
        other_files: list[Path] = []
        for p in discovered:
            cat = _match_preferred_user_sfx(p, resolved_user_sfx)
            if cat is not None:
                preferred_matches.append((p, cat))
            else:
                other_files.append(p)
        limit = max(1, int(max_user_sfx))
        if preferred_matches:
            staged_count = 0
            for p, cat in preferred_matches:
                if staged_count >= limit:
                    break
                before = len(entries)
                _try_stage(
                    p,
                    source="user_sfx_library",
                    license_label="user_local_library",
                    category=cat,
                )
                if len(entries) > before:
                    staged_count += 1
            if include_unmatched_user_sfx:
                for p in other_files:
                    if staged_count >= limit:
                        break
                    before = len(entries)
                    _try_stage(
                        p,
                        source="user_sfx_library",
                        license_label="user_local_library",
                    )
                    if len(entries) > before:
                        staged_count += 1
        else:
            staged_count = 0
            for p in other_files:
                if staged_count >= limit:
                    break
                before = len(entries)
                _try_stage(
                    p,
                    source="user_sfx_library",
                    license_label="user_local_library",
                )
                if len(entries) > before:
                    staged_count += 1

    # Load registry upfront so brand_folder/sfx entries governed by registry.json are handled in step 3
    b_folder = Path(brand_folder) if brand_folder is not None else None
    registry = load_registry(directory=sfx_dir, brand_dir=b_folder)
    registry_handled_paths: set[Path] = set()
    for reg in (registry, load_registry_dir(b_folder / "sfx") if b_folder is not None else None):
        if reg is None:
            continue
        for asset in reg.assets:
            resolved = reg.path(asset.id)
            if resolved is not None:
                try:
                    registry_handled_paths.add(resolved.resolve())
                except OSError:
                    registry_handled_paths.add(resolved)

    # 2. Brand audio files under brand_folder/audio (or brand_folder/sfx when not handled by registry)
    if b_folder is not None and b_folder.is_dir():
        for p in _iter_audio_files(b_folder / "audio"):
            _try_stage(p, source="brand_audio", license_label="brand_owned")
        for p in _iter_audio_files(b_folder / "sfx"):
            try:
                resolved_p = p.resolve()
            except OSError:
                resolved_p = p
            if resolved_p in registry_handled_paths:
                continue
            _try_stage(p, source="brand_audio", license_label="brand_owned")

    # 3. Licensed SFX registry entries (repo default ships 5 CC0-1.0 WAVs as clean fallback)
    if not registry.empty:
        for asset in registry.assets:
            license_str = asset.license.strip() if isinstance(asset.license, str) else ""
            if not license_str:
                continue
            resolved = registry.path(asset.id)
            if resolved is None or not resolved.is_file():
                continue
            src_kind = "brand_sfx_pack" if _is_under(resolved, b_folder) else "licensed_sfx_pack"
            _try_stage(
                resolved,
                source=src_kind,
                license_label=license_str,
                category=asset.category.value,
                registry_id=asset.id,
            )

    if record_in_asset_manifest:
        _update_asset_manifest_audio(creative_dir, entries)
    return entries


def _classify_audio_entry(entry: dict) -> str:
    """Lightweight filename-only categorization for staged audio assets."""
    label_parts = [
        str(entry.get("name") or ""),
        str(entry.get("public") or ""),
        str(entry.get("category") or ""),
    ]
    norm = _normalize_media_label(" ".join(label_parts))
    tokens = set(re.findall(r"[a-z0-9]+", norm))
    for cat, keywords in _AUDIO_CATEGORY_KEYWORDS:
        for kw in keywords:
            if kw in tokens or kw in norm:
                return cat
    return "other"


def build_audio_inventory(audio_entries: list[dict]) -> dict:
    """Build a lightweight, filename-only audio inventory with missing-core-category alerts.

    Persists only relative `public` paths (never private absolute paths).
    """
    by_category: dict[str, list[str]] = {cat: [] for cat in (*CORE_AUDIO_CATEGORIES, "other")}
    for entry in audio_entries or []:
        if not isinstance(entry, dict):
            continue
        pub = str(entry.get("public") or entry.get("name") or "").strip()
        if not pub:
            continue
        cat = _classify_audio_entry(entry)
        by_category.setdefault(cat, []).append(pub)

    present_categories = [cat for cat in CORE_AUDIO_CATEGORIES if by_category.get(cat)]
    missing_core = [cat for cat in CORE_AUDIO_CATEGORIES if not by_category.get(cat)]
    missing_notice = (
        f"Missing core audio categories: {', '.join(missing_core)}. "
        "Ask the user before rendering whether they want to supply real audio files for these "
        "categories or proceed without them (do not synthesize SFX via ffmpeg -f lavfi when real SFX exist)."
        if missing_core
        else ""
    )
    return {
        "total_files": sum(len(v) for v in by_category.values()),
        "by_category": by_category,
        "present_categories": present_categories,
        "missing_core_categories": missing_core,
        "missing_notice": missing_notice,
    }


def _norm_font_tokens(text: str) -> list[str]:
    cleaned = re.sub(r"[^a-z0-9\u0600-\u06ff]+", " ", text.lower())
    return [tok for tok in cleaned.split() if tok]


def _norm_font_compact(text: str) -> str:
    return "".join(_norm_font_tokens(text))


def _iter_font_files(root_dir: Path) -> list[Path]:
    if not root_dir.is_dir():
        return []
    found: list[Path] = []
    for p in sorted(root_dir.rglob("*")):
        if not p.is_file():
            continue
        try:
            rel_parts = p.relative_to(root_dir).parts
        except ValueError:
            rel_parts = (p.name,)
        if any(part.startswith(".") for part in rel_parts):
            continue
        if p.suffix.lower() in FONT_EXTS:
            found.append(p)
    return found


def _match_local_fonts(fonts_root: Path, family: str) -> list[Path]:
    """Find matching font files for `family` in `fonts_root` (direct files or matching subfolders like `IBM/`)."""
    fam_tokens = _norm_font_tokens(family)
    fam_compact = "".join(fam_tokens)
    if not fam_compact:
        return []

    matches: list[Path] = []
    for p in _iter_font_files(fonts_root):
        stem_compact = _norm_font_compact(p.stem)
        if fam_compact in stem_compact:
            matches.append(p)
            continue
        if len(fam_tokens) >= 2:
            prefix2 = "".join(fam_tokens[:2])
            if len(prefix2) >= 4 and stem_compact.startswith(prefix2):
                matches.append(p)
                continue
        try:
            parent_parts = p.relative_to(fonts_root).parts[:-1]
        except ValueError:
            parent_parts = ()
        for part in parent_parts:
            part_tokens = _norm_font_tokens(part)
            part_compact = "".join(part_tokens)
            if not part_compact or part_compact in _GENERIC_FONT_SUBDIRS:
                continue
            if fam_compact == part_compact or fam_compact in part_compact:
                matches.append(p)
                break
            # Subfolder prefix match (e.g. `IBM/` or `IBM Plex/` matches `IBM Plex Sans Arabic`)
            if (
                len(part_tokens) <= len(fam_tokens)
                and fam_tokens[: len(part_tokens)] == part_tokens
                and len(part_compact) >= 3
            ):
                matches.append(p)
                break
    return matches


def _default_font_downloader(url: str, dest: Path) -> Path | None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "video-edit-agent/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
    except (urllib.error.URLError, OSError, TimeoutError):
        return None
    if not data:
        return None
    dest.write_bytes(data)
    return dest


def _update_asset_manifest_fonts(creative_dir: Path | None, entries: list[dict]) -> None:
    if creative_dir is None:
        return
    manifest_file = Path(creative_dir) / "asset_manifest.json"
    if not manifest_file.is_file():
        return
    try:
        doc = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(doc, dict):
        return
    doc["font_assets"] = entries
    manifest_file.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def stage_fonts(
    ws: Path,
    font_families: list[str] | tuple[str, ...] | str,
    *,
    user_fonts_dir: Path | str | None = None,
    allow_download: bool = True,
    downloader: Callable[[str, Path], Path | None] | None = None,
    cache_dir: Path | None = None,
    creative_dir: Path | None = None,
    project_root: Path | None = None,
    record_in_asset_manifest: bool = True,
) -> list[dict]:
    """Stage approved font families into `ws/public/brand/fonts/`.

    1. Looks first in `VIDEOEDIT_USER_FONTS_DIR` (or explicit `user_fonts_dir`; Unicode/Arabic paths
       and both direct font files and subfolders such as `IBM/` are supported).
    2. If not found locally and `allow_download=True`, downloads OFL-licensed font files from
       Google Fonts (`GOOGLE_FONTS_OFL_CATALOG`) so external users get the exact same typography.
    3. Degrades cleanly without crashing if offline or if a font family is unavailable.
    Never persists private absolute paths in returned entries or manifests.
    """
    families = [font_families] if isinstance(font_families, str) else list(font_families)
    dest_dir = Path(ws) / "public" / "brand" / "fonts"
    resolved_user_fonts = _resolve_optional_dir_env(
        USER_FONTS_DIR_ENV, user_fonts_dir, start=project_root
    )
    dl_fn = downloader or _default_font_downloader

    entries: list[dict] = []
    seen_dest_names: set[str] = set()

    def _stage_one_font(src: Path, *, family: str, source: str, license_label: str) -> None:
        p = Path(src)
        if not p.is_file() or p.suffix.lower() not in FONT_EXTS:
            return
        try:
            size = p.stat().st_size
        except OSError:
            return
        if size == 0 or size > _MAX_BRAND_FILE_BYTES:
            return
        dest_name = f"{_safe_name(p.stem)}{p.suffix.lower()}"
        if dest_name.lower() in seen_dest_names:
            idx = 2
            while f"{_safe_name(p.stem)}_{idx}{p.suffix.lower()}".lower() in seen_dest_names:
                idx += 1
            dest_name = f"{_safe_name(p.stem)}_{idx}{p.suffix.lower()}"
        try:
            _place(p, dest_dir / dest_name)
            staged_sha = file_sha(dest_dir / dest_name)
        except OSError:
            return
        seen_dest_names.add(dest_name.lower())
        entries.append(
            {
                "family": family,
                "name": dest_name,
                "public": f"brand/fonts/{dest_name}",
                "source": source,
                "license": license_label,
                "status": "staged",
                "sha": staged_sha,
            }
        )

    for raw_family in families:
        family = str(raw_family).strip()
        if not family:
            continue

        # 1. Prefer user's local fonts library (VIDEOEDIT_USER_FONTS_DIR)
        local_hits = (
            _match_local_fonts(resolved_user_fonts, family)
            if (resolved_user_fonts is not None and resolved_user_fonts.is_dir())
            else []
        )
        if local_hits:
            before_local = len(entries)
            for font_file in local_hits:
                _stage_one_font(
                    font_file,
                    family=family,
                    source="user_fonts_library",
                    license_label="user_local_library",
                )
            if len(entries) > before_local:
                continue

        # 2. Fallback: download OFL font from Google Fonts
        catalog_key = " ".join(_norm_font_tokens(family))
        catalog_items = GOOGLE_FONTS_OFL_CATALOG.get(catalog_key)
        if not catalog_items:
            entries.append(
                {
                    "family": family,
                    "name": None,
                    "public": None,
                    "source": "google_fonts_ofl",
                    "license": "OFL-1.1",
                    "status": "fallback_unavailable",
                    "fallback_reason": "unknown_font_family",
                    "fallback_urls": [],
                }
            )
            continue

        if not allow_download:
            entries.append(
                {
                    "family": family,
                    "name": None,
                    "public": None,
                    "source": "google_fonts_ofl",
                    "license": "OFL-1.1",
                    "status": "fallback_unavailable",
                    "fallback_reason": "download_disabled",
                    "fallback_urls": [url for _, url in catalog_items],
                }
            )
            continue

        staged_for_family = 0
        for fname, url in catalog_items:
            target = (Path(cache_dir) / fname) if cache_dir is not None else (dest_dir / fname)
            if cache_dir is not None and target.is_file() and target.stat().st_size > 0:
                downloaded: Path | None = target
            else:
                try:
                    downloaded = dl_fn(url, target)
                except Exception:  # noqa: BLE001 - graceful degradation when offline
                    downloaded = None
            if downloaded is not None and Path(downloaded).is_file() and Path(downloaded).stat().st_size > 0:
                _stage_one_font(
                    Path(downloaded),
                    family=family,
                    source="google_fonts_ofl",
                    license_label="OFL-1.1",
                )
                staged_for_family += 1

        if staged_for_family == 0:
            entries.append(
                {
                    "family": family,
                    "name": None,
                    "public": None,
                    "source": "google_fonts_ofl",
                    "license": "OFL-1.1",
                    "status": "fallback_unavailable",
                    "fallback_reason": "download_failed",
                    "fallback_urls": [url for _, url in catalog_items],
                }
            )

    if record_in_asset_manifest:
        _update_asset_manifest_fonts(creative_dir, entries)
    return entries


def _public_relpath(path: Path, root: Path) -> str:
    """A project-relative path when the file is inside the project, else just its name: never an absolute path."""
    try:
        return Path(os.path.relpath(path, root)).as_posix()
    except ValueError:
        return Path(path).name


def _instructions(manifest: dict, request: str, ws: Path) -> str:
    clean, refs, brand = manifest["clean"], manifest["references"], manifest["brand"]
    docs = manifest.get("documents", [])
    lines = [
        "# Creative workspace",
        "",
        (
            f"Creative-motion guidance version {manifest['creative_motion']['creative_motion_version']}. "
            "Follow the reading order below before touching `src/`."
        ),
        "",
        "## Reading and ownership order",
        "",
        "1. `.claude/skills/adaptive-visual-creative-director/SKILL.md` (and its `references/`): sole owner of **WHAT** and **WHY**.",
        "2. `../reference_analysis.json` / `../reference_analysis.md` (when present) -> `../brief.md` -> `../production_brief.md` (mandatory per-beat spec before TSX): treatment and production brief.",
        "3. `guidance/` (`01_principles.md`, `02_remotion.md`, `03_brief_and_qa.md`, and all 5 files under `guidance/remotion_contract/`: `motion_grammar.md`, `compositing_and_mattes.md`, `arabic_rtl_and_typography.md`, `audio_and_sync.md`, `workspace_and_runtime.md`): mandatory Remotion execution contract and **HOW** — read `guidance/02_remotion.md` and every file in `guidance/remotion_contract/` BEFORE writing any TSX in `src/`.",
        "4. Repo gates: `videoedit studio ...`, caption/moment presentation, and human approval (`--user-quote`).",
        "",
        "## User request (verbatim)",
        "",
        request.strip() or "(no explicit request was given: use the content and the references)",
        "",
        "## What is here",
        "",
        (
            f"- `public/clean.mp4`: the cleaned video, {clean['duration_s']}s, "
            f"{clean['width']}x{clean['height']} at {clean['fps']} fps. THIS is the timeline. "
            "Original footage is not in this workspace."
        ),
        (
            "- `public/transcript.json`: what was said, with word timestamps on the clean timeline. "
            "Never rewrite spoken Arabic; on-screen text is what was said or what the user supplied."
        ),
        "- `public/meta.json`: fps, size and duration for the composition.",
        (
            "- `public/captions.json` (only once the user's captions are reviewed): the caption text to DISPLAY, "
            "generated by the product. When it exists it is authoritative for every on-screen caption: render each "
            "entry's `text` at its `start`/`end`, never `transcript.json` directly. Do not edit it by hand."
        ),
    ]
    if refs:
        lines.append(f"- `public/refs/` and `refs/`: {len(refs)} real reference(s). Look at the frames/contact sheets:")
        for r in refs:
            where = r.get("contact_sheet") or r.get("public") or r.get("file")
            lines.append(f"  - {r['id']} ({r['kind']}): `{where}`")
        ref_analysis = manifest.get("reference_analysis") or {}
        ra_status = (
            "present"
            if ref_analysis.get("present")
            else "not yet created; run `videoedit studio refs <video> [--use-gemini]`"
        )
        lines.append(
            f"- `../reference_analysis.json` (and `../reference_analysis.md`): durable reference understanding ({ra_status})."
        )
    else:
        lines.append("- No references were provided. Do not pretend there are any.")
    if brand.get("present") and brand.get("status", "ready") == "ready":
        lines.append(
            f"- `public/brand/`: the resolved brand `{brand.get('name')}` (`profile.json`, fonts, logos)."
        )
    elif brand.get("present"):
        lines.append(
            f"- Brand files were found but no profile is resolved yet ({brand.get('status')}). Their files are in "
            "`public/brand/` (logos, fonts, guides): look at them yourself and take colours and typeface only from "
            "what they show. Do not invent an identity; say in the brief that the profile is unresolved."
        )
    else:
        lines.append("- No brand was provided: keep identity neutral and say so in the brief.")
    if docs:
        lines.append(f"- `docs/`: {len(docs)} script/notes file(s) the user supplied: "
                     + ", ".join(f"`{d['file']}`" for d in docs) + ". Spoken wording stays as spoken.")
    audio_entries = manifest.get("audio") or []
    audio_inventory = manifest.get("audio_inventory") or build_audio_inventory(audio_entries)
    if audio_entries:
        lines.append(
            f"- `public/sfx/`: {len(audio_entries)} staged audio asset(s). "
            "Pass an explicit `volume` prop on secondary `<Audio>` elements and preserve voice clarity above SFX/music:"
        )
        for a in audio_entries:
            lines.append(
                f"  - `{a['public']}` (source: `{a['source']}`, license: `{a['license']}`)"
            )
    else:
        lines.append("- `public/sfx/`: 0 staged audio asset(s).")
    by_cat = audio_inventory.get("by_category") or {}
    cat_bits = [f"`{cat}`: {len(by_cat.get(cat) or [])}" for cat in (*CORE_AUDIO_CATEGORIES, "other")]
    lines.append(f"- **Audio inventory (filename-based)**: {', '.join(cat_bits)}.")
    missing_core = audio_inventory.get("missing_core_categories") or []
    if missing_core:
        lines.append(
            f"  - **Missing core audio categories**: {', '.join(f'`{c}`' for c in missing_core)} — "
            "ask the user before rendering whether to supply real files for these categories or proceed without them "
            "(never fabricate SFX via `ffmpeg -f lavfi` when real SFX are present)."
        )
    prod_brief = manifest.get("production_brief") or {}
    pb_status = (
        "present"
        if prod_brief.get("present")
        else "not yet compiled; run `videoedit studio compile-brief <video>`"
    )
    lines.append(
        f"- `../production_brief.md` (and `../production_brief.json`): mandatory beat-level production brief ({pb_status})."
    )
    lines += [
        "",
        "## Order of authority",
        "",
        (
            "1. The user's direction. 2. What the content means. "
            "3. The references' composition/motion grammar. 4. The brand's identity."
        ),
        "",
        "## Steps",
        "",
        (
            "0. **Discovery Gate (mandatory before producing files or TSX):** If not already answered, ask the user "
            "2–4 short, clear, plain-language (non-technical) questions (goal/platform, desired appearance/visual "
            "feel, preferred assets or highlight keywords) and STOP and wait for their reply."
        ),
        (
            "1. Load `.claude/skills/adaptive-visual-creative-director/SKILL.md` first for WHAT/WHY: understand the "
            "content, prepare/review `../reference_analysis.json` (`../reference_analysis.md`) with "
            "`videoedit studio refs <video> [--use-gemini]` when references exist, and write the creative "
            "treatment and timeline storyboard in `../brief.md` (see `guidance/03_brief_and_qa.md` for the "
            "workspace handoff contract). A short request does not mean a shallow treatment."
        ),
        (
            "   In the brief, classify each important reference characteristic as USE / ADAPT / DO NOT USE with a "
            "reason, run the contradiction check, and record the caption decision (INCLUDE / EXCLUDE / ASK_USER via "
            "`videoedit caption-decision set`)."
        ),
        (
            "2. Run the Creative Director's self-challenge and Stronger-Idea Gate BEFORE writing substantial TSX "
            "(challenge repetition, timidity, and any plain label/chip/box/count/question mark)."
        ),
        (
            "3. Compile and validate the mandatory beat-level `../production_brief.md` (`../production_brief.json`) "
            "between `../brief.md` and TSX with `videoedit studio compile-brief <video>` and "
            "`videoedit studio check-brief <video>` (every beat defines timing, meaning, free-text medium, "
            "composition, speaker treatment, assets, depth/opacity, color, motion lifecycle, sound cues, "
            "transitions, Remotion constraints, rejected shortcuts, and scene acceptance criteria)."
        ),
        (
            "4. Read `guidance/02_remotion.md` AND all 5 files under `guidance/remotion_contract/` "
            "(`motion_grammar.md`, `compositing_and_mattes.md`, `arabic_rtl_and_typography.md`, "
            "`audio_and_sync.md`, `workspace_and_runtime.md`) BEFORE writing any TSX in `src/`: "
            "follow `guidance/` for HOW, prepare assets, and register designed moments in `../moments.json` "
            "(id, start, end, concept, why)."
        ),
        (
            "5. Write Remotion TSX in `src/` exclusively (NEVER write `render_script.py` or build video with OpenCV, "
            "MoviePy, or Pillow; stage any SFX/music via `stage_audio_assets` and never repeat the same `pop`/`whoosh` "
            "mechanically on every word)."
        ),
        "6. `videoedit studio render <video> --moment <id>` (or `--start/--end`): targeted preview + contact sheet + `check_voice_clarity`.",
        "7. Look at the frames, compare with the reference frames, revise the TSX, render again; then check the whole sequence.",
        "8. `videoedit studio lint <video>` for technical checks only.",
        (
            "9. **Interactive Browser Preview Gate:** Run `videoedit studio preview <video>` (or `studio review`) and "
            "share the `http://localhost:<port>` link with the user for interactive browser review BEFORE any final "
            "`videoedit studio render` or `full-review render`. STOP after presenting. Approval (`moment approve`, "
            "`full-review allow|approve`) needs the user's own words via `--user-quote`; never approve, add user "
            "notes or grant permission yourself."
        ),
        "",
        "Tools: `videoedit studio status|install|refs|compile-brief|check-brief|assets|snapshot|preview|review|render|frames|matte|lint|moments <video>` (use `videoedit studio refs <video> [--use-gemini]` for reference analysis, `compile-brief|check-brief` for `../production_brief.md`, `snapshot` for fast 5-still QA, and `preview` before final render).",
        "",
        "## Runtime note",
        "",
        (
            "Remotion needs Node, installed workspace dependencies and a local Chrome/Edge. Nothing is "
            "downloaded unless the user runs `videoedit studio install --approve`. License: "
            "https://www.remotion.dev/docs/license"
        ),
        "",
    ]
    return "\n".join(lines)


def build_workspace(
    *, edit_dir: Path, project_root: Path, clean_video: Path, edl: EDL, transcript: Transcript | None,
    request: str, refs: RefsInventory | None = None, brand_source=None, scoped_version: int | None = None,
    ref_origins: dict | None = None, documents: list[Path] | None = None,
    audio_assets: list[Path] | None = None, sfx_dir: Path | None = None,
) -> dict:
    """Creates or refreshes the workspace and returns the manifest. Model-owned files (src/, brief.md,
    moments.json) are created once and never overwritten."""
    cdir, ws = creative_dir(edit_dir), workspace_dir(edit_dir)
    ws.mkdir(parents=True, exist_ok=True)

    # starter project: copied only where missing, so the model's own edits survive a refresh
    tpl = cm.template_dir()
    for src in sorted(p for p in tpl.rglob("*") if p.is_file()):
        dst = ws / src.relative_to(tpl)
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    # product-owned guidance is always refreshed to the shipped version
    gdst = ws / "guidance"
    gdst.mkdir(exist_ok=True)
    for old in gdst.glob("*.md"):
        old.unlink()
    for g in cm.guidance_files():
        shutil.copy2(g, gdst / g.name)

    contract_src_dir = cm.guidance_dir() / REMOTION_CONTRACT_DIRNAME
    contract_dst_dir = gdst / REMOTION_CONTRACT_DIRNAME
    contract_dst_dir.mkdir(exist_ok=True)
    for old in contract_dst_dir.glob("*.md"):
        old.unlink()
    if contract_src_dir.is_dir():
        for cf in sorted(p for p in contract_src_dir.glob("*.md") if p.is_file()):
            shutil.copy2(cf, contract_dst_dir / cf.name)

    expected_rels = _execution_contract_relpaths()
    staged_contract_rels = (
        sorted(
            f"{REMOTION_CONTRACT_DIRNAME}/{p.name}"
            for p in contract_dst_dir.glob("*.md")
            if p.is_file()
        )
        if contract_dst_dir.is_dir()
        else []
    )
    contract_rels = sorted(set(expected_rels) | set(staged_contract_rels))
    execution_contract = {
        "dir": f"workspace/guidance/{REMOTION_CONTRACT_DIRNAME}",
        "entry": "workspace/guidance/02_remotion.md",
        "files": {
            rel: file_sha256(gdst / rel)
            for rel in contract_rels
            if (gdst / rel).is_file()
        },
        "complete": all((gdst / rel).is_file() for rel in expected_rels),
    }

    info = probe(clean_video)
    _place(Path(clean_video), ws / "public" / "clean.mp4")
    fps = info.fps if info.fps and info.fps > 0 else float(edl.fps or 30.0)
    meta = {
        "fps": fps, "width": info.width, "height": info.height,
        "durationInFrames": max(1, round(info.duration * fps)), "duration_s": round(info.duration, 3),
    }
    (ws / "public").mkdir(parents=True, exist_ok=True)
    (ws / "public" / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    transcript_info: dict = {"present": False}
    if transcript is not None:
        tdoc = clean_timeline_transcript(transcript, edl)
        (ws / "public" / "transcript.json").write_text(
            json.dumps(tdoc, ensure_ascii=False, indent=2), encoding="utf-8",
        )
        transcript_info = {
            "present": True, "timeline": "clean", "provider": tdoc["provider"], "model": tdoc["model"],
            "language": tdoc["language"], "segments": len(tdoc["segments"]),
        }

    ref_entries = _stage_references(refs, ws, ref_origins)
    doc_entries = _stage_documents(documents, ws)
    brand_info = _stage_brand(brand_source, ws)
    brand_folder = getattr(brand_source, "folder", None) if brand_source is not None else None
    audio_entries = stage_audio_assets(
        ws,
        creative_dir=cdir,
        sfx_dir=sfx_dir,
        brand_folder=Path(brand_folder) if brand_folder else None,
        user_audio_files=audio_assets,
        project_root=project_root,
    )

    (cdir / "request.txt").write_text(request, encoding="utf-8")
    clean_sha = file_sha(ws / "public" / "clean.mp4")
    manifest = {
        "creative_motion": cm.manifest(),
        "execution_contract": execution_contract,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "clean": {
            "file": "workspace/public/clean.mp4", "sha": clean_sha, "duration_s": meta["duration_s"],
            "fps": fps, "width": info.width, "height": info.height, "scoped_version": scoped_version,
            "derived_from": _public_relpath(Path(clean_video), project_root),
        },
        "transcript": transcript_info,
        "references": ref_entries,
        "reference_analysis": {
            "json": "reference_analysis.json",
            "markdown": "reference_analysis.md",
            "present": (cdir / "reference_analysis.json").is_file(),
        },
        "production_brief": {
            "markdown": "production_brief.md",
            "json": "production_brief.json",
            "present": (cdir / "production_brief.md").is_file(),
        },
        "documents": doc_entries,
        "brand": brand_info,
        "audio": audio_entries,
        "audio_inventory": build_audio_inventory(audio_entries),
        "request_sha": hashlib.sha256(request.encode("utf-8")).hexdigest()[:16],
    }
    manifest_path(edit_dir).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (ws / "INSTRUCTIONS.md").write_text(_instructions(manifest, request, ws), encoding="utf-8")
    return manifest


__all__ = [
    "AUDIO_EXTS",
    "CORE_AUDIO_CATEGORIES",
    "CREATIVE_DIRNAME",
    "GOOGLE_FONTS_OFL_CATALOG",
    "PREFERRED_USER_SFX_KEYWORDS",
    "PROJECT_AUDIO_SUBDIRS",
    "REMOTION_CONTRACT_DIRNAME",
    "REMOTION_CONTRACT_FILES",
    "USER_FONTS_DIR_ENV",
    "USER_SFX_DIR_ENV",
    "build_audio_inventory",
    "build_workspace",
    "clean_timeline_transcript",
    "creative_dir",
    "expected_execution_contract_hashes",
    "file_sha",
    "file_sha256",
    "load_manifest",
    "manifest_path",
    "stage_audio_assets",
    "stage_fonts",
    "workspace_dir",
]
