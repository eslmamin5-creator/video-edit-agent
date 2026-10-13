"""Remotion runtime detection and the one explicit install step.

Nothing here installs or downloads implicitly. A render needs: Node + npm, the workspace's installed
dependencies (`node_modules`), and a Chromium-family browser that is ALREADY on this machine (Remotion
would otherwise download one on first render, which this product does not allow unasked).
"""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from video_edit_agent.bootstrap.node import check_node

# Remotion's license has conditions that depend on who uses it. This product does not decide that.
LICENSING_NOTE = (
    "Remotion is source-available under its own license; some organizations need a paid company license. "
    "Check https://www.remotion.dev/docs/license for your situation. This tool does not decide it for you."
)

BROWSER_ENV_VARS = ("VIDEOEDIT_BROWSER", "REMOTION_BROWSER_EXECUTABLE")


class StudioUnavailable(RuntimeError):
    """The creative render runtime is not ready; the message says what is missing and how to fix it."""


@dataclass
class StudioRuntime:
    node: str | None = None
    npm: str | None = None
    remotion_cli: Path | None = None
    browser: str | None = None
    browser_source: str | None = None
    ffmpeg: bool = False
    problems: list[str] = field(default_factory=list)
    licensing_note: str = LICENSING_NOTE

    @property
    def ready(self) -> bool:
        return not self.problems

    def lines(self) -> list[str]:
        rows = [
            ("node", self.node or "NOT FOUND"),
            ("npm", self.npm or "NOT FOUND"),
            ("remotion", "installed" if self.remotion_cli else "not installed"),
            ("browser", f"{self.browser_source}" if self.browser else "NOT FOUND"),
            ("ffmpeg", "found" if self.ffmpeg else "NOT FOUND"),
        ]
        out = [f"{k.ljust(9)} {v}" for k, v in rows]
        out += [f"problem   {p}" for p in self.problems]
        out.append(f"license   {self.licensing_note}")
        return out


def _windows_browser_candidates() -> list[Path]:
    roots = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    rels = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
            r"Chromium\Application\chrome.exe"]
    return [Path(r) / rel for r in roots if r for rel in rels]


def find_browser(workspace: Path | None = None) -> tuple[str, str] | None:
    """(executable, where it came from) for an already-present Chromium-family browser, or None."""
    for var in BROWSER_ENV_VARS:
        val = os.environ.get(var)
        if val and Path(val).is_file():
            return val, f"${var}"
    if workspace is not None:
        for p in (Path(workspace) / "node_modules" / ".remotion").glob("**/chrome-headless-shell*"):
            if p.is_file() and p.suffix.lower() in ("", ".exe"):
                return str(p), "Remotion's own browser (already downloaded)"
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found, f"system browser ({name})"
    candidates: list[Path] = []
    if sys.platform == "win32":
        candidates = _windows_browser_candidates()
    elif sys.platform == "darwin":
        candidates = [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                      Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    for c in candidates:
        if c.is_file():
            return str(c), "system browser"
    return None


def _remotion_cli(workspace: Path) -> Path | None:
    bin_dir = Path(workspace) / "node_modules" / ".bin"
    for name in ("remotion.cmd", "remotion"):
        p = bin_dir / name
        if p.is_file():
            return p
    return None


def detect(workspace: Path | None = None) -> StudioRuntime:
    ns = check_node()
    rt = StudioRuntime(node=ns.node_version, npm=ns.npm_version, ffmpeg=shutil.which("ffmpeg") is not None)
    if not (ns.node_found and ns.npm_found and ns.remotion_ready):
        rt.problems.append("Node.js and npm are required (install Node LTS from https://nodejs.org).")
    if workspace is not None:
        rt.remotion_cli = _remotion_cli(workspace)
        if rt.remotion_cli is None:
            rt.problems.append("Remotion is not installed in the workspace: run `videoedit studio install <video> --approve`.")
    browser = find_browser(workspace)
    if browser is not None:
        rt.browser, rt.browser_source = browser
    else:
        rt.problems.append(
            "No Chrome/Chromium/Edge was found. Install one, or set VIDEOEDIT_BROWSER to its executable "
            "(Remotion would otherwise download a browser, which is not done automatically)."
        )
    if not rt.ffmpeg:
        rt.problems.append("FFmpeg is required and was not found.")
    return rt


def require_ready(workspace: Path) -> StudioRuntime:
    rt = detect(workspace)
    if not rt.ready:
        raise StudioUnavailable("Remotion runtime is not ready:\n- " + "\n- ".join(rt.problems))
    return rt


def install_dependencies(workspace: Path, *, approved: bool, timeout: float = 1800) -> str:
    """Makes Remotion available to the workspace. Large and networked, so it only runs when the user approved it.

    The packages are installed ONCE per toolchain version under the product data root and linked into the
    workspace (see `shared_remotion`); a workspace that already holds its own real node_modules keeps using it.
    Returns "shared" or "local"."""
    from video_edit_agent.creative_motion import shared_remotion as shared

    workspace = Path(workspace)
    if shared.link_kind(workspace) == "local" and _remotion_cli(workspace) is not None:
        return "local"
    tc = shared.toolchain_for(workspace)
    try:
        shared.install(tc, approved=approved, timeout=timeout)
        return shared.link_workspace(workspace, tc)
    except shared.SharedRuntimeError as exc:
        raise StudioUnavailable(str(exc)) from exc


__all__ = [
    "LICENSING_NOTE", "StudioRuntime", "StudioUnavailable", "detect", "find_browser", "install_dependencies",
    "require_ready",
]
