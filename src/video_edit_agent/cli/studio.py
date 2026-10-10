"""`videoedit studio ...`: the thin tools around the direct-Remotion creative workspace, and the
`--scope creative` entry point. The model does the creative work in `edit/creative/workspace/`; these
commands only stage inputs, render, extract frames, cut a subject matte and run technical checks."""
from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from video_edit_agent.core.project import ProjectPaths
from video_edit_agent.creative_motion import frames as frames_mod
from video_edit_agent.creative_motion import moments as moments_mod
from video_edit_agent.creative_motion import runtime as runtime_mod
from video_edit_agent.creative_motion import tools, workspace

app = typer.Typer(help="Direct Remotion creative workspace: clean video + references + brand, your own TSX.")
console = Console()


def _edit_dir(video: Path) -> Path:
    p = Path(video)
    return p if p.is_dir() else ProjectPaths.for_source(p).edit_dir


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
    try:
        bsrc = resolve_brand_source(
            brand or cfg.brand, brand_path=brand_path, project_root=root, state_dir=paths.edit_dir,
            cache_dir=paths.cache_dir,
        )
    except BrandNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc

    edit_dir = paths.edit_dir
    existing = workspace.creative_dir(edit_dir) / "request.txt"
    if request is None and existing.is_file():
        request = existing.read_text(encoding="utf-8")
    workspace.creative_dir(edit_dir).mkdir(parents=True, exist_ok=True)
    return workspace.build_workspace(
        edit_dir=edit_dir, project_root=root, clean_video=result.final_output, edl=result.edl,
        transcript=result.transcript, request=request or "", refs=discover_refs(root, refs),
        brand_source=bsrc, scoped_version=result.version,
    )


def print_handoff(video: Path, manifest: dict) -> None:
    edit_dir = _edit_dir(video)
    ws = workspace.workspace_dir(edit_dir)
    console.print(f"Creative workspace ready: {ws}")
    console.print(
        f"  clean video {manifest['clean']['duration_s']}s | references {len(manifest['references'])} | "
        f"brand {'yes' if manifest['brand'].get('present') else 'none'} | "
        f"creative-motion v{manifest['creative_motion']['creative_motion_version']}"
    )
    console.print(f"Next: read {ws / 'INSTRUCTIONS.md'}, write {workspace.creative_dir(edit_dir) / 'brief.md'}, "
                  "then build the TSX in src/ and preview with `videoedit studio render`.")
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
        runtime_mod.install_dependencies(workspace.workspace_dir(edit_dir), approved=approve)
    except runtime_mod.StudioUnavailable as exc:
        console.print(f"[yellow]{exc}[/yellow]")
        raise typer.Exit(code=1) from exc
    console.print("Installed.")


def _current_hash(edit_dir: Path, manifest: dict, moment: dict | None = None) -> str:
    return moments_mod.source_hash(
        workspace.workspace_dir(edit_dir), manifest["clean"]["sha"], (moment or {}).get("files"),
    )


def _stale_ids(edit_dir: Path, manifest: dict) -> list[str]:
    data = moments_mod.load(workspace.creative_dir(edit_dir))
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
    name = f"moment-{moment}" if moment else (f"range-{start}-{end}" if start is not None else "full")
    out = cdir / "previews" / f"{name}.mp4"
    try:
        tools.render(ws, out, start=start, end=end, composition=composition, preview=not full_quality)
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
):
    """Cut the speaker out of the clean video (alpha WebM in public/matte/) for use as a layer in your TSX."""
    edit_dir, _ = _need_workspace(video)
    ws = workspace.workspace_dir(edit_dir)
    try:
        res = tools.make_matte(ws, ws / "public" / "clean.mp4", ProjectPaths.for_source(Path(video)).cache_dir,
                               start=start, end=end, name=name)
    except (runtime_mod.StudioUnavailable, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"Matte ready: staticFile(\"{res.public_name}\")  (covers {start}s..{end}s of the clean video)")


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
    data = moments_mod.load(workspace.creative_dir(edit_dir))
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
