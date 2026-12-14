"""Lightweight Claude Code PreToolUse guard enforcing the videoedit studio pipeline.

Configured in `.claude/settings.json` on `Write`, `Edit`, and `Bash` tools.
Immediately rejects (exit code 2 + clear English guidance on stderr) attempts to:

1. Create, edit, or execute external/ad-hoc video render scripts (`render.py`,
   `render_script.py`, etc.) or call `cv2.VideoWriter`, `moviepy`, or `PIL` to
   build/composite video instead of `videoedit studio` and Remotion TSX.
2. Run `videoedit studio render` or `videoedit full-review render` before an
   interactive browser preview (`videoedit studio preview`) / review state marker
   exists (`studio_session.json`, `studio_preview.json`, or `review_state.json`).
3. Read, list, copy, or modify neighboring/external video project folders outside
   the target video directory and the `video-edit-agent` repository directory.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

FORBIDDEN_RENDER_SCRIPT_RE = re.compile(
    r"^(?:"
    r"render(?:_[a-z0-9_-]+)?|"
    r"[a-z0-9_-]+_render|"
    r"(?:make|build|compose|export|custom)_video(?:_[a-z0-9_-]+)?|"
    r"video_render(?:_[a-z0-9_-]+)?"
    r")\.(?:py|sh|ps1|bat|cmd|js|mjs|cjs)$",
    re.IGNORECASE,
)

FORBIDDEN_VIDEO_API_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bcv2\s*\.\s*VideoWriter\b"), "cv2.VideoWriter"),
    (re.compile(r"\bVideoWriter_fourcc\b"), "cv2.VideoWriter_fourcc"),
    (re.compile(r"\b(?:from|import)\s+moviepy\b"), "moviepy"),
    (
        re.compile(
            r"\b(?:VideoFileClip|CompositeVideoClip|ImageSequenceClip|ColorClip)\s*\("
        ),
        "moviepy clip builder",
    ),
)

FORBIDDEN_ADHOC_FRAME_LIB_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bfrom\s+PIL\s+import\b"), "PIL (Pillow)"),
    (re.compile(r"\bimport\s+PIL\b"), "PIL (Pillow)"),
    (re.compile(r"\bPIL\s*\.\s*(?:Image|ImageDraw|ImageFont)\b"), "PIL (Pillow)"),
    (re.compile(r"\b(?:ImageDraw|ImageFont)\s*\.\s*(?:Draw|truetype)\b"), "PIL ImageDraw/ImageFont"),
    (re.compile(r"\bcv2\s*\.\s*VideoCapture\s*\("), "cv2.VideoCapture frame loop"),
)

DIRECT_REMOTION_BYPASS_RE = re.compile(
    r"(?:^|\s)(?:npx\s+)?remotion(?:\.cmd|\.exe)?\s+(render|studio)\b",
    re.IGNORECASE,
)

FFMPEG_LAVFI_FLAG_RE = re.compile(r"(?:^|\s)-f\s+lavfi\b", re.IGNORECASE)
FFMPEG_SYNTH_SFX_RE = re.compile(r"\b(?:aevalsrc|anoisesrc|sine)\b", re.IGNORECASE)
AUDIO_EXTS = frozenset({".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"})
REAL_SFX_SUBDIRS = frozenset({
    "sfx",
    "audio",
    "sound effect",
    "sound effects",
    "sound_effects",
    "music",
    "bgm",
})

BASH_TOKEN_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')
MSYS_DRIVE_RE = re.compile(r"^/([a-zA-Z])(?:/(.*))?$")
WINDOWS_DRIVE_RE = re.compile(r"^[a-zA-Z]:[/\\]")

# CLI options whose next token is free-form text/metadata rather than a project path.
TEXT_VALUE_FLAGS = frozenset({
    "-m",
    "--message",
    "--request",
    "--user-quote",
    "--reason",
    "--prompt",
    "--evidence",
    "--composition",
    "--moment",
    "--times",
    "--do",
    "--name",
    "--brand",
    "--format",
    "--user-request",
})

RENDER_OPTION_WITH_VALUE = frozenset({
    "--moment",
    "--start",
    "--end",
    "--frames",
    "--composition",
    "--files",
    "--version",
})

PREVIEW_MARKER_RELPATHS: tuple[str, ...] = (
    "creative/studio_session.json",
    "creative/studio_preview.json",
    "creative/preview_state.json",
    "creative/.preview_ready",
    ".preview_ready",
    "review/review_state.json",
    "creative/review_state.json",
    "review_state.json",
)

VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"})
PROJECT_SUBDIRS = frozenset({
    "edit",
    "brand",
    "brands",
    "refs",
    "references",
    "assets",
    "audio",
    "sfx",
    "sound effect",
    "sound effects",
    "sound_effects",
    "music",
    "bgm",
    "output",
    "renders",
    "cache",
    "scratch",
})

REPO_EXEMPT_PIL_SCRIPTS = frozenset({
    "build_user_guide.py",
    "arabic_acceptance.py",
    "arabic_asr_acceptance.py",
    "behind_subject_acceptance.py",
    "hyperframes_acceptance.py",
})


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    reason: str = ""


def _deny(reason: str) -> GuardDecision:
    return GuardDecision(allowed=False, reason=reason)


def _allow() -> GuardDecision:
    return GuardDecision(allowed=True, reason="")


def _is_windows_style(env: Mapping[str, str], repo_root: Path) -> bool:
    return os.name == "nt" or bool(WINDOWS_DRIVE_RE.match(str(repo_root))) or bool(env.get("SYSTEMROOT"))


def _normalize_path_str(raw: str, *, windows_style: bool) -> str:
    s = raw.strip()
    if windows_style:
        m = MSYS_DRIVE_RE.match(s)
        if m:
            drive = m.group(1).upper()
            rest = m.group(2) or ""
            return f"{drive}:/{rest}"
    return s


def _resolve_path(raw: str | Path, base_cwd: Path, *, windows_style: bool) -> Path:
    text = _normalize_path_str(str(raw), windows_style=windows_style)
    p = Path(text).expanduser()
    if not p.is_absolute():
        p = base_cwd / p
    try:
        return p.resolve(strict=False)
    except OSError:
        return Path(os.path.abspath(str(p)))


def _is_within(child: Path, parent: Path) -> bool:
    try:
        c = os.path.normcase(os.path.abspath(str(child)))
        p = os.path.normcase(os.path.abspath(str(parent)))
    except OSError:
        return False
    if c == p:
        return True
    prefix = p.rstrip("\\/") + os.sep
    return c.startswith(prefix)


def _is_within_any(child: Path, roots: list[Path] | tuple[Path, ...]) -> bool:
    return any(_is_within(child, r) for r in roots)


def _discover_repo_roots(
    explicit_repo: Path | None, env: Mapping[str, str],
) -> list[Path]:
    roots: list[Path] = []
    script_repo = Path(__file__).resolve().parent.parent
    candidates: list[Path] = []
    if explicit_repo is not None:
        candidates.append(Path(explicit_repo))
    env_dir = (env.get("CLAUDE_PROJECT_DIR") or "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(script_repo)

    for cand in candidates:
        try:
            resolved = cand.resolve(strict=False)
        except OSError:
            resolved = Path(os.path.abspath(str(cand)))
        if not any(_is_within(resolved, r) and _is_within(r, resolved) for r in roots):
            roots.append(resolved)
        # If running inside `<main_repo>/.claude/worktrees/<name>`, also include `<main_repo>`.
        parts_lower = [part.lower() for part in resolved.parts]
        for idx in range(len(parts_lower) - 2):
            if parts_lower[idx] == ".claude" and parts_lower[idx + 1] == "worktrees":
                main_root = Path(*resolved.parts[:idx])
                if not any(_is_within(main_root, r) and _is_within(r, main_root) for r in roots):
                    roots.append(main_root)
                break
    return roots


def _user_data_dir(env: Mapping[str, str]) -> Path:
    override = (env.get("VIDEOEDIT_HOME") or "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = env.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "video-edit-agent"


def _allowed_infrastructure_roots(
    env: Mapping[str, str], *, windows_style: bool,
) -> list[Path]:
    roots: list[Path] = []
    udir = _user_data_dir(env)
    roots.append(udir)

    data_env = (env.get("VIDEOEDIT_DATA_ROOT") or "").strip()
    if data_env:
        roots.append(Path(_normalize_path_str(data_env, windows_style=windows_style)).expanduser())
    else:
        cfg_file = udir / "data_root.json"
        if cfg_file.is_file():
            try:
                doc = json.loads(cfg_file.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and str(doc.get("data_root", "")).strip():
                    roots.append(Path(str(doc["data_root"]).strip()).expanduser())
            except (OSError, ValueError):
                pass

    home = Path.home()
    roots.extend([
        home / ".claude",
        Path(sys.prefix),
        Path(sys.base_prefix),
    ])

    if os.name == "nt":
        for var in ("SYSTEMROOT", "ProgramFiles", "ProgramFiles(x86)", "APPDATA"):
            val = (env.get(var) or os.environ.get(var) or "").strip()
            if val:
                roots.append(Path(val))
    else:
        for sys_dir in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/opt", "/etc", "/dev"):
            roots.append(Path(sys_dir))

    resolved: list[Path] = []
    for r in roots:
        try:
            resolved.append(r.resolve(strict=False))
        except OSError:
            resolved.append(Path(os.path.abspath(str(r))))
    return resolved


def _project_root_from_inside(path: Path) -> Path:
    """Normalize `<project>/{edit,brand,refs,...}/...` or `<project>/<file>` to `<project>`."""
    cur = path
    if cur.suffix or (cur.exists() and cur.is_file()):
        cur = cur.parent
    parts = list(cur.parts)
    lower_parts = [p.lower() for p in parts]
    for idx, part in enumerate(lower_parts):
        if part in PROJECT_SUBDIRS and idx >= 1:
            return Path(*parts[:idx])
    return cur


def _iter_user_text_chunks(obj: object) -> list[str]:
    """Extract user text strings recursively from a Claude transcript JSONL entry."""
    chunks: list[str] = []
    if isinstance(obj, str):
        if obj.strip():
            chunks.append(obj)
        return chunks
    if isinstance(obj, list):
        for item in obj:
            chunks.extend(_iter_user_text_chunks(item))
        return chunks
    if isinstance(obj, Mapping):
        if "message" in obj and isinstance(obj["message"], Mapping):
            content = obj["message"].get("content")
            if content is not None:
                chunks.extend(_iter_user_text_chunks(content))
                return chunks
        if "content" in obj:
            chunks.extend(_iter_user_text_chunks(obj["content"]))
            return chunks
        if "text" in obj and isinstance(obj["text"], str):
            chunks.append(obj["text"])
            return chunks
        for key, val in obj.items():
            if key in ("type", "role", "uuid", "parentUuid", "sessionId", "timestamp", "cwd"):
                continue
            chunks.extend(_iter_user_text_chunks(val))
    return chunks


def _candidate_paths_from_text(text: str, *, windows_style: bool) -> list[str]:
    """Return path-like strings in order of appearance (supports paths containing spaces)."""
    found: list[str] = []
    quoted_re = re.compile(
        r'"([A-Za-z]:[/\\][^"\r\n]+|/[a-zA-Z]/[^"\r\n]+|/[^"\r\n]+)"'
        r"|'([A-Za-z]:[/\\][^'\r\n]+|/[a-zA-Z]/[^'\r\n]+|/[^'\r\n]+)'"
    )
    for m in quoted_re.finditer(text):
        val = (m.group(1) or m.group(2) or "").strip()
        if val:
            found.append(val)

    unquoted_re = re.compile(
        r"(?:[A-Za-z]:[/\\][^\"'\r\n<>|*?;,]+|/[a-zA-Z]/[^\"'\r\n<>|*?;,]+)"
        if windows_style
        else r"(?:[A-Za-z]:[/\\][^\"'\r\n<>|*?;,]+|/[A-Za-z0-9_.-][^\"'\r\n<>|*?;,]*)"
    )
    for m in unquoted_re.finditer(text):
        span = m.group(0).strip().rstrip(".,;:!?)]}")
        if span:
            found.append(span)
    return found


def _resolve_existing_candidate(
    raw_cand: str,
    base_cwd: Path,
    repo_roots: list[Path],
    infra_roots: list[Path],
    *,
    windows_style: bool,
) -> Path | None:
    """Resolve `raw_cand` (shrinking trailing words if an unquoted path with spaces had prose after it)."""
    parts = raw_cand.split()
    max_shrink = min(len(parts), 12)
    for drop in range(max_shrink):
        piece = " ".join(parts[: len(parts) - drop]).strip().rstrip(".,;:!?)]}")
        if not piece:
            continue
        cand = _resolve_path(piece, base_cwd, windows_style=windows_style)
        if _is_within_any(cand, repo_roots) or _is_within_any(cand, infra_roots):
            continue
        if any(_is_within(r, cand) for r in repo_roots):
            continue
        if cand.exists():
            return _project_root_from_inside(cand)
    return None


def _extract_target_from_transcript(
    transcript_path: str | None,
    base_cwd: Path,
    repo_roots: list[Path],
    infra_roots: list[Path],
    *,
    windows_style: bool,
) -> tuple[Path | None, float | None]:
    """Scan the tail of the transcript in reverse and return `(latest_user_project_root, transcript_mtime)`."""
    if not transcript_path:
        return None, None
    tp = Path(transcript_path)
    if not tp.is_file():
        return None, None
    try:
        tx_mtime = tp.stat().st_mtime
        lines = tp.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None, None

    for line in reversed(lines[-500:]):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        role = entry.get("type") or (entry.get("message") or {}).get("role")
        if role != "user":
            continue
        chunks = _iter_user_text_chunks(entry)
        for chunk in reversed(chunks):
            candidates = _candidate_paths_from_text(chunk, windows_style=windows_style)
            for cand_str in reversed(candidates):
                resolved = _resolve_existing_candidate(
                    cand_str,
                    base_cwd,
                    repo_roots,
                    infra_roots,
                    windows_style=windows_style,
                )
                if resolved is not None:
                    return resolved, tx_mtime
    return None, tx_mtime


def _read_last_project(
    env: Mapping[str, str],
    base_cwd: Path,
    repo_roots: list[Path],
    *,
    windows_style: bool,
) -> tuple[Path | None, float | None]:
    last_file = _user_data_dir(env) / "last_project.json"
    if not last_file.is_file():
        return None, None
    try:
        mtime = last_file.stat().st_mtime
        doc = json.loads(last_file.read_text(encoding="utf-8"))
        folder = str(doc.get("folder", "")).strip() if isinstance(doc, dict) else ""
        if folder:
            resolved = _resolve_path(folder, base_cwd, windows_style=windows_style)
            if not _is_within_any(resolved, repo_roots):
                return _project_root_from_inside(resolved), mtime
    except (OSError, ValueError):
        pass
    return None, None


def _resolve_target_video_dir(
    payload: Mapping[str, object],
    env: Mapping[str, str],
    base_cwd: Path,
    repo_roots: list[Path],
    infra_roots: list[Path],
    *,
    windows_style: bool,
) -> tuple[Path | None, bool]:
    """Return `(target_video_dir, is_env_pinned)`.

    `is_env_pinned` is True ONLY when explicitly pinned via `VIDEOEDIT_TARGET_DIR` /
    `CLAUDE_TARGET_VIDEO_DIR` (e.g. isolation tests). Otherwise `videoedit open <single_dir>`
    is allowed to switch the active project.
    """
    for env_key in ("VIDEOEDIT_TARGET_DIR", "CLAUDE_TARGET_VIDEO_DIR"):
        raw = (env.get(env_key) or "").strip()
        if raw:
            resolved = _resolve_path(raw, base_cwd, windows_style=windows_style)
            return _project_root_from_inside(resolved), True

    # If cwd itself is inside a video folder outside the repo and infra roots, track it.
    if (
        not _is_within_any(base_cwd, repo_roots)
        and not _is_within_any(base_cwd, infra_roots)
        and not any(_is_within(r, base_cwd) for r in repo_roots)
    ):
        return _project_root_from_inside(base_cwd), False

    transcript_path = payload.get("transcript_path")
    from_tx, tx_mtime = _extract_target_from_transcript(
        str(transcript_path) if isinstance(transcript_path, str) else None,
        base_cwd,
        repo_roots,
        infra_roots,
        windows_style=windows_style,
    )
    from_last, last_mtime = _read_last_project(
        env,
        base_cwd,
        repo_roots,
        windows_style=windows_style,
    )

    if from_tx is not None and from_last is not None:
        if last_mtime is not None and tx_mtime is not None and last_mtime > tx_mtime:
            return from_last, False
        return from_tx, False
    if from_tx is not None:
        return from_tx, False
    if from_last is not None:
        return from_last, False

    return None, False


def _split_shell_segments(command: str) -> list[str]:
    """Split a shell command on `;`, `&&`, `||`, `|`, and newlines outside quotes."""
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if command[i : i + 2] in ("&&", "||"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf.clear()
                i += 2
                continue
            if ch in (";", "|", "\n", "\r"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf.clear()
                i += 1
                continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return segments


def _tokenize_shell(segment: str) -> list[str]:
    tokens: list[str] = []
    for m in BASH_TOKEN_RE.finditer(segment):
        tok = m.group(1) if m.group(1) is not None else (
            m.group(2) if m.group(2) is not None else (m.group(3) or "")
        )
        if tok != "":
            tokens.append(tok)
    return tokens


def _is_forbidden_render_filename(path: Path, repo_roots: list[Path]) -> bool:
    name = path.name
    if not FORBIDDEN_RENDER_SCRIPT_RE.match(name):
        return False
    # Allow internal repo modules like `pillow_renderer.py` (note: ends with `_renderer.py`,
    # which already does not match `*_render.py`, kept explicit for clarity).
    if _is_within_any(path, [r / "src" / "video_edit_agent" for r in repo_roots]):
        return name.lower() in {"render.py", "render_script.py"}
    return True


def _is_python_script_in_video_project(path: Path, repo_roots: list[Path]) -> bool:
    if path.suffix.lower() != ".py":
        return False
    return not _is_within_any(path, repo_roots)


def _check_file_write_or_edit(
    file_path: Path,
    added_text: str,
    *,
    repo_roots: list[Path],
    infra_roots: list[Path],
    target_video_dir: Path | None,
) -> GuardDecision:
    # Rule 3 check on destination path first.
    cross = _check_path_against_target(
        file_path,
        repo_roots=repo_roots,
        infra_roots=infra_roots,
        target_video_dir=target_video_dir,
    )
    if not cross.allowed:
        return cross

    in_repo_tests = _is_within_any(file_path, [r / "tests" for r in repo_roots])
    is_guard_self = any(
        _is_within(file_path, r / "scripts" / "claude_pretool_guard.py")
        and _is_within(r / "scripts" / "claude_pretool_guard.py", file_path)
        for r in repo_roots
    )

    # Rule 1a: Forbidden custom render script filenames (`render.py`, `render_script.py`, ...).
    if _is_forbidden_render_filename(file_path, repo_roots):
        return _deny(
            f"BLOCKED by claude_pretool_guard: Creating or modifying custom render script "
            f"'{file_path.name}' is strictly forbidden. Do not build videos with ad-hoc Python "
            f"or shell render scripts. Use 'videoedit edit <video> --scope creative' and author "
            f"compositions exclusively in Remotion TSX under 'edit/creative/workspace/src/' via "
            f"'videoedit studio'."
        )

    # Rule 1b: No ad-hoc `.py` scripts inside any external target video project or `edit/` folder.
    if _is_python_script_in_video_project(file_path, repo_roots):
        return _deny(
            f"BLOCKED by claude_pretool_guard: Writing Python script '{file_path}' inside a "
            f"video project directory is forbidden. All creative editing, motion graphics, "
            f"captions, and audio staging must go through 'videoedit studio' CLI commands and "
            f"Remotion TSX files ('edit/creative/workspace/src/*.tsx')."
        )

    if in_repo_tests or is_guard_self:
        return _allow()

    # Rule 1c: Forbidden video-building APIs (`cv2.VideoWriter`, `moviepy`, `PIL` frame builders).
    for pattern, label in FORBIDDEN_VIDEO_API_PATTERNS:
        if pattern.search(added_text):
            return _deny(
                f"BLOCKED by claude_pretool_guard: Direct video construction via '{label}' in "
                f"'{file_path.name}' is forbidden. Build and render creative videos exclusively "
                f"through 'videoedit studio' and Remotion TSX ('edit/creative/workspace/src/')."
            )

    in_repo_src = _is_within_any(file_path, [r / "src" / "video_edit_agent" for r in repo_roots])
    in_exempt_script = (
        _is_within_any(file_path, [r / "scripts" for r in repo_roots])
        and file_path.name in REPO_EXEMPT_PIL_SCRIPTS
    )
    if file_path.suffix.lower() == ".py" and not in_repo_src and not in_exempt_script:
        for pattern, label in FORBIDDEN_ADHOC_FRAME_LIB_PATTERNS:
            if pattern.search(added_text):
                return _deny(
                    f"BLOCKED by claude_pretool_guard: Ad-hoc frame/video synthesis using "
                    f"'{label}' in '{file_path.name}' is forbidden. Use 'videoedit studio' and "
                    f"Remotion TSX ('edit/creative/workspace/src/') instead."
                )

    return _allow()


def _check_path_against_target(
    candidate: Path,
    *,
    repo_roots: list[Path],
    infra_roots: list[Path],
    target_video_dir: Path | None,
) -> GuardDecision:
    if _is_within_any(candidate, repo_roots) or _is_within_any(candidate, infra_roots):
        return _allow()

    if target_video_dir is not None:
        if _is_within(candidate, target_video_dir):
            return _allow()
        # Listing the parent container of target_video_dir (e.g. `ls ..` / `dir "Video Projects"`).
        if _is_within(target_video_dir, candidate):
            return _deny(
                f"BLOCKED by claude_pretool_guard: Accessing or listing parent directory "
                f"'{candidate}' outside target video folder '{target_video_dir}' is forbidden "
                f"to prevent cross-project contamination. Work strictly inside "
                f"'{target_video_dir}' and the repository folder."
            )
        return _deny(
            f"BLOCKED by claude_pretool_guard: Accessing external/neighboring project path "
            f"'{candidate}' outside target video folder '{target_video_dir}' and the "
            f"'video-edit-agent' repository is forbidden. Do not read or copy files from "
            f"sibling video projects."
        )

    return _allow()


def _candidate_edit_dirs(
    target: Path | None, active_cwd: Path, target_video_dir: Path | None,
) -> list[Path]:
    dirs: list[Path] = []
    if target is not None:
        if target.suffix.lower() in VIDEO_EXTS or (target.exists() and target.is_file()):
            dirs.append(target.parent / "edit")
        elif (
            target.name.lower() == "edit"
            or (target / "creative").is_dir()
            or (target / "review").is_dir()
        ):
            dirs.append(target)
        else:
            dirs.append(target / "edit")
            dirs.append(target)
    else:
        if target_video_dir is not None:
            dirs.append(target_video_dir / "edit")
        if active_cwd.name.lower() == "edit":
            dirs.append(active_cwd)
        else:
            dirs.append(active_cwd / "edit")
    return dirs


def _has_preview_or_review_approval(edit_dirs: list[Path]) -> bool:
    for edit_dir in edit_dirs:
        for rel in PREVIEW_MARKER_RELPATHS:
            if (edit_dir / rel).is_file():
                return True
        review_json = edit_dir / "creative" / "review.json"
        if review_json.is_file():
            try:
                doc = json.loads(review_json.read_text(encoding="utf-8"))
                perm = (doc.get("full") or {}).get("permission") if isinstance(doc, dict) else None
                if isinstance(perm, dict) and str(perm.get("quote", "")).strip():
                    return True
            except (OSError, ValueError):
                pass
    return False


def _detect_videoedit_render_target(
    tokens: list[str],
    active_cwd: Path,
    *,
    windows_style: bool,
) -> tuple[str | None, Path | None]:
    """Detect `videoedit studio render` or `videoedit full-review render`.

    Returns `(subcommand_label, resolved_target_path_or_None)`; `(None, None)` if not a render call.
    """
    if any(t in ("-h", "--help") for t in tokens):
        return None, None

    lower = [t.lower() for t in tokens]
    is_videoedit = False
    start_idx = 0
    for idx, tok in enumerate(lower):
        base = Path(tok.replace("\\", "/")).name
        if base in ("videoedit", "videoedit.exe", "videoedit.cmd"):
            is_videoedit = True
            start_idx = idx + 1
            break
        if tok == "-m" and idx + 1 < len(lower) and lower[idx + 1].startswith("video_edit_agent"):
            is_videoedit = True
            start_idx = idx + 2
            break
    if not is_videoedit:
        return None, None

    rest = tokens[start_idx:]
    rest_low = [t.lower() for t in rest]
    render_kind: str | None = None
    arg_start = 0
    for idx in range(len(rest_low) - 1):
        if rest_low[idx] == "studio" and rest_low[idx + 1] == "render":
            render_kind = "videoedit studio render"
            arg_start = idx + 2
            break
        if rest_low[idx] == "full-review" and rest_low[idx + 1] == "render":
            render_kind = "videoedit full-review render"
            arg_start = idx + 2
            break

    if render_kind is None:
        return None, None

    target_raw: str | None = None
    skip_next = False
    for tok in rest[arg_start:]:
        if skip_next:
            skip_next = False
            continue
        if tok.startswith("-"):
            opt_name = tok.split("=", 1)[0].lower()
            if "=" not in tok and opt_name in RENDER_OPTION_WITH_VALUE:
                skip_next = True
            continue
        target_raw = tok
        break

    target_path = (
        _resolve_path(target_raw, active_cwd, windows_style=windows_style)
        if target_raw is not None
        else None
    )
    return render_kind, target_path


def _is_single_project_open_cmd(tokens: list[str]) -> bool:
    lower = [t.lower() for t in tokens]
    for idx, tok in enumerate(lower):
        base = Path(tok.replace("\\", "/")).name
        if base in ("videoedit", "videoedit.exe", "videoedit.cmd") and idx + 1 < len(lower):
            return lower[idx + 1] == "open"
        if (
            tok == "-m"
            and idx + 2 < len(lower)
            and lower[idx + 1].startswith("video_edit_agent")
            and lower[idx + 2] == "open"
        ):
            return True
    return False


def _looks_like_path_token(tok: str, *, windows_style: bool) -> bool:
    if not tok or tok.startswith("-"):
        return False
    if "://" in tok or tok.startswith("conversation://"):
        return False
    if tok in ("/dev/null", "NUL", "nul", "."):
        return False
    if tok == ".." or tok.startswith(("../", "..\\")):
        return True
    if "/../" in tok or "\\..\\" in tok:
        return True
    if WINDOWS_DRIVE_RE.match(tok):
        return True
    if windows_style and MSYS_DRIVE_RE.match(tok):
        return True
    if tok.startswith(("~/", "~\\")):
        return True
    if not windows_style and tok.startswith("/"):
        return True
    # Relative POSIX path on Windows only when starting with `/` and multiple components.
    return bool(tok.startswith("/") and tok.count("/") >= 2)


def _dir_has_real_audio_files(folder: Path) -> bool:
    if not folder.is_dir():
        return False
    try:
        for p in folder.rglob("*"):
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in AUDIO_EXTS:
                return True
    except OSError:
        return False
    return False


def _project_has_real_sfx(project_dir: Path | None, env: Mapping[str, str]) -> bool:
    """True when real audio/SFX files exist in the project, staged public/sfx, or VIDEOEDIT_USER_SFX_DIR."""
    if project_dir is not None and project_dir.is_dir():
        try:
            for child in project_dir.iterdir():
                if (
                    child.is_dir()
                    and child.name.lower() in REAL_SFX_SUBDIRS
                    and _dir_has_real_audio_files(child)
                ):
                    return True
        except OSError:
            pass
        for extra in (
            project_dir / "brand" / "sfx",
            project_dir / "brand" / "audio",
            project_dir / "edit" / "creative" / "workspace" / "public" / "sfx",
        ):
            if _dir_has_real_audio_files(extra):
                return True
    user_sfx_raw = (env.get("VIDEOEDIT_USER_SFX_DIR") or "").strip().strip('"').strip("'")
    return bool(user_sfx_raw and _dir_has_real_audio_files(Path(user_sfx_raw)))


def _check_ffmpeg_synth_sfx(
    seg: str,
    tokens: list[str],
    *,
    active_cwd: Path,
    repo_roots: list[Path],
    infra_roots: list[Path],
    target_video_dir: Path | None,
    env: Mapping[str, str],
    windows_style: bool,
) -> GuardDecision:
    """Block `ffmpeg -f lavfi` SFX synthesis (`aevalsrc`/`anoisesrc`/`sine`) when real SFX files exist.

    Explicitly exempts `anullsrc` (silence padding/concat).
    """
    first_name = Path(tokens[0].replace("\\", "/")).name.lower()
    if first_name not in ("ffmpeg", "ffmpeg.exe"):
        return _allow()
    if not FFMPEG_LAVFI_FLAG_RE.search(seg):
        return _allow()
    synth_match = FFMPEG_SYNTH_SFX_RE.search(seg)
    if synth_match is None:
        # Allows `anullsrc` (silence generation for padding/concat) and non-synth filters.
        return _allow()

    candidate_projects: list[Path] = []
    if target_video_dir is not None:
        candidate_projects.append(target_video_dir)
    if not _is_within_any(active_cwd, repo_roots) and not _is_within_any(active_cwd, infra_roots):
        candidate_projects.append(_project_root_from_inside(active_cwd))
    for tok in tokens[1:]:
        clean_tok = tok.lstrip("><|")
        if _looks_like_path_token(clean_tok, windows_style=windows_style):
            resolved = _resolve_path(clean_tok, active_cwd, windows_style=windows_style)
            if not _is_within_any(resolved, repo_roots) and not _is_within_any(resolved, infra_roots):
                candidate_projects.append(_project_root_from_inside(resolved))

    for proj in candidate_projects:
        if _project_has_real_sfx(proj, env):
            return _deny(
                f"BLOCKED by claude_pretool_guard: Synthesizing SFX with 'ffmpeg -f lavfi' "
                f"('{synth_match.group(0)}') inside project '{proj}' is forbidden when real SFX "
                f"files are available. Stage and use real audio assets via 'stage_audio_assets' "
                f"under 'edit/creative/workspace/public/sfx/' instead (silence padding via "
                f"'anullsrc' remains allowed)."
            )
    return _allow()


def _check_bash_command(
    command: str,
    *,
    base_cwd: Path,
    repo_roots: list[Path],
    infra_roots: list[Path],
    target_video_dir: Path | None,
    target_is_pinned: bool,
    env: Mapping[str, str],
    windows_style: bool,
) -> GuardDecision:
    if not command.strip():
        return _allow()

    # Rule 1 (Bash): Direct `npx remotion render` / `npx remotion studio` bypassing `videoedit studio`.
    m_remotion = DIRECT_REMOTION_BYPASS_RE.search(command)
    if m_remotion:
        action = m_remotion.group(1).lower()
        replacement = (
            "videoedit studio preview <video>"
            if action == "studio"
            else "videoedit studio render <video>"
        )
        return _deny(
            f"BLOCKED by claude_pretool_guard: Direct 'npx remotion {action}' is forbidden "
            f"because it bypasses the shared runtime and review gates. Run '{replacement}' instead."
        )

    segments = _split_shell_segments(command)
    active_cwd = base_cwd
    external_projects_seen: list[Path] = []

    for seg in segments:
        tokens = _tokenize_shell(seg)
        if not tokens:
            continue

        first_name = Path(tokens[0].replace("\\", "/")).name.lower()

        # Track `cd <dir>` across chained shell segments AND validate the target directory.
        if first_name in ("cd", "set-location", "pushd") and len(tokens) >= 2:
            cd_arg = next((t for t in tokens[1:] if not t.startswith("-")), None)
            if cd_arg:
                new_cwd = _resolve_path(cd_arg, active_cwd, windows_style=windows_style)
                cross = _check_path_against_target(
                    new_cwd,
                    repo_roots=repo_roots,
                    infra_roots=infra_roots,
                    target_video_dir=target_video_dir,
                )
                if not cross.allowed:
                    return cross
                active_cwd = new_cwd

        is_pytest_or_ruff = first_name in (
            "pytest",
            "pytest.exe",
            "ruff",
            "ruff.exe",
        ) or (
            first_name in ("python", "python.exe", "python3", "py")
            and len(tokens) >= 3
            and tokens[1] == "-m"
            and tokens[2] in ("pytest", "ruff")
        )
        is_git = first_name in ("git", "git.exe")

        # Rule 1 (Bash): Executing or redirecting to forbidden custom render scripts / APIs.
        if not is_pytest_or_ruff and not is_git:
            for tok in tokens:
                clean_tok = tok.lstrip(">|&")
                if not clean_tok or clean_tok.startswith("-"):
                    continue
                tok_name = Path(clean_tok.replace("\\", "/")).name
                if FORBIDDEN_RENDER_SCRIPT_RE.match(tok_name):
                    return _deny(
                        f"BLOCKED by claude_pretool_guard: Running or writing custom render "
                        f"script '{tok_name}' via Bash is strictly forbidden. Build and render "
                        f"creative edits exclusively with 'videoedit studio' and Remotion TSX "
                        f"inside 'edit/creative/workspace/src/'."
                    )

            is_python_exec = first_name in ("python", "python.exe", "python3", "py", "py.exe")
            if is_python_exec:
                for tok in tokens[1:]:
                    if tok.startswith("-"):
                        if tok == "-m":
                            break
                        continue
                    py_target = _resolve_path(tok, active_cwd, windows_style=windows_style)
                    if (
                        py_target.suffix.lower() == ".py"
                        and not _is_within_any(py_target, repo_roots)
                    ):
                        return _deny(
                            f"BLOCKED by claude_pretool_guard: Executing ad-hoc Python script "
                            f"'{py_target}' outside the repository is forbidden. Use 'videoedit' "
                            f"and 'videoedit studio' CLI commands instead."
                        )
                    break

                for pattern, label in FORBIDDEN_VIDEO_API_PATTERNS:
                    if pattern.search(seg):
                        return _deny(
                            f"BLOCKED by claude_pretool_guard: Inline Python invocation using "
                            f"'{label}' to build video is forbidden. Use 'videoedit studio' and "
                            f"Remotion TSX ('edit/creative/workspace/src/') instead."
                        )
                for pattern, label in FORBIDDEN_ADHOC_FRAME_LIB_PATTERNS:
                    if pattern.search(seg) and re.search(
                        r"\b(?:ffmpeg|rawvideo|\.mp4|VideoWriter|frames?)\b", seg, re.IGNORECASE
                    ):
                        return _deny(
                            f"BLOCKED by claude_pretool_guard: Inline Python frame/video "
                            f"rendering with '{label}' is forbidden. Use 'videoedit studio' and "
                            f"Remotion TSX ('edit/creative/workspace/src/') instead."
                        )

        # Rule 1d (Bash): Block `ffmpeg -f lavfi` SFX synthesis when real SFX files exist (exempt `anullsrc`).
        if not is_pytest_or_ruff and not is_git:
            sfx_decision = _check_ffmpeg_synth_sfx(
                seg,
                tokens,
                active_cwd=active_cwd,
                repo_roots=repo_roots,
                infra_roots=infra_roots,
                target_video_dir=target_video_dir,
                env=env,
                windows_style=windows_style,
            )
            if not sfx_decision.allowed:
                return sfx_decision

        # Rule 2 (Bash): Gate `videoedit studio render` and `videoedit full-review render`.
        render_kind, render_target = _detect_videoedit_render_target(
            tokens, active_cwd, windows_style=windows_style,
        )
        if render_kind is not None:
            edit_dirs = _candidate_edit_dirs(render_target, active_cwd, target_video_dir)
            if not _has_preview_or_review_approval(edit_dirs):
                checked = str(edit_dirs[0]) if edit_dirs else str(active_cwd / "edit")
                return _deny(
                    f"BLOCKED by claude_pretool_guard: '{render_kind}' cannot run before the "
                    f"interactive browser preview gate ('videoedit studio preview <video>') has "
                    f"been launched (no preview/review marker found under '{checked}', such as "
                    f"'creative/studio_session.json', 'creative/studio_preview.json', or "
                    f"'review/review_state.json'). Run 'videoedit studio preview <video>' first, "
                    f"share the http://localhost:<port> URL with the user, and wait for their "
                    f"review and explicit approval before rendering."
                )

        # Rule 3 (Bash): Block reading, listing, or copying neighboring/external video projects.
        allow_unpinned_open = (
            not target_is_pinned and _is_single_project_open_cmd(tokens)
        )
        skip_next = False
        for idx, tok in enumerate(tokens):
            if skip_next:
                skip_next = False
                continue
            if idx == 0:
                continue
            if tok in TEXT_VALUE_FLAGS:
                skip_next = True
                continue
            if any(tok.startswith(f"{flag}=") for flag in TEXT_VALUE_FLAGS):
                continue

            clean_tok = tok.lstrip("><|")
            if not _looks_like_path_token(clean_tok, windows_style=windows_style):
                continue

            # Explicit relative sibling traversal like `../video 3/...` when no target is set yet.
            norm_rel = clean_tok.replace("\\", "/")
            if (
                target_video_dir is None
                and (norm_rel == ".." or norm_rel.startswith("../"))
                and not _is_within_any(active_cwd, repo_roots)
            ):
                return _deny(
                    f"BLOCKED by claude_pretool_guard: Relative parent/sibling traversal "
                    f"'{clean_tok}' from '{active_cwd}' is forbidden. Do not list, read, or copy "
                    f"files from neighboring video project directories."
                )

            resolved = _resolve_path(clean_tok, active_cwd, windows_style=windows_style)
            if _is_within_any(resolved, repo_roots) or _is_within_any(resolved, infra_roots):
                continue

            if not allow_unpinned_open:
                cross = _check_path_against_target(
                    resolved,
                    repo_roots=repo_roots,
                    infra_roots=infra_roots,
                    target_video_dir=target_video_dir,
                )
                if not cross.allowed:
                    return cross

            proj_root = _project_root_from_inside(resolved)
            if not any(
                _is_within(proj_root, seen) or _is_within(seen, proj_root)
                for seen in external_projects_seen
            ):
                external_projects_seen.append(proj_root)

        if len(external_projects_seen) >= 2:
            first_p, second_p = external_projects_seen[0], external_projects_seen[1]
            return _deny(
                f"BLOCKED by claude_pretool_guard: Cross-project file access detected between "
                f"'{first_p}' and '{second_p}'. Reading or copying files across neighboring video "
                f"projects is strictly forbidden; work exclusively inside the single target video "
                f"folder and the repository."
            )

    return _allow()


def evaluate_hook(
    payload: Mapping[str, object],
    *,
    env: Mapping[str, str] | None = None,
    repo_root: Path | None = None,
) -> GuardDecision:
    """Evaluate a Claude Code `PreToolUse` JSON payload and return allow/deny decision."""
    eff_env = os.environ if env is None else env
    repo_roots = _discover_repo_roots(repo_root, eff_env)
    primary_repo = repo_roots[0]
    windows_style = _is_windows_style(eff_env, primary_repo)

    raw_cwd = str(payload.get("cwd") or os.getcwd())
    base_cwd = _resolve_path(raw_cwd, primary_repo, windows_style=windows_style)
    infra_roots = _allowed_infrastructure_roots(eff_env, windows_style=windows_style)
    target_video_dir, target_is_pinned = _resolve_target_video_dir(
        payload,
        eff_env,
        base_cwd,
        repo_roots,
        infra_roots,
        windows_style=windows_style,
    )

    tool_name = str(payload.get("tool_name") or "").strip()
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, Mapping):
        return _allow()

    if tool_name in ("Write", "Edit", "MultiEdit"):
        raw_path = str(tool_input.get("file_path") or tool_input.get("path") or "").strip()
        if not raw_path:
            return _allow()
        file_path = _resolve_path(raw_path, base_cwd, windows_style=windows_style)
        if tool_name == "Write":
            added = str(tool_input.get("content") or "")
        elif tool_name == "Edit":
            added = str(tool_input.get("new_string") or "")
        else:
            edits = tool_input.get("edits")
            parts = [
                str(item.get("new_string") or "")
                for item in (edits if isinstance(edits, list) else [])
                if isinstance(item, Mapping)
            ]
            added = "\n".join(parts)
        return _check_file_write_or_edit(
            file_path,
            added,
            repo_roots=repo_roots,
            infra_roots=infra_roots,
            target_video_dir=target_video_dir,
        )

    if tool_name == "Read":
        raw_path = str(tool_input.get("file_path") or tool_input.get("path") or "").strip()
        if not raw_path:
            return _allow()
        file_path = _resolve_path(raw_path, base_cwd, windows_style=windows_style)
        return _check_path_against_target(
            file_path,
            repo_roots=repo_roots,
            infra_roots=infra_roots,
            target_video_dir=target_video_dir,
        )

    if tool_name == "Bash":
        command = str(tool_input.get("command") or "")
        return _check_bash_command(
            command,
            base_cwd=base_cwd,
            repo_roots=repo_roots,
            infra_roots=infra_roots,
            target_video_dir=target_video_dir,
            target_is_pinned=target_is_pinned,
            env=eff_env,
            windows_style=windows_style,
        )

    return _allow()


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except ValueError:
        return 0
    if not isinstance(payload, Mapping):
        return 0

    decision = evaluate_hook(payload)
    if not decision.allowed:
        sys.stderr.write(decision.reason.rstrip() + "\n")
        sys.stderr.flush()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
