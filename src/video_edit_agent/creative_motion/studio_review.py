"""Remotion Studio as the user's visual review surface.

`studio review` starts Remotion Studio (the real thing, not a custom frontend) on the project's own creative
workspace and its linked shared runtime, so the person can play, scrub, and look at motion, captions and
transitions in a browser BEFORE any expensive render.

What it deliberately does not do: render, install or download anything, or touch review state. Watching Studio
approves nothing; approval only ever comes from the user's own words in chat (see `review.py`). The only file it
writes is its own `studio_session.json` (pid, port, url) next to the creative state.
"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from video_edit_agent.core import temp_root as temp_mod
from video_edit_agent.creative_motion import runtime as runtime_mod
from video_edit_agent.creative_motion import shared_remotion as shared

SESSION_FILE = "studio_session.json"
LOG_FILE = "studio.log"
DEFAULT_PORT = 3000
ENTRY = "src/index.ts"


class StudioReviewError(RuntimeError):
    """Studio could not be started; the message is meant to be shown to the user."""


@dataclass
class StudioSession:
    url: str
    port: int
    pid: int
    reused: bool = False


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def pick_port(preferred: int | None = None) -> int:
    for p in ([preferred] if preferred else [DEFAULT_PORT]):
        if p and _port_free(p):
            return p
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False)
        return str(pid) in r.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def read_session(creative_dir: Path) -> StudioSession | None:
    try:
        d = json.loads((Path(creative_dir) / SESSION_FILE).read_text(encoding="utf-8"))
        return StudioSession(url=str(d["url"]), port=int(d["port"]), pid=int(d["pid"]))
    except (OSError, ValueError, KeyError):
        return None


def running_session(creative_dir: Path) -> StudioSession | None:
    """The Studio this project already started, if it is still up (so a second call reuses it)."""
    s = read_session(creative_dir)
    if s is not None and _port_open(s.port) and _pid_alive(s.pid):
        return StudioSession(s.url, s.port, s.pid, reused=True)
    return None


def _write_session(creative_dir: Path, s: StudioSession) -> None:
    Path(creative_dir).mkdir(parents=True, exist_ok=True)
    (Path(creative_dir) / SESSION_FILE).write_text(
        json.dumps({"url": s.url, "port": s.port, "pid": s.pid, "started": time.time()}, indent=2), encoding="utf-8",
    )


def command(workspace: Path, port: int, *, remotion_cli: Path) -> list[str]:
    """The Studio command line. `--no-open`: this product decides whether a browser is opened, never Remotion."""
    return [str(remotion_cli), "studio", ENTRY, "--port", str(port), "--no-open"]


def start(
    workspace: Path, creative_dir: Path, *, temp: temp_mod.TempRoot, port: int | None = None,
    wait_s: float = 120.0, popen=subprocess.Popen, port_open=_port_open, sleep=time.sleep,
) -> StudioSession:
    """Starts Remotion Studio for the workspace (detached) and returns its local URL once it answers.

    Needs the runtime to be ready already (Remotion linked into the workspace); it never installs anything."""
    ws = Path(workspace)
    again = running_session(creative_dir)
    if again is not None:
        return again
    try:
        rt = runtime_mod.require_ready(ws)
    except runtime_mod.StudioUnavailable as exc:
        raise StudioReviewError(str(exc)) from exc
    if shared.link_kind(ws) == "none" or rt.remotion_cli is None:
        raise StudioReviewError(
            "Remotion is not linked into this workspace. Run `videoedit studio relink <video>` (or "
            "`videoedit studio install <video> --approve` once for a new machine); nothing is installed here."
        )
    chosen = pick_port(port)
    env = temp_mod.subprocess_env(temp)  # a copy: TEMP/TMP and the caches for the child only
    log_path = Path(creative_dir) / LOG_FILE
    Path(creative_dir).mkdir(parents=True, exist_ok=True)
    kwargs: dict = {"cwd": str(ws), "env": env, "stdin": subprocess.DEVNULL}
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        kwargs["start_new_session"] = True
    with open(log_path, "wb") as log:
        proc = popen(command(ws, chosen, remotion_cli=rt.remotion_cli), stdout=log, stderr=subprocess.STDOUT, **kwargs)
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if port_open(chosen):
            session = StudioSession(f"http://localhost:{chosen}", chosen, int(proc.pid))
            _write_session(creative_dir, session)
            return session
        if proc.poll() is not None:
            tail = ""
            try:
                tail = log_path.read_text(encoding="utf-8", errors="replace")[-1200:]
            except OSError:
                pass
            raise StudioReviewError(f"Remotion Studio exited before it was ready.\n{tail}".rstrip())
        sleep(0.5)
    raise StudioReviewError(f"Remotion Studio did not answer on port {chosen} within {int(wait_s)} s (see {log_path}).")


def stop(creative_dir: Path) -> bool:
    """Stops the Studio this project started. True when something was stopped."""
    s = read_session(creative_dir)
    if s is None:
        return False
    stopped = False
    if _pid_alive(s.pid):
        if sys.platform == "win32":
            r = subprocess.run(["taskkill", "/PID", str(s.pid), "/T", "/F"], capture_output=True, text=True, check=False)
            stopped = r.returncode == 0
        else:
            try:
                os.killpg(os.getpgid(s.pid), signal.SIGTERM)
                stopped = True
            except OSError:
                stopped = False
    try:
        (Path(creative_dir) / SESSION_FILE).unlink()
    except OSError:
        pass
    return stopped


__all__ = [
    "LOG_FILE", "SESSION_FILE", "StudioReviewError", "StudioSession", "command", "pick_port", "read_session",
    "running_session", "start", "stop",
]
