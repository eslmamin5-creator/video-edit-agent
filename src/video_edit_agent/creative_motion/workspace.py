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
from datetime import datetime, timezone
from pathlib import Path

from video_edit_agent import creative_motion as cm
from video_edit_agent.advanced.refs import (
    FONT_EXTS,
    IMAGE_EXTS,
    LOGO_EXTS,
    RefsInventory,
)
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
_SKIP_AUDIO_SCAN_DIRS = frozenset({"edit", "output", "renders", "cache"})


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


def stage_audio_assets(
    ws: Path,
    *,
    creative_dir: Path | None = None,
    sfx_dir: Path | None = None,
    brand_folder: Path | None = None,
    user_audio_files: list[Path] | None = None,
    project_root: Path | None = None,
    record_in_asset_manifest: bool = True,
) -> list[dict]:
    """Stage verified user, brand, and licensed SFX audio assets into `ws/public/sfx/`.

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
        except OSError:
            return
        if size > _MAX_BRAND_FILE_BYTES:
            return
        sha = file_sha(p)
        content_key = (size, sha)
        if content_key in seen_content:
            return
        seen_content.add(content_key)
        dest_name = _unique_sfx_dest_name(p, used_names_lower)
        _place(p, pub_sfx / dest_name)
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

    # 1. User-supplied audio files + optional project_root/sfx and project_root/audio
    for src in user_audio_files or []:
        _try_stage(Path(src), source="user_audio", license_label="user_supplied")
    if project_root is not None:
        pr = Path(project_root)
        for sub in ("sfx", "audio"):
            for p in _iter_audio_files(pr / sub, skip_dirs=_SKIP_AUDIO_SCAN_DIRS):
                _try_stage(p, source="user_audio", license_label="user_supplied")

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

    # 3. Licensed SFX registry entries (empty repo default stages nothing cleanly)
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
    if audio_entries:
        lines.append(
            f"- `public/sfx/`: {len(audio_entries)} staged audio asset(s). "
            "Pass an explicit `volume` prop on secondary `<Audio>` elements and preserve voice clarity above SFX/music:"
        )
        for a in audio_entries:
            lines.append(
                f"  - `{a['public']}` (source: `{a['source']}`, license: `{a['license']}`)"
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
        "Tools: `videoedit studio status|install|refs|compile-brief|check-brief|assets|preview|review|render|frames|matte|lint|moments <video>` (use `videoedit studio refs <video> [--use-gemini]` for reference analysis, `compile-brief|check-brief` for `../production_brief.md`, and `preview` before final render).",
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
        "request_sha": hashlib.sha256(request.encode("utf-8")).hexdigest()[:16],
    }
    manifest_path(edit_dir).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (ws / "INSTRUCTIONS.md").write_text(_instructions(manifest, request, ws), encoding="utf-8")
    return manifest


__all__ = [
    "AUDIO_EXTS",
    "CREATIVE_DIRNAME",
    "REMOTION_CONTRACT_DIRNAME",
    "REMOTION_CONTRACT_FILES",
    "build_workspace",
    "clean_timeline_transcript",
    "creative_dir",
    "expected_execution_contract_hashes",
    "file_sha",
    "file_sha256",
    "load_manifest",
    "manifest_path",
    "stage_audio_assets",
    "workspace_dir",
]
