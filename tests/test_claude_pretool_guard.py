"""Unit tests for the Claude Code PreToolUse guard (`scripts/claude_pretool_guard.py`).

Verifies that:
1. `.claude/settings.json` wires `scripts/claude_pretool_guard.py` as a `PreToolUse`
   hook matching `Write`, `Edit`, and `Bash`.
2. Legitimate `videoedit studio` CLI commands and Remotion TSX authoring in
   `edit/creative/workspace/src/` are allowed (exit 0).
3. Custom render scripts (`render.py`, `render_script.py`) and ad-hoc video builders
   (`cv2.VideoWriter`, `moviepy`, `PIL` frame synthesis, direct `npx remotion render`)
   are rejected immediately with exit code 2 and clear English guidance on stderr.
4. `videoedit studio render` and `videoedit full-review render` are rejected (exit 2)
   before a `videoedit studio preview` / `review_state.json` marker exists, and
   allowed (exit 0) once the preview/approval marker exists.
5. Reading, listing, copying, or writing neighboring/external video project folders
   (e.g. `video 3`) outside the target video directory and repository is rejected (exit 2).
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GUARD_SCRIPT = REPO_ROOT / "scripts" / "claude_pretool_guard.py"
SETTINGS_FILE = REPO_ROOT / ".claude" / "settings.json"


def _load_guard_module():
    spec = importlib.util.spec_from_file_location("claude_pretool_guard", GUARD_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["claude_pretool_guard"] = module
    spec.loader.exec_module(module)
    return module


guard = _load_guard_module()


def _run_guard_subprocess(
    payload: dict,
    *,
    extra_env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["CLAUDE_PROJECT_DIR"] = str(REPO_ROOT)
    # Isolate VIDEOEDIT_HOME by default unless caller overrides it.
    env.setdefault("VIDEOEDIT_HOME", str(REPO_ROOT / ".pytest_cache" / "_isolated_vea_home"))
    env.pop("VIDEOEDIT_TARGET_DIR", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(GUARD_SCRIPT)],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(cwd or REPO_ROOT),
        env=env,
        timeout=15,
        check=False,
    )


def _setup_video_project(base: Path, name: str = "video 5") -> tuple[Path, Path]:
    proj = base / name
    (proj / "brand").mkdir(parents=True, exist_ok=True)
    (proj / "refs").mkdir(parents=True, exist_ok=True)
    (proj / "edit" / "creative" / "workspace" / "src").mkdir(parents=True, exist_ok=True)
    video = proj / "main-video_cut.mp4"
    video.write_bytes(b"fake-mp4")
    return proj, video


def test_claude_settings_json_wires_pretool_guard_for_write_edit_bash(tmp_path: Path):
    assert SETTINGS_FILE.is_file(), ".claude/settings.json must exist"
    doc = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    pre_hooks = doc.get("hooks", {}).get("PreToolUse", [])
    assert isinstance(pre_hooks, list) and pre_hooks, "PreToolUse hooks must be configured"

    matched_tools = {"Write": False, "Edit": False, "Bash": False}
    commands: list[str] = []
    for entry in pre_hooks:
        matcher = str(entry.get("matcher", ""))
        for tool in list(matched_tools):
            if re.search(f"^(?:{matcher})$", tool):
                matched_tools[tool] = True
        for hook_item in entry.get("hooks", []):
            if hook_item.get("type") == "command":
                commands.append(str(hook_item.get("command", "")))

    assert all(matched_tools.values()), f"Expected Write, Edit, Bash matchers; got {matched_tools}"
    assert any("scripts/claude_pretool_guard.py" in cmd for cmd in commands)

    # Execute the exact hook command from `.claude/settings.json` via shell on a render.py attempt.
    proj, _ = _setup_video_project(tmp_path)
    hook_cmd = next(cmd for cmd in commands if "scripts/claude_pretool_guard.py" in cmd)
    env = dict(os.environ)
    env["CLAUDE_PROJECT_DIR"] = str(REPO_ROOT)
    env["VIDEOEDIT_TARGET_DIR"] = str(proj)
    proc = subprocess.run(
        hook_cmd,
        input=json.dumps({
            "hook_event_name": "PreToolUse",
            "cwd": str(proj),
            "tool_name": "Write",
            "tool_input": {
                "file_path": str(proj / "edit" / "render.py"),
                "content": "print('bypass')",
            },
        }),
        capture_output=True,
        text=True,
        encoding="utf-8",
        shell=True,
        cwd=str(proj),
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 2
    assert "BLOCKED" in proc.stderr and "Remotion TSX" in proc.stderr


def test_allows_remotion_tsx_and_videoedit_studio_workflow(tmp_path: Path):
    proj, video = _setup_video_project(tmp_path)
    tsx_file = proj / "edit" / "creative" / "workspace" / "src" / "Main.tsx"
    tsx_content = (
        "import React from 'react';\n"
        "import {AbsoluteFill, Audio, interpolate, spring, staticFile, useCurrentFrame} from 'remotion';\n"
        "export const Main: React.FC = () => {\n"
        "  const frame = useCurrentFrame();\n"
        "  const opacity = interpolate(frame, [0, 15], [0, 1]);\n"
        "  return <AbsoluteFill style={{opacity}}><Audio src={staticFile('clean.mp4')} /></AbsoluteFill>;\n"
        "};\n"
    )

    write_res = _run_guard_subprocess(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "tool_name": "Write",
            "tool_input": {"file_path": str(tsx_file), "content": tsx_content},
        },
        extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
    )
    assert write_res.returncode == 0, write_res.stderr

    edit_res = _run_guard_subprocess(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "tool_name": "Edit",
            "tool_input": {
                "file_path": str(tsx_file),
                "old_string": "[0, 15]",
                "new_string": "[0, 20]",
            },
        },
        extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
    )
    assert edit_res.returncode == 0, edit_res.stderr

    allowed_commands = [
        f'videoedit open "{proj}"',
        f'videoedit edit "{video}" --scope creative --request "اعمل مونتاج احترافي بنفس روح الريفرنس"',
        f'videoedit studio refs "{video}"',
        f'videoedit studio compile-brief "{video}"',
        f'videoedit studio check-brief "{video}"',
        f'videoedit studio assets "{video}"',
        f'videoedit studio lint "{video}"',
        f'videoedit studio preview "{video}"',
        f'videoedit studio review "{video}"',
    ]
    for cmd in allowed_commands:
        res = _run_guard_subprocess(
            {
                "hook_event_name": "PreToolUse",
                "cwd": str(REPO_ROOT),
                "tool_name": "Bash",
                "tool_input": {"command": cmd},
            },
            extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
        )
        assert res.returncode == 0, f"Expected allowed for {cmd!r}, got stderr: {res.stderr}"


@pytest.mark.parametrize(
    ("tool_name", "rel_path", "code_snippet"),
    [
        ("Write", "edit/render.py", "import subprocess\nprint('render')\n"),
        ("Write", "render_script.py", "print('custom render')\n"),
        ("Edit", "edit/render_script.py", "os.system('ffmpeg -i in.mp4 out.mp4')"),
        ("Write", "scratch_builder.py", "import cv2\nwriter = cv2.VideoWriter('out.mp4', 0, 30, (1080, 1920))\n"),
        ("Write", "builder_mp.py", "from moviepy.editor import VideoFileClip, CompositeVideoClip\n"),
        ("Edit", "frame_loop.py", "from PIL import Image, ImageDraw, ImageFont\n"),
    ],
)
def test_rejects_external_render_scripts_and_video_libraries_on_write_and_edit(
    tmp_path: Path, tool_name: str, rel_path: str, code_snippet: str,
):
    proj, _ = _setup_video_project(tmp_path)
    # Place `scratch_builder.py` / `builder_mp.py` / `frame_loop.py` inside a neutral dir under proj
    # AND test root-level scripts outside `src/video_edit_agent/` as well.
    target_path = (
        (REPO_ROOT / "scratch" / rel_path)
        if rel_path in {"scratch_builder.py", "builder_mp.py", "frame_loop.py"}
        else (proj / rel_path)
    )
    tool_input = (
        {"file_path": str(target_path), "content": code_snippet}
        if tool_name == "Write"
        else {"file_path": str(target_path), "old_string": "x", "new_string": code_snippet}
    )
    res = _run_guard_subprocess(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "tool_name": tool_name,
            "tool_input": tool_input,
        },
        extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
    )
    assert res.returncode == 2
    assert "BLOCKED" in res.stderr
    assert "videoedit studio" in res.stderr or "Remotion TSX" in res.stderr


@pytest.mark.parametrize(
    "bad_cmd",
    [
        "python edit/render.py",
        "python render_script.py",
        'python -c "import cv2; w = cv2.VideoWriter(\'out.mp4\', 0, 30, (1080, 1920))"',
        'python -c "from moviepy.editor import VideoFileClip; VideoFileClip(\'a.mp4\')"',
        'python -c "from PIL import Image, ImageDraw; print(\'frames to ffmpeg out.mp4\')"',
        "npx remotion render src/index.ts Main out.mp4",
        "npx remotion studio src/index.ts",
    ],
)
def test_rejects_external_render_commands_on_bash(tmp_path: Path, bad_cmd: str):
    proj, _ = _setup_video_project(tmp_path)
    res = _run_guard_subprocess(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(proj),
            "tool_name": "Bash",
            "tool_input": {"command": bad_cmd},
        },
        extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
    )
    assert res.returncode == 2, f"Expected exit 2 for {bad_cmd!r}"
    assert "BLOCKED" in res.stderr


def test_blocks_render_before_preview_and_allows_after_preview_or_review_state(tmp_path: Path):
    proj, video = _setup_video_project(tmp_path)

    for render_cmd in (
        f'videoedit studio render "{video}"',
        f'videoedit studio render "{video}" --full-quality',
        f'videoedit full-review render "{video}"',
        f'python -m video_edit_agent studio render "{video}"',
    ):
        blocked = _run_guard_subprocess(
            {
                "hook_event_name": "PreToolUse",
                "cwd": str(REPO_ROOT),
                "tool_name": "Bash",
                "tool_input": {"command": render_cmd},
            },
            extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
        )
        assert blocked.returncode == 2, f"Expected exit 2 before preview for {render_cmd!r}"
        assert "videoedit studio preview" in blocked.stderr

    # A mere initialized `review.json` with `permission: null` does NOT satisfy the preview gate.
    review_json = proj / "edit" / "creative" / "review.json"
    review_json.write_text(
        json.dumps({"version": 1, "full": {"permission": None}}),
        encoding="utf-8",
    )
    still_blocked = _run_guard_subprocess(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "tool_name": "Bash",
            "tool_input": {"command": f'videoedit studio render "{video}"'},
        },
        extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
    )
    assert still_blocked.returncode == 2

    # Once `videoedit studio preview` writes `studio_preview.json` (or `studio_session.json`), render is allowed.
    preview_marker = proj / "edit" / "creative" / "studio_preview.json"
    preview_marker.write_text(
        json.dumps({"url": "http://localhost:3000", "port": 3000}),
        encoding="utf-8",
    )
    allowed_studio = _run_guard_subprocess(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "tool_name": "Bash",
            "tool_input": {"command": f'videoedit studio render "{video}"'},
        },
        extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
    )
    assert allowed_studio.returncode == 0, allowed_studio.stderr

    # Also verify `review_state.json` satisfies the gate when `studio_preview.json` is absent.
    preview_marker.unlink()
    review_state = proj / "edit" / "review" / "review_state.json"
    review_state.parent.mkdir(parents=True, exist_ok=True)
    review_state.write_text(json.dumps({"ready_for_final_render": True}), encoding="utf-8")

    allowed_full = _run_guard_subprocess(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "tool_name": "Bash",
            "tool_input": {"command": f'videoedit full-review render "{video}"'},
        },
        extra_env={"VIDEOEDIT_TARGET_DIR": str(proj)},
    )
    assert allowed_full.returncode == 0, allowed_full.stderr


def test_blocks_reading_or_copying_neighboring_video_projects(tmp_path: Path):
    projects_root = tmp_path / "Video Projects"
    target_proj, _ = _setup_video_project(projects_root, "video 5")
    sibling_proj, _ = _setup_video_project(projects_root, "video 3")
    sibling_logo = sibling_proj / "brand" / "logo.png"
    sibling_logo.write_bytes(b"png")

    # 1. Bash reading/copying from sibling `video 3` when target is `video 5`.
    for cmd in (
        f'cp "{sibling_logo}" "{target_proj / "brand" / "logo.png"}"',
        f'cat "{sibling_proj / "main-video_cut.mp4"}"',
        'cp "../video 3/brand/logo.png" "./brand/logo.png"',
        "ls ..",
    ):
        res = _run_guard_subprocess(
            {
                "hook_event_name": "PreToolUse",
                "cwd": str(target_proj),
                "tool_name": "Bash",
                "tool_input": {"command": cmd},
            },
            extra_env={"VIDEOEDIT_TARGET_DIR": str(target_proj)},
        )
        assert res.returncode == 2, f"Expected sibling access blocked for {cmd!r}"
        assert "BLOCKED" in res.stderr

    # 2. Write / Edit targeting sibling project `video 3`.
    write_sibling = _run_guard_subprocess(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "tool_name": "Write",
            "tool_input": {
                "file_path": str(sibling_proj / "edit" / "creative" / "brief.md"),
                "content": "# wrong project",
            },
        },
        extra_env={"VIDEOEDIT_TARGET_DIR": str(target_proj)},
    )
    assert write_sibling.returncode == 2
    assert "BLOCKED" in write_sibling.stderr

    # 3. Even without VIDEOEDIT_TARGET_DIR, cross-project Bash copy touching two projects is blocked.
    cross_unpinned = guard.evaluate_hook(
        {
            "hook_event_name": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "tool_name": "Bash",
            "tool_input": {
                "command": f'cp "{sibling_logo}" "{target_proj / "brand" / "copied.png"}"',
            },
        },
        env={"VIDEOEDIT_HOME": str(tmp_path / "empty_home")},
        repo_root=REPO_ROOT,
    )
    assert not cross_unpinned.allowed
    assert "Cross-project" in cross_unpinned.reason
