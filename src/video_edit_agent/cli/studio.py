"""`videoedit studio ...`: the thin tools around the direct-Remotion creative workspace, and the
`--scope creative` entry point. The model does the creative work in `edit/creative/workspace/`; these
commands only stage inputs, render, extract frames, cut a subject matte and run technical checks."""
from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console

from video_edit_agent.core import temp_root as temp_mod
from video_edit_agent.core.project import ProjectPaths
from video_edit_agent.creative_motion import audio_check, tools, workspace
from video_edit_agent.creative_motion import frames as frames_mod
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import review as review_mod
from video_edit_agent.creative_motion import runtime as runtime_mod

app = typer.Typer(help="Direct Remotion creative workspace: clean video + references + brand, your own TSX.")
console = Console()


def _edit_dir(video: Path) -> Path:
    p = Path(video)
    return p if p.is_dir() else ProjectPaths.for_source(p).edit_dir


def _temp_root(edit_dir: Path) -> temp_mod.TempRoot:
    from video_edit_agent.core.config import AppConfig

    return temp_mod.resolve_temp_root(config=AppConfig.load(project_dir=edit_dir.parent), edit_dir=edit_dir)


def _need_workspace(video: Path) -> tuple[Path, dict]:
    edit_dir = _edit_dir(video)
    manifest = workspace.load_manifest(edit_dir)
    if manifest is None:
        console.print(f"[red]No creative workspace yet. Run: videoedit studio init {video}[/red]")
        raise typer.Exit(code=1)
    return edit_dir, manifest


def prepare_workspace(
    video: Path, *, request: str | None, offline: bool = False, brand: str | None = None,
    brand_path: Path | None = None, refs: Path | None = None, project: Path | None = None,
    do: str | None = None, cut_first: float = 0.0, cut_last: float = 0.0,
) -> dict:
    """Clean cut (the surgical path, reused as is) -> staged Remotion workspace. Returns the manifest."""
    from video_edit_agent.advanced.refs import discover_refs
    from video_edit_agent.brand.loader import BrandNotFoundError, resolve_brand_source
    from video_edit_agent.core import scope as scope_mod
    from video_edit_agent.core.config import AppConfig
    from video_edit_agent.core.project_context import find_project_root
    from video_edit_agent.core.scoped_edit import run_scoped_edit

    video = Path(video)
    cfg = AppConfig.load(project_dir=video.parent)
    ops = [o for o in (do or "").split(",") if o.strip()] or []
    cut_scope = scope_mod.EditScope.from_request(scope_mod.SURGICAL, ops, cut_first=cut_first, cut_last=cut_last)
    console.print("Preparing the clean video (pauses and retakes only) ...")
    result = run_scoped_edit(video, cut_scope, config=cfg, offline=offline, project_root=project)
    if result.final_output is None or result.edl is None:
        console.print(f"[red]{'; '.join(result.warnings) or 'the clean video could not be produced'}[/red]")
        raise typer.Exit(code=1)
    for w in result.warnings:
        console.print(f"[yellow]{w}[/yellow]")

    paths = ProjectPaths.for_source(video)
    root = find_project_root(video, project)
    loose = _loose_assets(video, root, paths.edit_dir)
    try:
        bsrc = resolve_brand_source(
            brand or cfg.brand, brand_path=brand_path, project_root=root, state_dir=paths.edit_dir,
            cache_dir=paths.cache_dir, loose_kit=loose.kit,
        )
    except BrandNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc

    edit_dir = paths.edit_dir
    existing = workspace.creative_dir(edit_dir) / "request.txt"
    if request is None and existing.is_file():
        request = existing.read_text(encoding="utf-8")
    workspace.creative_dir(edit_dir).mkdir(parents=True, exist_ok=True)
    inventory = discover_refs(root, refs)
    origins = _merge_loose_references(inventory, loose, edit_dir, explicit=refs is not None)
    return workspace.build_workspace(
        edit_dir=edit_dir, project_root=root, clean_video=result.final_output, edl=result.edl,
        transcript=result.transcript, request=request or "", refs=inventory,
        brand_source=bsrc, scoped_version=result.version, ref_origins=origins, documents=loose.scripts,
    )


class _Loose:
    """Loose files found beside the video / at the project root, already classified. Local paths only."""

    def __init__(self) -> None:
        self.references: list[Path] = []
        self.scripts: list[Path] = []
        self.kit = None


def _loose_assets(video: Path, root: Path, edit_dir: Path) -> _Loose:
    """Natural discovery for a simple folder: no `refs/` or `brand/` layout required. Top-level files only; the
    edit/output folders the product itself writes are never read back as references."""
    from video_edit_agent.advanced.refs import IMAGE_EXTS, discover_root_assets
    from video_edit_agent.brand import kit as kit_mod

    out = _Loose()
    folders: list[Path] = []
    for f in (Path(root), Path(video).parent):
        try:
            key = f.resolve()
        except OSError:
            continue
        if key not in [x.resolve() for x in folders] and key != Path(edit_dir).resolve():
            folders.append(f)
    files: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    for f in folders:
        found = discover_root_assets(f, exclude=[video])
        for p in found.references:
            if p.resolve() not in seen:
                seen.add(p.resolve())
                out.references.append(p)
        for p in found.scripts:
            if p.resolve() not in seen:
                seen.add(p.resolve())
                out.scripts.append(p)
        for p in found.brand_files:
            if p.resolve() in seen:
                continue
            seen.add(p.resolve())
            ext = p.suffix.lower()
            if p in found.logos:
                role = kit_mod.ROLE_LOGO
            elif p in found.fonts:
                role = kit_mod.ROLE_FONT
            elif p in found.palettes and ext in IMAGE_EXTS:
                role = kit_mod.ROLE_VISUAL
            else:
                role = kit_mod.ROLE_GUIDE
            files.append((p, role))
    if files:
        out.kit = kit_mod.kit_from_files(Path(root), files)
    return out


def _merge_loose_references(inventory, loose: _Loose, edit_dir: Path, *, explicit: bool) -> dict:
    """Adds loose root references to the inventory (de-duplicated, never from the edit folder). Returns
    `{resolved path: provenance}` so the manifest can say where each reference came from, without paths."""
    from video_edit_agent.advanced.refs import GIF_EXTS, VIDEO_EXTS
    from video_edit_agent.advanced.refs import IMAGE_EXTS as REF_IMAGES

    origins: dict[str, str] = {}
    edit_resolved = Path(edit_dir).resolve()
    from video_edit_agent.creative_motion.workspace import file_sha

    known = {p.resolve() for p in inventory.all_files}
    # the same picture copied into both `refs/` and the project root is one reference (compare content, not path)
    contents = {(p.stat().st_size, file_sha(p)) for p in inventory.all_files}
    for p in inventory.all_files:
        origins[str(p.resolve())] = "explicit" if explicit else "refs_folder"
    for p in loose.references:
        r = p.resolve()
        if r in known or edit_resolved in r.parents:
            continue
        key = (p.stat().st_size, file_sha(p))
        if key in contents:
            continue
        contents.add(key)
        ext = p.suffix.lower()
        if ext in GIF_EXTS:
            inventory.gifs.append(p)
        elif ext in VIDEO_EXTS:
            inventory.videos.append(p)
        elif ext in REF_IMAGES:
            inventory.images.append(p)
        else:
            continue
        known.add(r)
        origins[str(r)] = "loose_root"
    return origins


def print_handoff(video: Path, manifest: dict) -> None:
    edit_dir = _edit_dir(video)
    ws = workspace.workspace_dir(edit_dir)
    console.print(f"Creative workspace ready: {ws}")
    console.print(
        f"  clean video {manifest['clean']['duration_s']}s | references {len(manifest['references'])} | "
        f"brand {'yes' if manifest['brand'].get('present') else 'none'} | "
        f"creative-motion v{manifest['creative_motion']['creative_motion_version']}"
    )
    console.print(f"Next: pass the Discovery Gate (2-4 plain-language questions), read {ws / 'INSTRUCTIONS.md'}, "
                  f"write {workspace.creative_dir(edit_dir) / 'brief.md'}, build TSX in src/, and open the browser "
                  "preview with `videoedit studio preview` before any final render.")
    rt = runtime_mod.detect(ws)
    if not rt.ready:
        console.print("[yellow]Render runtime is not ready yet:[/yellow]")
        for p in rt.problems:
            console.print(f"  - {p}")


@app.command("init")
def init(
    video: Path = typer.Argument(..., exists=True, help="The source video."),
    request: str | None = typer.Option(None, "--request", help="What the user asked for, kept verbatim."),
    request_file: Path | None = typer.Option(None, "--request-file", help="Read the request from a file."),
    brand: str | None = typer.Option(None, "--brand"),
    brand_path: Path | None = typer.Option(None, "--brand-path"),
    refs: Path | None = typer.Option(None, "--refs"),
    project: Path | None = typer.Option(None, "--project"),
    offline: bool = typer.Option(False, "--offline"),
):
    """Create or refresh the creative workspace (clean cut, transcript, references, brand, guidance)."""
    text = Path(request_file).read_text(encoding="utf-8") if request_file else request
    manifest = prepare_workspace(
        video, request=text, offline=offline, brand=brand, brand_path=brand_path, refs=refs, project=project,
    )
    print_handoff(video, manifest)


@app.command("status")
def status(video: Path = typer.Argument(..., exists=True)):
    """Render runtime (Node, npm, Remotion, browser), what is staged, and stale previews."""
    edit_dir = _edit_dir(video)
    ws = workspace.workspace_dir(edit_dir)
    rt = runtime_mod.detect(ws if ws.is_dir() else None)
    for line in rt.lines():
        console.print(line)
    console.print(f"temp root {_temp_root(edit_dir).describe()}")
    if ws.is_dir():
        from video_edit_agent.creative_motion import shared_remotion

        info = shared_remotion.describe(ws)
        console.print(f"runtime   {info['kind']} (toolchain {info['toolchain']}, shared installed: {info['shared_installed']})")
    manifest = workspace.load_manifest(edit_dir)
    if manifest is None:
        console.print("workspace not initialised")
        return
    console.print(f"workspace creative-motion v{manifest['creative_motion']['creative_motion_version']}")
    stale = _stale_ids(edit_dir, manifest)
    console.print(f"stale previews: {', '.join(stale) if stale else 'none'}")


@app.command("install")
def install(
    video: Path = typer.Argument(..., exists=True),
    approve: bool = typer.Option(False, "--approve", help="Allow downloading Remotion's npm packages."),
):
    """Install the workspace's Remotion dependencies (large download; only with --approve)."""
    edit_dir, _ = _need_workspace(video)
    try:
        kind = runtime_mod.install_dependencies(workspace.workspace_dir(edit_dir), approved=approve)
    except runtime_mod.StudioUnavailable as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        raise typer.Exit(code=1) from exc
    from video_edit_agent.creative_motion import shared_remotion

    info = shared_remotion.record(workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir))
    console.print(f"Ready ({kind} runtime, toolchain {info['toolchain']}).")


@app.command("relink")
def relink(
    video: Path = typer.Argument(..., exists=True),
    apply: bool = typer.Option(False, "--apply", help="Do it. Without this the plan is only shown."),
):
    """Switch this workspace to the shared Remotion runtime (no download). The old node_modules stays recoverable."""
    from video_edit_agent.creative_motion import shared_remotion

    edit_dir, _ = _need_workspace(video)
    cdir, ws = workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir)
    plan = shared_remotion.plan_migration(ws, cdir)
    console.print(f"toolchain  {plan.toolchain}")
    console.print(f"workspace  node_modules is: {plan.previous}"
                  + (f" (remotion {plan.local_version})" if plan.local_version else ""))
    console.print(f"shared     remotion {plan.shared_version or 'not installed'}")
    for p in plan.problems:
        console.print(f"[red]problem   {p}[/red]")
    if plan.previous == "shared":
        console.print("Already using the shared runtime.")
        return
    if not plan.ok:
        raise typer.Exit(code=1)
    if not apply:
        where = "moved to <creative>/_runtime_backup/node_modules" if plan.previous == "directory" else "unlinked (its folder stays)"
        console.print(f"Plan: the current node_modules is {where}, then the shared runtime is linked. Re-run with --apply.")
        return
    try:
        shared_remotion.migrate_workspace(ws, cdir)
    except shared_remotion.SharedRuntimeError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    info = shared_remotion.record(cdir, ws)
    console.print(f"Linked to the shared runtime (toolchain {info['toolchain']}, kind {info['kind']}). Nothing was deleted.")


@app.command("snapshot")
def snapshot_cmd(
    video: Path = typer.Argument(..., exists=True),
    frames: str | None = typer.Option(
        None,
        "--frames",
        help="Optional comma-separated frame indices (e.g. '0,30,90,180,270') to override automatic 5-frame selection.",
    ),
    composition: str = typer.Option("Main", "--composition"),
    scale: float = typer.Option(0.5, "--scale", help="Render scale for fast QA stills (default 0.5)."),
    json_output: bool = typer.Option(False, "--json", help="Emit pure machine-readable JSON."),
):
    """Render 5 critical QA stills (single Remotion bundle + contact sheet) BEFORE `studio preview`."""
    edit_dir, _ = _need_workspace(video)
    cdir, ws = workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir)
    review_mod.write_displayed_captions(cdir)

    parsed_frames: list[int] | None = None
    if frames is not None:
        raw_parts = [x.strip() for x in frames.split(",") if x.strip()]
        if not raw_parts:
            console.print("[red]--frames cannot be empty[/red]")
            raise typer.Exit(code=2)
        try:
            parsed_frames = [int(x) for x in raw_parts]
        except ValueError as exc:
            console.print(f"[red]Invalid --frames value '{frames}': expected comma-separated integers.[/red]")
            raise typer.Exit(code=2) from exc

    try:
        res = tools.render_stills(
            ws,
            cdir,
            frames=parsed_frames,
            composition=composition,
            scale=scale,
            temp=_temp_root(edit_dir),
        )
    except (runtime_mod.StudioUnavailable, ValueError) as exc:
        if json_output:
            typer.echo(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if json_output:
        payload = {
            "ok": True,
            "out_dir": str(res.out_dir),
            "contact_sheet": str(res.contact_sheet),
            "frames": [
                {"frame": f, "time_s": t, "path": str(p)}
                for f, t, p in res.frames
            ],
        }
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    console.print(f"Snapshots contact sheet: {res.contact_sheet}")
    for f, t, p in res.frames:
        console.print(f"  f{f:05d}  {t:6.2f}s  {p}")


@app.command("review")
def review(
    video: Path = typer.Argument(..., exists=True),
    port: int | None = typer.Option(None, "--port", help="Preferred local port (default 3000, else a free one)."),
    open_browser: bool = typer.Option(False, "--open", help="Also open the page in your default browser."),
    stop: bool = typer.Option(False, "--stop", help="Stop the Studio this project started."),
):
    """Start Remotion Studio for this project's composition so the user can watch it in a browser BEFORE rendering.

    Starts a local server only: no render, no install, no change to any review or approval state."""
    from video_edit_agent.creative_motion import studio_review

    edit_dir, _ = _need_workspace(video)
    cdir, ws = workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir)
    if stop:
        console.print("Stopped." if studio_review.stop(cdir) else "No Studio was running for this project.")
        return
    try:
        session = studio_review.start(ws, cdir, temp=_temp_root(edit_dir), port=port)
    except studio_review.StudioReviewError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    try:
        import time as _time

        (cdir / "studio_preview.json").write_text(
            json.dumps({"url": session.url, "port": session.port, "previewed_at": _time.time()}, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass
    console.print(f"Remotion Studio {'is already running' if session.reused else 'is running'}: {session.url}")
    console.print("  Play, scrub the timeline, look at motion, captions and transitions.")
    console.print("  Watching this approves nothing: tell the agent what you think in chat.")
    console.print("  Stop it with: videoedit studio review <video> --stop")
    if open_browser:
        import webbrowser

        webbrowser.open(session.url)


@app.command("preview")
def preview(
    video: Path = typer.Argument(..., exists=True),
    port: int | None = typer.Option(None, "--port", help="Preferred local port (default 3000, else a free one)."),
    open_browser: bool = typer.Option(False, "--open", help="Also open the page in your default browser."),
    stop: bool = typer.Option(False, "--stop", help="Stop the Studio this project started."),
):
    """Interactive browser preview gate: launch Remotion Studio on localhost BEFORE any final render."""
    review(video=video, port=port, open_browser=open_browser, stop=stop)


def _current_hash(edit_dir: Path, manifest: dict, moment: dict) -> str:
    """The moment's dependency-scoped hash (its own sources, assets and the caption edits inside its range)."""
    return review_mod.moment_hash(
        workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir), manifest["clean"]["sha"], moment,
    )


def _stale_ids(edit_dir: Path, manifest: dict) -> list[str]:
    cdir = workspace.creative_dir(edit_dir)
    review_mod.sync(cdir, workspace.workspace_dir(edit_dir), manifest["clean"]["sha"])  # adopts legacy hashes
    data = moments_mod.load(cdir)
    return [
        str(m["id"]) for m in data["moments"] if moments_mod.is_stale(m, _current_hash(edit_dir, manifest, m))
    ]


@app.command("render")
def render(
    video: Path = typer.Argument(..., exists=True),
    moment: str | None = typer.Option(None, "--moment", help="Render this moment's range and record the preview."),
    start: float | None = typer.Option(None, "--start", help="Range start on the clean timeline (seconds)."),
    end: float | None = typer.Option(None, "--end"),
    full_quality: bool = typer.Option(False, "--full-quality", help="Full resolution instead of a half-size preview."),
    frames: int = typer.Option(6, "--frames", help="How many frames go on the contact sheet."),
    composition: str = typer.Option("Main", "--composition"),
    allow_silent: bool = typer.Option(False, "--allow-silent", help="This render is meant to have no audio (one-off)."),
    files: str | None = typer.Option(
        None, "--files",
        help="With --moment: comma list of workspace files (src/...) this moment depends on. Registers them so only "
             "changes to those files stale this moment.",
    ),
):
    """Render the whole video or a range, then extract frames and a contact sheet to look at."""
    edit_dir, manifest = _need_workspace(video)
    cdir, ws = workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir)
    data = moments_mod.load(cdir)
    m = None
    if moment is not None:
        m = moments_mod.find(data, moment)
        if m is None:
            console.print(f"[red]Unknown moment id: {moment}[/red]")
            raise typer.Exit(code=1)
        start, end = float(m["start"]), float(m["end"])
        if files is not None:
            m["files"] = sorted({f.strip().replace("\\", "/") for f in files.split(",") if f.strip()})
            moments_mod.save(cdir, data)
    review_mod.write_displayed_captions(cdir)  # compositions render the effective (approved) caption text
    name = f"moment-{moment}" if moment else (f"range-{start}-{end}" if start is not None else "full")
    out = cdir / "previews" / f"{name}.mp4"
    temp = _temp_root(edit_dir)
    console.print(f"Scratch folder: {temp.describe()}")
    try:
        tools.render(
            ws, out, start=start, end=end, composition=composition, preview=not full_quality, temp=temp,
            on_warning=lambda w: console.print(f"[yellow]{w}[/yellow]"),
        )
    except runtime_mod.StudioUnavailable as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc
    got, sheet = frames_mod.frames_and_sheet(out, cdir / "previews" / name, count=frames, prefix="frame")
    rel = lambda p: Path(p).relative_to(cdir).as_posix()
    if m is not None:
        moments_mod.record_preview(
            cdir, str(m["id"]), preview=rel(out), screenshots=[rel(sheet), *[rel(p) for _, p in got]],
            current_hash=_current_hash(edit_dir, manifest, m),
        )
    console.print(f"Preview: {out}")
    console.print(f"Contact sheet: {sheet}")
    for t, p in got:
        console.print(f"  {t:6.2f}s  {p}")
    try:
        audio = audio_check.check_render_audio(
            out, ws / "public" / "clean.mp4",
            allow_silent=allow_silent or audio_check.is_intentionally_silent(cdir),
            creative_dir=cdir,
        )
    except (RuntimeError, ValueError) as exc:
        console.print(f"[red]Could not verify the audio of the render: {exc}[/red]")
        raise typer.Exit(code=1) from exc
    if not audio.ok:
        for problem in audio.problems:
            console.print(f"[bold red]AUDIO: {problem}[/bold red]")
        raise typer.Exit(code=1)
    for warning in audio.warnings:
        console.print(f"AUDIO WARNING: {warning}", style="yellow", markup=False)
    if audio.intentionally_silent and not audio.has_audio:
        console.print("Audio: none (declared intentionally silent).")
    else:
        console.print(f"Audio: ok ({audio.audio_duration_s:.1f}s)" if audio.audio_duration_s else "Audio: ok")


@app.command("silent")
def silent(
    video: Path = typer.Argument(..., exists=True),
    off: bool = typer.Option(False, "--off", help="Remove the declaration: the render must have audio again."),
    reason: str = typer.Option("", "--reason", help="Why (kept in edit/creative/intent.json)."),
):
    """Declare this composition intentionally silent (no source speech expected in the render)."""
    edit_dir, _ = _need_workspace(video)
    cdir = workspace.creative_dir(edit_dir)
    audio_check.set_intentionally_silent(cdir, not off, reason)
    console.print("Audio is required again." if off else "Declared intentionally silent: renders will not need audio.")


@app.command("frames")
def frames_cmd(
    video: Path = typer.Argument(..., exists=True),
    file: Path | None = typer.Option(None, "--file", help="Any video (a preview, a reference). Default: the clean video."),
    count: int = typer.Option(6, "--count"),
    times: str | None = typer.Option(None, "--times", help="Comma list of seconds instead of an even spread."),
):
    """Representative frames + contact sheet of a video (a render, a reference, or the clean video)."""
    edit_dir, _ = _need_workspace(video)
    cdir = workspace.creative_dir(edit_dir)
    src = Path(file) if file else workspace.workspace_dir(edit_dir) / "public" / "clean.mp4"
    stamp = [float(x) for x in times.split(",") if x.strip()] if times else None
    try:
        got, sheet = frames_mod.frames_and_sheet(
            src, cdir / "frames" / src.stem, times=stamp, count=count, prefix="frame",
        )
    except frames_mod.FrameExtractionError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"Contact sheet: {sheet}")
    for t, p in got:
        console.print(f"  {t:6.2f}s  {p}")


@app.command("matte")
def matte(
    video: Path = typer.Argument(..., exists=True),
    start: float = typer.Option(..., "--start"),
    end: float = typer.Option(..., "--end"),
    name: str = typer.Option("subject", "--name"),
    width: int = typer.Option(
        tools.MATTE_DEFAULT_WIDTH, "--width",
        help="Cutout pixel width (0 = full canvas). Smaller is much faster; Remotion scales it to the canvas.",
    ),
    sample_fps: float | None = typer.Option(
        None, "--sample-fps",
        help="Mask sampling rate in fps (default: matches source_fps to prevent ghosting).",
    ),
    qa: bool = typer.Option(
        True, "--qa/--no-qa",
        help="Generate high-contrast edge QA sheet in edit/creative/qa/matte_<name>_edges.jpg.",
    ),
    allow_long_matte: bool = typer.Option(
        False, "--allow-long-matte",
        help="Allow matte clips longer than 10.0s (not recommended; risks ghosting and slow processing).",
    ),
):
    """Cut the speaker out of the clean video (alpha WebM in public/matte/) for use as a layer in your TSX."""
    edit_dir, _ = _need_workspace(video)
    ws = workspace.workspace_dir(edit_dir)
    try:
        res = tools.make_matte(
            ws, ws / "public" / "clean.mp4", ProjectPaths.for_source(Path(video)).cache_dir,
            start=start, end=end, name=name, width=width or None,
            sample_fps=sample_fps, generate_qa=qa, allow_long_matte=allow_long_matte,
        )
    except (runtime_mod.StudioUnavailable, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"Matte ready: staticFile(\"{res.public_name}\")  (covers {start}s..{end}s of the clean video)")
    if res.meta_path is not None:
        console.print(f"Matte metadata: {res.meta_path}")
    if res.qa_sheet_path is not None:
        console.print(f"Matte edge QA sheet: {res.qa_sheet_path}")


@app.command("refs")
def refs_cmd(
    video: Path = typer.Argument(..., exists=True),
    use_gemini: bool = typer.Option(
        False, "--use-gemini",
        help="Opt in to Gemini video analysis (requires GEMINI_API_KEY; falls back to local frames on failure).",
    ),
    check: bool = typer.Option(
        False, "--check",
        help="Validate existing edit/creative/reference_analysis.json against manifest references.",
    ),
    require_complete: bool = typer.Option(
        False, "--require-complete",
        help="With --check: treat pending_claude_review entries as validation errors.",
    ),
    frames: int = typer.Option(
        10, "--frames", min=1,
        help="Number of frames to extract per video reference for local analysis.",
    ),
    overwrite: bool = typer.Option(
        False, "--overwrite",
        help="Re-run analysis even when a completed entry for the same SHA-256 already exists.",
    ),
    json_output: bool = typer.Option(
        False, "--json",
        help="Emit pure machine-readable JSON.",
    ),
):
    """Prepare or validate durable reference analysis (edit/creative/reference_analysis.json + .md)."""
    from video_edit_agent.creative_motion import reference_analysis as ref_analysis_mod

    edit_dir, manifest = _need_workspace(video)
    cdir = workspace.creative_dir(edit_dir)
    refs = manifest.get("references", [])
    expected_ids = [str(r["id"]) for r in refs if isinstance(r, dict) and r.get("id")]
    json_path = ref_analysis_mod.analysis_json_path(cdir)
    md_path = ref_analysis_mod.analysis_md_path(cdir)

    if check:
        if not json_path.is_file():
            issues = (
                [ref_analysis_mod.ValidationIssue(
                    "error",
                    "missing-file",
                    "edit/creative/reference_analysis.json is missing; run `videoedit studio refs <video>` first.",
                )]
                if refs
                else []
            )
        else:
            doc = ref_analysis_mod.load_reference_analysis(cdir)
            issues = ref_analysis_mod.validate_reference_analysis(
                doc,
                expected_ref_ids=expected_ids or None,
                require_complete=require_complete,
            )
        has_errors = any(i.level == "error" for i in issues)
        issues_dicts = [
            {"level": i.level, "code": i.code, "message": ref_analysis_mod.redact_secrets(i.message)}
            for i in issues
        ]
        if json_output:
            payload = {
                "ok": not has_errors,
                "present": json_path.is_file(),
                "reference_count": len(refs),
                "issues": issues_dicts,
            }
            typer.echo(ref_analysis_mod.redact_secrets(json.dumps(payload, ensure_ascii=False, indent=2)))
        else:
            if not refs and not json_path.is_file():
                console.print("No references staged in this workspace; reference_analysis.json is not required.", markup=False)
            elif not issues_dicts:
                console.print("Reference analysis is valid.", markup=False)
            else:
                for item in issues_dicts:
                    style = "red" if item["level"] == "error" else "yellow"
                    console.print(f"{item['level']} {item['code']}: {item['message']}", style=style, markup=False)
        if has_errors:
            raise typer.Exit(code=1)
        return

    doc = ref_analysis_mod.prepare_reference_analysis(
        cdir,
        manifest,
        use_gemini=use_gemini,
        frame_count=frames,
        overwrite=overwrite,
    )
    if json_output:
        payload = {
            "version": doc.get("version"),
            "created_at": doc.get("created_at"),
            "json_path": str(json_path),
            "markdown_path": str(md_path) if md_path.is_file() else None,
            "reference_count": len(doc.get("references", [])),
            "references": doc.get("references", []),
        }
        typer.echo(ref_analysis_mod.redact_secrets(json.dumps(payload, ensure_ascii=False, indent=2)))
        return

    entries = doc.get("references", [])
    if not entries:
        console.print("No references staged in this workspace.", markup=False)
    for entry in entries:
        ref_id = entry.get("ref_id", "?")
        name = entry.get("name", "")
        kind = entry.get("kind", "")
        provider = entry.get("provider", "?")
        status_val = entry.get("status", "?")
        fallback = entry.get("fallback_reason")
        n_frames = len(entry.get("extracted_frames") or [])
        line = f"{ref_id} ({kind}, {name}): provider={provider} status={status_val} frames={n_frames}"
        if fallback:
            line += f" fallback_reason={fallback}"
        console.print(ref_analysis_mod.redact_secrets(line), markup=False)
        for lim in entry.get("limitations") or []:
            console.print(ref_analysis_mod.redact_secrets(f"  limitation: {lim}"), markup=False)
    console.print(ref_analysis_mod.redact_secrets(f"Saved JSON: {json_path}"), markup=False)
    if md_path.is_file():
        console.print(ref_analysis_mod.redact_secrets(f"Saved Markdown: {md_path}"), markup=False)


def _load_json_dict(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _extra_allowed_text(cdir: Path) -> str:
    parts: list[str] = []
    for extra in (cdir / "request.txt", cdir / "script.txt", cdir / "approved_text.txt"):
        if extra.is_file():
            try:
                parts.append(extra.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
    return "\n".join(parts)


@app.command("compile-brief")
def compile_brief_cmd(
    video: Path = typer.Argument(..., exists=True),
    beats_file: Path | None = typer.Option(
        None,
        "--beats-file",
        exists=True,
        help="Optional JSON file with beat definitions (a list of beats or an object with 'beats', 'title', 'creative_direction_summary').",
    ),
    overwrite: bool = typer.Option(
        False,
        "--overwrite",
        help="Overwrite an existing production_brief.md / production_brief.json.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Emit pure machine-readable JSON.",
    ),
):
    """Compile edit/creative/brief.md into beat-level edit/creative/production_brief.md (+ .json)."""
    from video_edit_agent.creative_motion import production_brief as pb_mod

    edit_dir, _ = _need_workspace(video)
    cdir = workspace.creative_dir(edit_dir)

    beats: list[dict] | None = None
    title: str | None = None
    creative_direction_summary: str | None = None
    status: str | None = None

    try:
        if beats_file is not None:
            raw = json.loads(Path(beats_file).read_text(encoding="utf-8"))
            if isinstance(raw, list):
                beats = raw
            elif isinstance(raw, dict):
                raw_beats = raw.get("beats")
                if not isinstance(raw_beats, list):
                    raise TypeError("beats-file JSON object must include a 'beats' list.")
                beats = raw_beats
                if raw.get("title") is not None:
                    title = str(raw["title"])
                if raw.get("creative_direction_summary") is not None:
                    creative_direction_summary = str(raw["creative_direction_summary"])
                if raw.get("status") is not None:
                    status = str(raw["status"])
            else:
                raise TypeError("beats-file JSON must be a list of beats or an object containing 'beats'.")

        doc = pb_mod.compile_production_brief(
            cdir,
            beats=beats,
            title=title,
            creative_direction_summary=creative_direction_summary,
            status=status,
            overwrite=overwrite,
        )
    except (FileNotFoundError, TypeError, ValueError, runtime_mod.StudioUnavailable) as exc:
        if json_output:
            typer.echo(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            console.print(str(exc), style="red", markup=False)
        raise typer.Exit(code=1) from exc

    md_path = pb_mod.production_brief_md_path(cdir)
    json_path = pb_mod.production_brief_json_path(cdir)
    if json_output:
        payload = {
            "ok": True,
            "status": doc.get("status"),
            "beat_count": len(doc.get("beats") or []),
            "markdown_path": str(md_path),
            "json_path": str(json_path) if json_path.is_file() else None,
            "production_brief": doc,
        }
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    console.print(
        f"Production brief compiled: status={doc.get('status', '?')} beats={len(doc.get('beats') or [])}",
        markup=False,
    )
    console.print(f"Saved Markdown: {md_path}", markup=False)
    if json_path.is_file():
        console.print(f"Saved JSON: {json_path}", markup=False)


@app.command("check-brief")
def check_brief_cmd(
    video: Path = typer.Argument(..., exists=True),
    require_complete: bool = typer.Option(
        True,
        "--require-complete/--allow-draft",
        help="Require status=complete and all beat fields populated (use --allow-draft to permit draft status).",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Emit pure machine-readable JSON.",
    ),
):
    """Validate edit/creative/production_brief.json against meta.json, transcript, references, and dialect guard."""
    from video_edit_agent.creative_motion import production_brief as pb_mod

    edit_dir, _ = _need_workspace(video)
    cdir = workspace.creative_dir(edit_dir)
    ws = workspace.workspace_dir(edit_dir)
    json_path = pb_mod.production_brief_json_path(cdir)
    md_path = pb_mod.production_brief_md_path(cdir)

    if not json_path.is_file():
        issues = [
            pb_mod.ValidationIssue(
                "error",
                "missing-file",
                "edit/creative/production_brief.json is missing; run `videoedit studio compile-brief <video>` first.",
            )
        ]
    else:
        doc = pb_mod.load_production_brief(cdir)
        meta = _load_json_dict(ws / "public" / "meta.json")
        transcript_doc = _load_json_dict(ws / "public" / "transcript.json")
        ref_doc = _load_json_dict(cdir / "reference_analysis.json")
        captions_raw = None
        for cpath in (ws / "public" / "captions.json", cdir / "caption_blocks.json"):
            if cpath.is_file():
                try:
                    captions_raw = json.loads(cpath.read_text(encoding="utf-8"))
                    break
                except (OSError, ValueError):
                    pass
        extra_text = _extra_allowed_text(cdir)
        issues = pb_mod.validate_production_brief(
            doc,
            meta=meta,
            transcript=transcript_doc,
            reference_analysis=ref_doc,
            captions=captions_raw,
            allowed_extra_text=extra_text,
            require_complete=require_complete,
        )

    has_errors = any(i.level == "error" for i in issues)
    issues_dicts = [i.as_dict() for i in issues]
    if json_output:
        payload = {
            "ok": not has_errors,
            "present": json_path.is_file(),
            "markdown_present": md_path.is_file(),
            "issues": issues_dicts,
        }
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if not issues_dicts:
            console.print("Production brief is valid.", markup=False)
        else:
            for item in issues_dicts:
                style = "red" if item["level"] == "error" else "yellow"
                console.print(f"{item['level']} {item['code']}: {item['message']}", style=style, markup=False)
    if has_errors:
        raise typer.Exit(code=1)


@app.command("assets")
def assets_cmd(
    video: Path = typer.Argument(..., exists=True),
    check: bool = typer.Option(
        False,
        "--check",
        help="Validate existing edit/creative/asset_manifest.json without modifying it.",
    ),
    no_gemini: bool = typer.Option(
        False,
        "--no-gemini",
        help="Disable Gemini image generation tier.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Route assets without materializing frames/mattes/generated images.",
    ),
    user_assets: Path | None = typer.Option(
        None,
        "--user-assets",
        exists=True,
        help="Optional extra folder of user-supplied assets.",
    ),
    overwrite: bool = typer.Option(
        False,
        "--overwrite",
        help="Re-route and overwrite existing asset_manifest.json entries.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Emit pure machine-readable JSON.",
    ),
):
    """Route beat assets along the 7-tier priority ladder and persist/validate edit/creative/asset_manifest.json."""
    from video_edit_agent.creative_motion import asset_router

    edit_dir, _ = _need_workspace(video)
    cdir = workspace.creative_dir(edit_dir)
    ws = workspace.workspace_dir(edit_dir)
    manifest_path = asset_router.asset_manifest_path(cdir)
    pb_doc = _load_json_dict(cdir / "production_brief.json")

    if check:
        if not manifest_path.is_file():
            issues = [
                asset_router.ValidationIssue(
                    "error",
                    "missing-file",
                    "edit/creative/asset_manifest.json is missing; run `videoedit studio assets <video>` first.",
                )
            ]
        else:
            doc = asset_router.load_asset_manifest(cdir)
            issues = asset_router.validate_asset_manifest(
                doc,
                workspace=ws,
                production_brief=pb_doc,
            )
        has_errors = any(i.level == "error" for i in issues)
        issues_dicts = [
            {"level": i.level, "code": i.code, "message": asset_router.redact_secrets(i.message)}
            for i in issues
        ]
        if json_output:
            payload = {
                "ok": not has_errors,
                "present": manifest_path.is_file(),
                "issues": issues_dicts,
            }
            typer.echo(asset_router.redact_secrets(json.dumps(payload, ensure_ascii=False, indent=2)))
        else:
            if not issues_dicts:
                console.print("Asset manifest is valid.", markup=False)
            else:
                for item in issues_dicts:
                    style = "red" if item["level"] == "error" else "yellow"
                    console.print(
                        asset_router.redact_secrets(f"{item['level']} {item['code']}: {item['message']}"),
                        style=style,
                        markup=False,
                    )
        if has_errors:
            raise typer.Exit(code=1)
        return

    cache_dir = ProjectPaths.for_source(Path(video)).cache_dir if Path(video).is_file() else edit_dir / "cache"
    try:
        doc = asset_router.route_assets(
            cdir,
            user_assets_dir=user_assets,
            cache_dir=cache_dir,
            allow_gemini=not no_gemini,
            materialize=not dry_run,
            overwrite=overwrite,
        )
    except (FileNotFoundError, TypeError, ValueError, runtime_mod.StudioUnavailable) as exc:
        msg = asset_router.redact_secrets(str(exc))
        if json_output:
            typer.echo(asset_router.redact_secrets(json.dumps({"ok": False, "error": msg}, ensure_ascii=False, indent=2)))
        else:
            console.print(msg, style="red", markup=False)
        raise typer.Exit(code=1) from exc

    entries = doc.get("assets") or []
    if json_output:
        payload = {
            "ok": True,
            "manifest_path": str(manifest_path),
            "asset_count": len(entries),
            "dry_run": dry_run,
            "allow_gemini": not no_gemini,
            "manifest": doc,
        }
        typer.echo(asset_router.redact_secrets(json.dumps(payload, ensure_ascii=False, indent=2)))
        return

    if not entries:
        console.print("No assets declared in production_brief.json.", markup=False)
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        aid = entry.get("asset_id", "?")
        req = "required" if entry.get("required") else "optional"
        tier = entry.get("selected_tier") or "none"
        provider = entry.get("provider") or "none"
        status_val = entry.get("status", "?")
        line = f"{aid} ({req}): tier={tier} provider={provider} status={status_val}"
        if entry.get("public_path"):
            line += f" public={entry['public_path']}"
        if entry.get("fallback_reason"):
            line += f" fallback_reason={entry['fallback_reason']}"
        console.print(asset_router.redact_secrets(line), markup=False)
        if entry.get("fallback_plan"):
            console.print(asset_router.redact_secrets(f"  fallback_plan: {entry['fallback_plan']}"), markup=False)
    console.print(asset_router.redact_secrets(f"Saved manifest: {manifest_path}"), markup=False)


@app.command("lint")
def lint(video: Path = typer.Argument(..., exists=True)):
    """Technical checks only: workspace shape, missing assets, moment timing, unspoken on-screen Arabic."""
    edit_dir, manifest = _need_workspace(video)
    findings = tools.lint(workspace.creative_dir(edit_dir), clean_sha=manifest["clean"]["sha"])
    for f in findings:
        colour = "red" if f.level == "error" else "yellow"
        console.print(f"[{colour}]{f.level}[/{colour}] {f.code}: {f.message}")
    if not findings:
        console.print("No technical problems found.")
    if any(f.level == "error" for f in findings):
        raise typer.Exit(code=1)


@app.command("moments")
def moments_cmd(video: Path = typer.Argument(..., exists=True)):
    """List the registered moments, their status and whether their preview is stale."""
    edit_dir, manifest = _need_workspace(video)
    cdir = workspace.creative_dir(edit_dir)
    review_mod.sync(cdir, workspace.workspace_dir(edit_dir), manifest["clean"]["sha"])  # adopts legacy hashes
    data = moments_mod.load(cdir)
    if not data["moments"]:
        console.print("No moments registered (edit edit/creative/moments.json).")
        return
    for m in data["moments"]:
        stale = moments_mod.is_stale(m, _current_hash(edit_dir, manifest, m))
        console.print(
            f"{m.get('id')}  {m.get('start')}s-{m.get('end')}s  [{m.get('status', 'draft')}]"
            f"{'  STALE preview' if stale else ''}  {m.get('concept', '')}"
        )


__all__ = ["app", "prepare_workspace", "print_handoff"]
