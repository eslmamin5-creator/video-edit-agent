"""videoedit CLI entry point (spec sections 10, 27-29).

Commands:
  videoedit edit <video>            - run the full editing pipeline
  videoedit doctor                  - print the capability matrix
  videoedit setup                   - interactive first-run wizard
  videoedit config show|set         - inspect/edit layered config
  videoedit providers                - list transcription/motion providers and availability
  videoedit brand init|validate     - manage Brand Profiles
  videoedit project inspect         - print project memory for a project directory
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import typer
import typer.core
from rich.console import Console

from video_edit_agent import __version__
from video_edit_agent.agents.assembler.pipeline import AssemblerError, run_assembler
from video_edit_agent.agents.creator.parser import ScriptParseError
from video_edit_agent.agents.creator.pipeline import run_creator
from video_edit_agent.bootstrap.setup import capability_matrix_for_project
from video_edit_agent.brand.loader import BrandNotFoundError, init_brand, load_brand
from video_edit_agent.brand.validator import validate_brand
from video_edit_agent.cli import config as config_cli
from video_edit_agent.cli import data_root_cli, review_cli
from video_edit_agent.cli import product as product_cli
from video_edit_agent.cli import setup as setup_cli
from video_edit_agent.cli import studio as studio_cli
from video_edit_agent.cli.doctor import print_doctor_report
from video_edit_agent.core.config import AppConfig
from video_edit_agent.core.pipeline import run_pipeline
from video_edit_agent.core.project import ProjectPaths
from video_edit_agent.localization.interface import t
from video_edit_agent.review import state as review_state


class _RootGroup(typer.core.TyperGroup):
    """Preserves raw invocation tokens on `ctx.meta` so root callbacks can detect `--json` under `CliRunner` too."""

    def parse_args(self, ctx: typer.Context, args: list[str]) -> list[str]:
        ctx.meta["raw_args"] = tuple(args)
        return super().parse_args(ctx, args)


app = typer.Typer(cls=_RootGroup, help="videoedit — Arabic-first, model-agnostic AI video editing agent.")
app.add_typer(config_cli.app, name="config")
app.add_typer(setup_cli.app, name="setup")
app.add_typer(studio_cli.app, name="studio")
app.add_typer(data_root_cli.app, name="data-root")
app.add_typer(review_cli.review_app, name="review")
app.add_typer(review_cli.caption_app, name="caption")
app.add_typer(review_cli.caption_decision_app, name="caption-decision")
app.add_typer(review_cli.moment_app, name="moment")
app.add_typer(review_cli.full_app, name="full-review")

app.command("open")(product_cli.open_project)
app.command("status")(product_cli.status)
app.command("check")(product_cli.check)
app.command("guide")(product_cli.guide)

brand_app = typer.Typer(help="Manage Brand Profiles.")
app.add_typer(brand_app, name="brand")

advanced_app = typer.Typer(help="Advanced explainer shot (preview first, then lock).")
app.add_typer(advanced_app, name="advanced")

project_app = typer.Typer(help="Inspect project state.")
app.add_typer(project_app, name="project")

console = Console()


def _lang(cfg: AppConfig | None = None) -> str:
    cfg = cfg or AppConfig.load()
    lang = cfg.interface.language
    if lang != "auto":
        return lang
    import locale as _locale

    loc = _locale.getdefaultlocale()[0] or ""
    return "ar" if loc.lower().startswith("ar") else "en"


@app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version", help="Show the videoedit version and exit."),
):
    if version:
        console.print(f"videoedit {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())
        raise typer.Exit()
    _warn_on_checkout_mismatch(ctx.meta.get("raw_args"))


def _is_json_invocation(raw_args: Sequence[str] | None = None) -> bool:
    import sys

    tokens = sys.argv[1:] if raw_args is None else raw_args
    for tok in tokens:
        if tok == "--":
            break
        if tok == "--json" or (tok.startswith("--json=") and tok.split("=", 1)[1].strip().lower() not in {"0", "false", "no"}):
            return True
    return False


def _warn_on_checkout_mismatch(raw_args: Sequence[str] | None = None) -> None:
    """If the current directory is inside a videoedit checkout other than the one whose code is running, say so on
    stderr before doing anything (a stale global install silently executing another worktree). Suppressed when
    `--json` is requested so machine-readable output stays valid JSON. Cheap: no git."""
    if _is_json_invocation(raw_args):
        return
    import sys

    from video_edit_agent.bootstrap import shared_runtime
    from video_edit_agent.core import runtime_identity

    loaded = shared_runtime.package_checkout_root()
    if loaded is None:
        return
    here = Path.cwd().resolve()
    for d in [here, *here.parents][:8]:
        if runtime_identity.is_videoedit_checkout(d):
            if d.resolve() != Path(loaded).resolve():
                print(f"WARNING: {runtime_identity.mismatch_message(str(d), str(loaded))}", file=sys.stderr)
            return


def _project_of(video_or_dir: Path) -> Path:
    """`videoedit approve talk.mp4` and `videoedit approve edit/` both work."""
    p = Path(video_or_dir)
    return p if p.is_dir() else ProjectPaths.for_source(p).edit_dir


def _show_board(edit_dir: Path) -> None:
    from video_edit_agent.review import treatment_board as board

    cards = board.items(edit_dir)
    if not cards:
        console.print("No major treatments to review in this video.")
        return
    for c in cards:
        console.print(f"[bold]{c.name}[/bold]  -  {c.status}")
        console.print(f"  {c.reason}")
        if c.preview is not None:
            console.print(f"  Preview: {c.preview}")
        console.print(f"  Choices: {' / '.join(c.actions)}   (name: {c.treatment_id})")


def _plan_again(video: Path, edit_dir: Path) -> None:
    """Renders the previews of anything that changed, reusing the saved setup answers and the cached transcript."""
    from video_edit_agent.review import setup_choices

    choices = setup_choices.resolve_choices(edit_dir / "review")
    run_pipeline(
        video, brand_name=choices.brand, offline=choices.offline, preset_name=choices.preset,
        caption_style_name=choices.caption_style, enable_broll=False, enable_motion=False, review=True,
        profile=choices.profile, project_root=choices.project_root, refs_path=choices.refs_path,
        brand_path=choices.brand_path,
    )


def _show_review(edit_dir: Path) -> None:
    """The one review state: removed footage, stable plan, proposed creative scenes (with status and previews)."""
    from video_edit_agent.review import overview

    data = overview.write(edit_dir)
    removed = data["removed"]
    if removed is not None:
        console.print(f"[bold]Removed from the raw footage[/bold]: {removed['removed_seconds']}s cut in {len(removed['cuts'])} place(s); "
                      f"{len(removed['kept_pauses'])} pause(s) kept; final length {removed['kept_seconds']}s.")
    st = data["stable"]
    console.print(f"[bold]Stable editing[/bold]: camera - {st['camera']}; captions - {st['captions']}.")
    scenes = data["creative"]["scenes"]
    if scenes:
        console.print("[bold]Proposed creative scenes[/bold] (nothing is approved until you say so):")
        for sc in scenes:
            console.print(f"  {sc['id']}  {sc['start']}-{sc['end']}s  [bold]{sc['status']}[/bold]")
            if sc["why"]:
                console.print(f"    Why: {sc['why']}")
            console.print(f"    Preview: {sc['preview'] or 'none for the current version (revise or re-run edit)'}")
    waiting = data["creative"]["waiting"]
    if waiting:
        console.print(f"[yellow]Waiting on the creative generator ({waiting['status']}): {'; '.join(waiting['details'])}[/yellow]")
        console.print(f"  {waiting['resume']}.")
    if data["creative"]["kept_simple"]:
        console.print(f"[bold]Kept simple[/bold]: {len(data['creative']['kept_simple'])} moment(s) (see review/editing_plan.md).")
    if data["blocking"]:
        console.print(f"[bold]Before the final video[/bold]: approve, reject or remove {', '.join(data['blocking'])}.")
    console.print(f"Full plan: {edit_dir / 'review' / overview.OVERVIEW_MD}")
    _show_board(edit_dir)


def _print_identity(ident, *, full: bool = False) -> None:
    from video_edit_agent.core import runtime_identity

    if full:
        for line in runtime_identity.format_report(ident):
            console.print(line, markup=False)
    else:
        console.print(ident.header(), style="dim", markup=False)
    if ident.mismatch:
        console.print(f"WARNING: {ident.mismatch}", style="bold red", markup=False)


_NEED_KIND = {
    "ffmpeg": "ffmpeg-missing", "asr-model": "asr-model-missing", "disk": "disk-space",
    "node": "node-missing", "remotion": "remotion-missing", "browser": "browser-missing",
}


def _stop_for_needs(needs, lang: str) -> None:
    """Plain what / source-safe / next-step block for every blocking missing requirement; nothing was started."""
    from video_edit_agent.product import failures

    bad = [n for n in needs if not n.ok and n.blocking]
    if not bad:
        return
    for n in bad:
        f = failures.explain(_NEED_KIND.get(n.key, "edit-failed"), lang, detail=n.detail, work_kept=False)
        for line in f.lines():
            console.print(line, markup=False)
        if n.fix:
            console.print(f"  -> {n.fix}", markup=False)
    raise typer.Exit(code=2)


def _run_scoped(
    video, edit_scope, *, offline, preset, caption_style, brand, brand_path, project, allow_download=False,
) -> None:
    """The surgical / content path: only the requested capabilities run (see core/scope.py)."""
    from video_edit_agent.core import runtime_identity
    from video_edit_agent.core.scoped_edit import run_scoped_edit

    lang = _lang()
    cfg = AppConfig.load(project_dir=Path(video).parent)
    ident = runtime_identity.collect_identity(
        Path.cwd(), config=cfg, offline=offline or cfg.offline, prefer_local=True,
    )
    _print_identity(ident)
    from video_edit_agent.product import preflight

    _stop_for_needs(preflight.check_basic(
        needs_asr=edit_scope.needs_asr, config=cfg, allow_download=allow_download, video=Path(video),
        edit_dir=ProjectPaths.for_source(Path(video)).edit_dir,
    ), lang)
    console.print(f"Scope: {edit_scope.mode} - active: {', '.join(edit_scope.active())}.")
    if not edit_scope.needs_asr:
        console.print("No transcription needed for this edit.")

    def on_progress(stage: str) -> None:
        key = {"transcribe": "analyzing_video", "edl": "preparing_edl", "captions": "generating_captions"}.get(stage)
        if key:
            console.print(t(key, lang))

    result = run_scoped_edit(
        Path(video), edit_scope, config=cfg, offline=offline, preset_name=preset,
        caption_style_name=caption_style or "word-highlight", brand_name=brand,
        brand_path=brand_path, project_root=project, on_progress=on_progress,
    )
    if result.final_output is None:
        from video_edit_agent.product import failures

        msg = "; ".join(result.warnings) or "the edit did not complete"
        for line in failures.explain(failures.classify(msg), lang, detail=msg, work_kept=False).lines():
            console.print(line, markup=False)
        raise typer.Exit(code=1)
    s = result.summary
    n_cuts, removed, out_s = len(s["cuts"]), round(s["removed_seconds"], 1), round(s["output_duration_s"], 1)
    if not edit_scope.needs_asr:
        console.print(t("p4_trim_done", lang, s=removed, out=out_s), markup=False)
    elif n_cuts:
        console.print(t("p4_cut_done", lang, n=n_cuts, s=removed, out=out_s), markup=False)
    else:
        console.print(t("p4_cut_none", lang, out=out_s), markup=False)
    if edit_scope.captions:
        console.print(t("p4_captions_added", lang), markup=False)
    console.print(t("p4_file", lang, path=result.final_output), markup=False)
    console.print(t("p4_undo_hint", lang, video=video), markup=False)
    console.print("[dim]Details:[/dim]")
    console.print(
        f"Removed {s['removed_seconds']}s in {len(s['cuts'])} place(s); "
        f"{s['source_duration_s']}s -> {s['output_duration_s']}s. Your original was not changed."
    )
    for c in s["cuts"][:10]:
        console.print(f"  - {c['source_start']}s to {c['source_end']}s ({c['seconds']}s)")
    if len(s["cuts"]) > 10:
        console.print(f"  ... and {len(s['cuts']) - 10} more (see {s['edl']})")
    sc = s.get("semantic_cleanup", {})
    if sc.get("performed"):
        console.print(
            f"Retakes removed: {len(sc['removed_retakes'])}; repetitions kept on purpose: "
            f"{len(sc['preserved_repetitions'])} (details in {result.final_output.with_suffix('.summary.json')})"
        )
    console.print(f"EDL: {s['edl']}")
    for w in result.warnings:
        console.print(f"[yellow]{w}[/yellow]")
    if s["qa_issues"]:
        console.print(f"QA notes: {len(s['qa_issues'])}")


def _run_creative(video, *, offline, brand, brand_path, refs, project, request, do, cut_first, cut_last) -> None:
    """The creative path: clean cut + direct-Remotion workspace. Never touches the legacy creative stack."""
    from video_edit_agent.core import runtime_identity

    cfg = AppConfig.load(project_dir=Path(video).parent)
    ident = runtime_identity.collect_identity(
        Path.cwd(), config=cfg, offline=offline or cfg.offline, prefer_local=True,
    )
    _print_identity(ident)
    from video_edit_agent.product import preflight

    lang = _lang()
    paths = ProjectPaths.for_source(Path(video))
    ready = preflight.readiness(
        needs_asr=True, creative=True, config=cfg, video=Path(video), edit_dir=paths.edit_dir,
        workspace=paths.edit_dir / "creative" / "workspace",
    )
    # Before any expensive work: hard blockers stop here; the one-time Remotion install and the browser are
    # reported up front so nothing surprises the user mid-render.
    _stop_for_needs([n for n in ready.basic + ready.creative if n.key in ("ffmpeg", "node", "disk")], lang)
    for n in ready.creative:
        if not n.ok:
            console.print(f"Before previews: {n.detail}. {n.fix or ''}", markup=False)
    console.print("Scope: creative - clean cut + direct Remotion workspace (legacy creative stack not used).")
    manifest = studio_cli.prepare_workspace(
        Path(video), request=request, offline=offline, brand=brand, brand_path=brand_path, refs=refs,
        project=project, do=do, cut_first=cut_first, cut_last=cut_last,
    )
    studio_cli.print_handoff(Path(video), manifest)


@app.command()
def runtime():
    """Show which videoedit build is running: version, loaded code path, commit, runtime root, FFmpeg, Node, ASR."""
    from video_edit_agent.core import runtime_identity

    ident = runtime_identity.collect_identity(Path.cwd(), prefer_local=True)
    _print_identity(ident, full=True)
    if ident.mismatch:
        raise typer.Exit(code=1)


@app.command()
def edit(
    video: Path = typer.Argument(..., exists=True, help="Path to the video."),
    profile: str | None = typer.Option(None, "--profile", help="How much editing: minimal | balanced | dynamic (default balanced)."),
    brand: str | None = typer.Option(None, "--brand", help="Your brand name. Without it a clean neutral look is used."),
    preset: str | None = typer.Option(None, "--preset", help="Format: reel | tiktok | shorts | square | landscape."),
    caption_style: str | None = typer.Option(None, "--caption-style", help="Caption look."),
    offline: bool = typer.Option(False, "--offline", help="Work fully on this computer; no cloud."),
    no_broll: bool = typer.Option(False, "--no-broll", hidden=True),
    no_motion: bool = typer.Option(False, "--no-motion", hidden=True),
    yes: bool = typer.Option(False, "--yes", "--no-review", help="Skip the review step and render straight away."),
    logo_mode: str | None = typer.Option(None, "--logo-mode", hidden=True),
    no_creative: bool = typer.Option(False, "--no-creative", help="Skip the automatic Creative Director pass."),
    brand_path: Path | None = typer.Option(None, "--brand-path", help="A brand folder (with brand.yaml) anywhere on this computer."),
    refs: Path | None = typer.Option(None, "--refs", help="A reference folder or file (default: the project's references/ or refs/)."),
    project: Path | None = typer.Option(None, "--project", help="The project folder holding brand/ and references/ (default: found next to the video)."),
    draft: bool = typer.Option(False, "--draft", help="Render a REVIEW DRAFT that includes pending designed scenes. Not a final video; nothing is approved."),
    scope: str = typer.Option(
        "surgical", "--scope",
        help="What to do: surgical (cut pauses/retakes, trim; default) | content (+ captions) | creative (clean cut + a Remotion workspace to design in) | legacy (the previous end-to-end pipeline).",
    ),
    do: str | None = typer.Option(None, "--do", help="Narrow a surgical/content edit: comma list of cut-pauses, retakes, captions."),
    cut_first: float = typer.Option(0.0, "--cut-first", help="Remove the first N seconds (no transcription needed)."),
    cut_last: float = typer.Option(0.0, "--cut-last", help="Remove the last N seconds (no transcription needed)."),
    request: str | None = typer.Option(None, "--request", help="Creative scope: what you want, kept verbatim for the designer."),
    allow_model_download: bool = typer.Option(
        False, "--allow-model-download", help="Approve the one-time download of the local speech model if missing.",
    ),
):
    """Edit a video. By default only what you asked for runs: `--scope surgical` cuts pauses/retakes (or trims) and
    writes a NEW video next to your original, with a summary of what was removed and `videoedit undo`.

    Use `--scope content` to add captions, `--scope creative` for a clean cut plus a direct-Remotion workspace
    (clean video, transcript, your references and brand, creative guidance) that the designer builds in, or
    `--scope legacy` for the previous end-to-end pipeline (Creative Director, review, approve) unchanged."""
    from video_edit_agent.core import scope as scope_mod
    from video_edit_agent.review import setup_choices

    lang = _lang()
    try:
        edit_scope = scope_mod.EditScope.from_request(
            scope, [o for o in (do or "").split(",") if o.strip()], cut_first=cut_first, cut_last=cut_last,
        )
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc
    if not edit_scope.runs_full_pipeline and Path(video).is_dir():
        video = product_cli.resolve_source_video(Path(video), lang)
    if not edit_scope.runs_full_pipeline:
        from video_edit_agent.product import home

        home.remember_project(Path(video).parent, Path(video).name)
    if edit_scope.is_creative:
        _run_creative(
            video, offline=offline, brand=brand, brand_path=brand_path, refs=refs, project=project,
            request=request, do=do, cut_first=cut_first, cut_last=cut_last,
        )
        return
    if not edit_scope.runs_full_pipeline:
        _run_scoped(
            video, edit_scope, offline=offline, preset=preset, caption_style=caption_style, brand=brand,
            brand_path=brand_path, project=project, allow_download=allow_model_download,
        )
        return
    paths = ProjectPaths.for_source(video)
    try:
        choices = setup_choices.resolve_choices(
            paths.edit_dir / "review", profile=profile, brand=brand, preset=preset, caption_style=caption_style,
            offline=True if offline else None,
            brand_path=str(Path(brand_path).resolve()) if brand_path else None,
            refs_path=str(Path(refs).resolve()) if refs else None,
            project_root=str(Path(project).resolve()) if project else None,
        )
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc
    if setup_choices.load_choices(paths.edit_dir / "review") is not None:
        console.print("Existing project found. Your earlier progress and approved edits are kept; continuing from where it stopped.")
    setup_choices.save_choices(paths.edit_dir / "review", choices)
    if draft:
        from video_edit_agent.review import overview

        too_early = overview.draft_readiness(paths.edit_dir, creative_enabled=not no_creative)
        if too_early:
            console.print(f"[yellow]{too_early}[/yellow]")
            raise typer.Exit(code=1)
    console.print(t("analyzing_video", lang))
    if choices.offline:
        console.print(t("offline_mode", lang))

    def on_progress(stage: str) -> None:
        key = {"transcribe": "analyzing_video", "edl": "preparing_edl", "captions": "generating_captions",
               "motion": "generating_motion", "qa": "running_qa"}.get(stage)
        if key:
            console.print(t(key, lang))

    result = run_pipeline(
        video,
        brand_name=choices.brand,
        offline=choices.offline,
        preset_name=choices.preset,
        caption_style_name=choices.caption_style,
        enable_broll=not no_broll,
        enable_motion=not no_motion,
        on_progress=on_progress,
        review=False if (yes and not draft) else None,
        logo_mode=logo_mode,
        profile=choices.profile,
        project_root=choices.project_root,
        refs_path=choices.refs_path,
        brand_path=choices.brand_path,
        review_draft=draft,
    )

    if draft:
        if result.draft_output is None:
            console.print(t("error_generic", lang, message="; ".join(result.warnings) or "the review draft could not be rendered"))
            raise typer.Exit(code=1)
        n = len(result.draft_manifest.get("pending_scenes", []))
        console.print(f"[bold]Review draft[/bold] (not final; {n} pending scene(s), none approved): {result.draft_output}")
        return

    if not no_creative and not result.ready_for_final_render and result.review_dir is not None:
        creative_res = run_creative_for(video, choices=choices)
        if creative_res is not None and not creative_res.stable_edit_only:
            console.print(_creative_note(creative_res.status, lang))

    if not result.ready_for_final_render and result.review_dir is not None:
        console.print(f"[bold]Ready for your review[/bold] ({choices.profile} style). Nothing has been rendered yet.")
        _show_review(paths.edit_dir)
        console.print(
            "Ask for a change:  [bold]videoedit revise <video> \"<what you want>\"[/bold]   "
            "Happy with it:  [bold]videoedit approve <video>[/bold]   then run [bold]videoedit edit <video>[/bold] again for the MP4."
        )
        if result.warnings:
            console.print(f"Notes: {'; '.join(result.warnings)}")
        return

    if result.final_output is None:
        console.print(t("error_generic", lang, message="; ".join(result.warnings) or "pipeline did not complete"))
        raise typer.Exit(code=1)

    console.print(t("render_success", lang))
    console.print(f"Your video: {result.final_output}")
    if result.qa_report and result.qa_report.issues:
        console.print(f"QA notes: {len(result.qa_report.issues)} (see project.md for detail)")


@app.command()
def review(video: Path = typer.Argument(..., exists=True, help="The video (or its edit folder).")):
    """Show the whole editing plan: what was cut, the stable edit, each proposed scene with its preview and status."""
    _show_review(_project_of(video))


@app.command()
def revise(
    video: Path = typer.Argument(..., exists=True, help="The video (or its edit folder)."),
    request: str = typer.Argument(..., help="What to change, in your own words, e.g. خفف الزوم or كبر الهيدر."),
    scene: str | None = typer.Option(None, "--id", help="A proposed creative scene to change (its id from the review)."),
):
    """Ask for a change. The old approval no longer counts; a new preview is rendered for you to approve.

    A request about a stable treatment (headline, camera, captions) is applied directly; a request about a proposed
    creative scene is sent to the Creative Director as a revision (name the scene with --id when there are several)."""
    from video_edit_agent.review import treatment_board as board

    edit_dir = _project_of(video)
    live = [lk for lk in _dynamic_locks(edit_dir / "review") if lk.approval_status != "rejected"]
    if scene is None:
        try:
            board.revise(edit_dir, request)
        except ValueError as exc:
            if not live or not video.is_file():
                console.print(f"[red]{exc}[/red]")
                raise typer.Exit(code=1) from exc
            if len(live) > 1:
                ids = ", ".join(lk.treatment_id for lk in live)
                console.print(f"[yellow]Which creative scene do you mean? Repeat with --id <{ids}>.[/yellow]")
                raise typer.Exit(code=1) from exc
            scene = live[0].treatment_id
    if scene is not None:
        _revise_dynamic_scene(video, request, scene)
        run_creative_for(video)
        _show_review(edit_dir)
        return
    if video.is_file():
        console.print("Updating the preview...")
        _plan_again(video, edit_dir)
    console.print("Changed. Please look at the new preview and approve it when you are happy.")
    _show_board(edit_dir)


@app.command()
def approve(video: Path = typer.Argument(..., exists=True, help="The video (or its edit folder).")):
    """Approve what the previews show. It is then locked: the final video uses exactly this."""
    from video_edit_agent.review import treatment_board as board

    edit_dir = _project_of(video)
    if video.is_file() and board.waiting_for_preview(edit_dir):
        console.print("Updating the preview first...")
        _plan_again(video, edit_dir)
    done = board.approve(edit_dir)
    try:
        review_state.approve(edit_dir / "review", note="approved via `videoedit approve`")
    except review_state.UnresolvedReviewItems as exc:
        console.print(f"[red]Not approved yet: {exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"Approved and locked: {len(done)} change(s). Run [bold]videoedit edit {video}[/bold] to make the final MP4.")


@app.command()
def undo(video: Path = typer.Argument(..., exists=True, help="The video (or its edit folder).")):
    """Go back to the version before your last change."""
    from video_edit_agent.core import scoped_edit
    from video_edit_agent.review import treatment_board as board

    edit_dir = _project_of(video)
    if scoped_edit.has_history(edit_dir):
        try:
            prev = scoped_edit.undo_last(edit_dir)
        except KeyError:
            prev = None  # nothing earlier in the surgical history; fall back to the treatment board
        if prev is not None:
            console.print(f"Went back to the earlier version: {prev['output']}")
            return
    try:
        board.undo(edit_dir)
    except KeyError as exc:
        console.print(f"[red]{exc.args[0]}[/red]")
        raise typer.Exit(code=1) from exc
    console.print("Went back to the earlier version. Approve it again to lock it.")


@app.command()
def remove(
    video: Path = typer.Argument(..., exists=True, help="The video (or its edit folder)."),
    treatment: str = typer.Argument(..., help="Which treatment to remove (see `videoedit review`)."),
):
    """Remove a treatment from the edit."""
    from video_edit_agent.review import treatment_board as board

    board.remove(_project_of(video), treatment)
    console.print("Removed.")


@app.command(name="review-approve")
def review_approve(
    project_dir: Path = typer.Argument(..., exists=True, help="The edit/ project directory to approve."),
):
    """Flip the READY_FOR_FINAL_RENDER gate for a reviewed project (Review-
    First Editing Workflow spec section 8). Re-run `videoedit edit ... --yes`
    afterwards to actually render."""
    review_dir = project_dir / "review" if project_dir.name != "review" else project_dir
    try:
        state = review_state.approve(review_dir, note="approved via `videoedit review-approve`")
    except review_state.UnresolvedReviewItems as exc:
        console.print(f"[red]Not approved: {exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"Approved. ready_for_final_render={state.ready_for_final_render}")


@app.command(name="review-flag")
def review_flag(
    project_dir: Path = typer.Argument(..., exists=True, help="The edit/ project directory."),
    segment_id: str = typer.Argument(..., help="Transcript segment id to keep open for the user."),
    reason: str = typer.Option("", "--reason", help="Why the segment is unresolved."),
    asr_text: str = typer.Option("", "--asr-text", help="The raw ASR text, for the reviewer's reference."),
    segment: int | None = typer.Option(None, "--segment", help="1-based segment number."),
):
    """Keep a transcript segment visibly unresolved; approval is refused
    until it is corrected (`review-correct`) or resolved (`review-resolve`)."""
    from video_edit_agent.review.schemas import UnresolvedTranscriptItem

    review_dir = project_dir / "review" if project_dir.name != "review" else project_dir
    state = review_state.flag_unresolved(
        review_dir,
        UnresolvedTranscriptItem(segment_id=segment_id, segment=segment, asr_text=asr_text, reason=reason),
    )
    console.print(f"{len(state.unresolved_transcript)} unresolved transcript segment(s).")


@app.command(name="review-resolve")
def review_resolve(
    project_dir: Path = typer.Argument(..., exists=True, help="The edit/ project directory."),
    segment_id: str = typer.Argument(..., help="Transcript segment id the user has confirmed as-is."),
):
    """Close an unresolved transcript item without changing its text."""
    review_dir = project_dir / "review" if project_dir.name != "review" else project_dir
    state = review_state.resolve_unresolved(review_dir, segment_id)
    console.print(f"{len(state.unresolved_transcript)} unresolved transcript segment(s) remain.")


@app.command(name="review-correct")
def review_correct(
    project_dir: Path = typer.Argument(..., exists=True, help="The edit/ project directory."),
    segment_id: str = typer.Argument(..., help="Transcript segment id (see transcript_review.json)."),
    text: str = typer.Argument(..., help="Corrected text for the segment (or for one word with --word)."),
    word: int | None = typer.Option(None, "--word", help="0-based word index: replace only that word."),
):
    """Persist a transcript correction in project state. Timing is preserved;
    re-run `videoedit edit` to regenerate the review artifacts."""
    from video_edit_agent.review.corrections import add_correction
    from video_edit_agent.review.schemas import TranscriptCorrection

    review_dir = project_dir / "review" if project_dir.name != "review" else project_dir
    saved = add_correction(review_dir, TranscriptCorrection(segment_id=segment_id, corrected_text=text, word_index=word))
    review_state.resolve_unresolved(review_dir, segment_id)  # a confirmed correction closes its flag
    console.print(f"Saved. {len(saved)} correction(s) stored in {review_dir}")


@app.command(name="review-chat")
def review_chat(
    project_dir: Path = typer.Argument(..., exists=True, help="The edit/ project directory."),
    message: str = typer.Argument("", help="The user's message, exactly as typed (Arabic or English). Empty shows the review."),
    review_lang: str = typer.Option("ar", "--lang", help="Language of the chat text: ar|en."),
    open_review: bool = typer.Option(False, "--open", help="Start the review: flag every low-confidence segment as unresolved."),
    source: Path | None = typer.Option(None, "--source", help="Audio/video to cut clips from (default: the project's own audio)."),
    page_size: int = typer.Option(8, "--page-size", help="Segments per page."),
):
    """Chat-first transcript review. Pass the user's message as-is; the reply
    (numbered sentences, statuses, confirmations) is meant to be shown in the
    conversation. Understands approve / whole-sentence / word corrections,
    audio on demand, and paging. Raw ASR is never modified."""
    from video_edit_agent.review.chat_session import TranscriptReviewChat, open_transcript_review
    from video_edit_agent.transcription.router import load_transcript

    edit_dir = project_dir.parent if project_dir.name == "review" else project_dir
    if open_review:
        flagged = open_transcript_review(edit_dir / "review", load_transcript(edit_dir / "transcript_unified.json"))
        console.print(f"{len(flagged)} segment(s) opened for review.")
    reply = TranscriptReviewChat(edit_dir, lang=review_lang, page_size=page_size, source_media=source).reply(message)
    print(reply.text)
    for clip in reply.audio_paths:
        print(f"AUDIO: {clip}")


@app.command(name="review-plan")
def review_plan(
    project_dir: Path = typer.Argument(..., exists=True, help="The edit/ project directory."),
    message: str = typer.Argument("", help="The user's message, exactly as typed (Arabic or English). Empty shows what is pending."),
    review_lang: str = typer.Option("ar", "--lang", help="Language of the chat text: ar|en."),
    open_plan: bool = typer.Option(False, "--open", help="Build the edit plan from the editorial decisions (kept if it already exists)."),
    rebuild: bool = typer.Option(False, "--rebuild", help="With --open: discard the saved plan and rebuild it."),
    settled: list[str] = typer.Option([], "--settled", help="TREATMENT=reason for treatments already approved elsewhere (repeatable)."),
):
    """Chat-first edit-plan / B-roll review. Pass the user's message as-is; the
    reply is meant to be shown in the conversation. Nothing is generated or
    rendered, and approving here never sets ready_for_final_render."""
    from video_edit_agent.review.edit_plan_chat import EditPlanChat, open_edit_plan

    edit_dir = project_dir.parent if project_dir.name == "review" else project_dir
    if open_plan:
        known = {}
        for item in settled:
            name, _, why = item.partition("=")
            known[name.strip()] = why.strip() or "approved earlier"
        plan = open_edit_plan(edit_dir, settled=known, rebuild=rebuild)
        console.print(f"{len(plan.reviewable())} decision(s) in the edit plan, {len(plan.pending())} pending.")
    print(EditPlanChat(edit_dir, lang=review_lang).reply(message).text)


@app.command(name="review-approve-visual")
def review_approve_visual(
    project_dir: Path = typer.Argument(..., exists=True, help="The edit/ project directory."),
    treatment: str = typer.Argument("hook_title", help="Text treatment whose look/animation is approved."),
):
    """Approve how a text treatment (e.g. the hook title) looks and moves,
    independently of its wording. The planned props are stored so a later copy
    change reuses them instead of redesigning the treatment."""
    import json

    review_dir = project_dir / "review" if project_dir.name != "review" else project_dir
    plan_path = review_dir.parent / "motion_plan.json"
    props = None
    if plan_path.exists():
        for item in json.loads(plan_path.read_text(encoding="utf-8")):
            spec = item.get("spec", item)
            if spec.get("kind") == treatment and spec.get("extra"):
                props = spec["extra"]
                break
    try:
        review_state.approve_visual(review_dir, treatment, props)
    except KeyError as exc:
        console.print(f"[red]{exc.args[0]}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"Visual treatment '{treatment}' approved (copy status unchanged).")


@app.command(name="review-copy")
def review_copy(
    project_dir: Path = typer.Argument(..., exists=True, help="The edit/ project directory."),
    text: str = typer.Argument(..., help="The approved on-screen copy, used exactly as given."),
    treatment: str = typer.Option("hook_title", "--treatment", help="Text treatment the copy is for."),
    rewrite: bool = typer.Option(False, "--rewrite", help="Mark the copy as an approved rewrite (default: user-supplied)."),
):
    """Approve on-screen copy for a text treatment. Replaces the REVIEW
    placeholder without resetting the treatment's visual approval; the
    transcript is never modified."""
    from video_edit_agent.review.schemas import CopySource

    review_dir = project_dir / "review" if project_dir.name != "review" else project_dir
    try:
        review_state.submit_copy(
            review_dir, treatment, text, CopySource.APPROVED_REWRITE if rewrite else CopySource.USER_SUPPLIED,
        )
    except (KeyError, ValueError) as exc:
        console.print(f"[red]{exc.args[0]}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"Copy for '{treatment}' approved. Re-run the review to regenerate its preview.")


@app.command()
def create(
    script: Path = typer.Argument(..., exists=True, help="Path to the source script (.txt/.md/.docx/.pdf)."),
    brand: str | None = typer.Option(None, "--brand", help="Brand profile name under brands/."),
    style: str = typer.Option("mixed", "--style", help="Visual style: motion|cinematic|infographic|mixed."),
    preset: str = typer.Option("reel", "--preset", help="Export preset: reel|tiktok|shorts|square|landscape."),
    offline: bool = typer.Option(False, "--offline", help="Block all cloud calls; local-only Creator pipeline."),
):
    """Generate a video from a script: analysis -> scenes -> storyboard -> asset plan -> MasterTimeline -> render -> QA."""
    lang = _lang()
    if offline:
        console.print(t("offline_mode", lang))

    try:
        result = run_creator(script, brand_name=brand, style=style, offline=offline, preset_name=preset)
    except ScriptParseError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    except ValueError as exc:
        console.print(f"[red]Invalid --style: {exc}[/red]")
        raise typer.Exit(code=1)

    if result.final_output is None:
        console.print(t("error_generic", lang, message="; ".join(result.warnings) or "Creator did not complete"))
        raise typer.Exit(code=1)

    console.print(t("render_success", lang))
    console.print(f"Output: {result.final_output}")
    console.print(f"Project files: {result.project_dir}")
    console.print(f"Scenes: {len(result.scenes)}")
    if result.qa_report and result.qa_report.issues:
        console.print(f"QA issues: {len(result.qa_report.issues)} (see project.md for detail)")


@app.command()
def assemble(
    scenes: Path = typer.Argument(..., exists=True, file_okay=False, help="Directory of existing scene video files."),
    rough: bool = typer.Option(False, "--rough", help="Produce a fast Rough Cut (edit/rough_cut.mp4)."),
    finish: bool = typer.Option(False, "--finish", help="Produce the finished film, reusing prior plan decisions."),
    preserve_order: bool = typer.Option(
        False, "--preserve-order", help="Guarantee the discovered scene order is never reordered."
    ),
    order: str = typer.Option(
        "preserve", "--order", help="Ordering policy: filename|script (ignored if --preserve-order is set)."
    ),
    script: Path | None = typer.Option(None, "--script", help="Script file for --order script alignment."),
    brand: str | None = typer.Option(None, "--brand", help="Brand profile name under brands/."),
    preset: str = typer.Option("reel", "--preset", help="Export preset: reel|tiktok|shorts|square|landscape."),
    offline: bool = typer.Option(False, "--offline", help="Block all cloud calls; local-only Assembler pipeline."),
):
    """Assemble multiple existing video scenes into a rough cut / finished film."""
    lang = _lang()
    if offline:
        console.print(t("offline_mode", lang))

    try:
        result = run_assembler(
            scenes,
            rough=rough,
            finish=finish,
            preserve_order=preserve_order,
            order=order,
            script_path=script,
            brand_name=brand,
            offline=offline,
            preset_name=preset,
        )
    except (AssemblerError, ScriptParseError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    if result.rough_cut_path is None and result.final_output is None:
        console.print(t("error_generic", lang, message="; ".join(result.warnings) or "Assembler did not complete"))
        raise typer.Exit(code=1)

    console.print(t("render_success", lang))
    if result.rough_cut_path:
        console.print(f"Rough Cut: {result.rough_cut_path}")
    if result.final_output:
        console.print(f"Final: {result.final_output}")
    console.print(f"Project files: {result.project_dir}")
    console.print(f"Scenes: {len(result.scene_inventory)} (order policy: {result.order_policy.value})")
    if result.qa_issues:
        console.print(f"QA issues: {len(result.qa_issues)} (see project.md for detail)")


@app.command()
def doctor():
    """Print the full capability matrix (ffmpeg, node, providers, engines)."""
    print_doctor_report(console)


@app.command()
def providers():
    """List transcription and motion providers with their availability."""
    matrix = capability_matrix_for_project(Path.cwd())
    console.print("[bold]Transcription providers[/bold]")
    for name in ("gemini_key", "elevenlabs_key", "faster-whisper", "openai-whisper", "whisper.cpp"):
        cap = matrix[name]
        console.print(f"  {cap.name}: {'available' if cap.available else 'unavailable'} ({cap.detail})")

    console.print("\n[bold]Motion engines[/bold]")
    for name in ("hyperframes", "remotion", "manim"):
        cap = matrix[name]
        console.print(f"  {cap.name}: {'available' if cap.available else 'unavailable'} ({cap.detail})")
    console.print("  simple: available (always on, guaranteed fallback)")


@brand_app.command("init")
def brand_init(name: str = typer.Argument(..., help="New brand name.")):
    """Create a new Brand Profile folder under brands/<name>/."""
    try:
        path = init_brand(name)
    except FileExistsError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)
    console.print(f"Created brand profile at {path}")


@brand_app.command("validate")
def brand_validate(name: str = typer.Argument(..., help="Brand name to validate.")):
    """Validate a Brand Profile's brand.yaml and referenced assets."""
    try:
        brand = load_brand(name)
    except BrandNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1)

    result = validate_brand(brand)
    for warning in result.warnings:
        console.print(f"[yellow]warning:[/yellow] {warning}")
    if result.ok:
        console.print(f"[green]Brand '{name}' is valid.[/green]")
    else:
        console.print(f"[red]Brand '{name}' has errors:[/red]")
        for error in result.errors:
            console.print(f"  - {error}")
        raise typer.Exit(code=1)


@project_app.command("inspect")
def project_inspect(project_dir: Path = typer.Argument(..., exists=True, help="Project source directory.")):
    """Print the human-readable project memory (project.md) for a project."""
    paths = ProjectPaths.for_source(project_dir)
    if not paths.project_md.exists():
        console.print(f"[yellow]No project memory found at {paths.project_md}[/yellow]")
        raise typer.Exit(code=1)
    console.print(paths.project_md.read_text(encoding="utf-8"))



# ---- advanced explainer shot (v0.2.4) ------------------------------------------------------------------------


def _advanced_context(video: Path):
    """(paths, review_dir, edl, transcript) of an already-planned project, or a clear message."""
    from video_edit_agent.editorial import edl as edl_io
    from video_edit_agent.transcription.router import load_transcript

    paths = ProjectPaths.for_source(video)
    review_dir = paths.edit_dir / "review"
    if not paths.edl_json.exists() or not paths.transcript_unified.exists():
        console.print(f"[red]{t('adv_err_no_project', _lang())}[/red]")
        raise typer.Exit(code=1)
    return paths, review_dir, edl_io.load(paths.edl_json), load_transcript(paths.transcript_unified)


@advanced_app.command("style")
def advanced_style(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    approve_it: bool = typer.Option(False, "--approve", help="Approve the shown reading."),
    change: str | None = typer.Option(None, "--change", help="Change the reading in your own words, e.g. أهدى."),
):
    """Show how the optional refs/ folder was understood. It must be approved before the first shot is built."""
    from video_edit_agent.advanced import style_dna as sdna

    paths = ProjectPaths.for_source(video)
    review_dir = paths.edit_dir / "review"
    lang = _lang()
    dna = sdna.resolve_style(paths.root, review_dir)
    if change:
        dna = sdna.revise_style(dna, change)
    if approve_it:
        dna = sdna.approve(review_dir, dna)
    else:
        sdna.save_style(review_dir, dna)
    console.print(sdna.describe(dna, lang))
    console.print("OK" if dna.approved or not sdna.needs_approval(dna) else t("adv_err_style_approval", lang))


@advanced_app.command("propose")
def advanced_propose(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    brand: str | None = typer.Option(None, "--brand", help="Brand name (otherwise brand/ folder, else neutral)."),
    renderer: str = typer.Option("hyperframes", "--renderer", help="Preferred backend; falls back automatically."),
    pick: int = typer.Option(0, "--pick", help="Use the next-best moment (0 = best)."),
):
    """Find the best moment, explain why, and render a micro-preview. Nothing is locked until you approve."""
    from video_edit_agent.advanced import workflow as wf

    paths, review_dir, edl, transcript = _advanced_context(video)
    lang = _lang()
    try:
        prop = wf.propose(paths.root, review_dir, edl, transcript, brand_name=brand, renderer=renderer, pick=pick)
    except wf.StyleApprovalRequired as exc:
        from video_edit_agent.advanced import style_dna as sdna

        console.print(sdna.describe(exc.dna, lang))
        console.print(f"[yellow]{t('adv_err_style_approval', lang)}[/yellow]  (videoedit advanced style {video} --approve)")
        raise typer.Exit(code=1) from exc
    except wf.NoEligibleMoment as exc:
        console.print(t("adv_err_no_moment", lang))
        for r in exc.rejections:
            console.print(f"  - {r.code} {r.detail}")
        raise typer.Exit(code=0) from exc
    console.print(t("adv_proposed", lang, headline=prop.lock.text))
    for line in prop.reasons:
        console.print(f"  {line}")
    out = wf.render_preview(review_dir, prop.lock, edl)
    console.print(t("adv_preview_ready", lang, path=out))
    console.print(f"  (id: {prop.lock.treatment_id})")


@advanced_app.command("revise")
def advanced_revise(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    request: str = typer.Argument(..., help="What to change, e.g. كبر العنوان."),
    treatment: str | None = typer.Option(None, "--id", help="Shot id (default: the only advanced shot)."),
):
    """Change the shot in your own words; the old approval stops counting and a new preview is rendered."""
    from video_edit_agent.advanced import workflow as wf
    from video_edit_agent.review import locked_treatments as locks

    _, review_dir, edl, _ = _advanced_context(video)
    lang = _lang()
    shots = [lk for lk in locks.load_locks(review_dir).locks if lk.treatment_type == locks.TREATMENT_ADVANCED]
    if treatment is None and shots:
        treatment = shots[0].treatment_id
    if treatment is None:
        console.print(f"[red]{t('adv_err_not_found', lang)}[/red]")
        raise typer.Exit(code=1)
    try:
        draft = wf.revise(review_dir, treatment, request)
    except ValueError as exc:
        console.print(f"[red]{t('adv_err_unrecognised', lang)}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(t("adv_revised", lang, note=draft.notes[-1] if draft.notes else ""))
    console.print(t("adv_preview_ready", lang, path=wf.render_preview(review_dir, draft, edl)))


@advanced_app.command("approve")
def advanced_approve(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    treatment: str | None = typer.Option(None, "--id", help="Shot id (default: the only advanced shot)."),
):
    """Lock the shot exactly as its current preview shows it."""
    from video_edit_agent.advanced import workflow as wf
    from video_edit_agent.review import locked_treatments as locks

    paths = ProjectPaths.for_source(video)
    review_dir = paths.edit_dir / "review"
    lang = _lang()
    shots = [lk for lk in locks.load_locks(review_dir).locks if lk.treatment_type == locks.TREATMENT_ADVANCED]
    treatment = treatment or (shots[0].treatment_id if shots else None)
    if treatment is None:
        console.print(f"[red]{t('adv_err_not_found', lang)}[/red]")
        raise typer.Exit(code=1)
    try:
        lk = wf.approve(review_dir, treatment)
    except (ValueError, KeyError) as exc:
        console.print(f"[red]{t('adv_err_preview_stale', lang)}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"{t('adv_approved', lang)} (revision {lk.revision})")


# ---- creative director / dynamic scenes (v0.2.4 phase C) -----------------------------------------------------


def _creative_note(status: str, lang: str) -> str:
    return t(f"creative_status_{status}", lang)


def run_creative_for(video: Path, *, render_previews: bool = True, choices=None):
    """The automatic Creative Director pass. Never raises: the stable edit must not depend on it.

    The Director receives the whole creative context: the clean timeline and transcript, the project's brand
    (wherever it lives), the staged brand/reference assets, the reference list, StyleDNA and the visual history."""
    from video_edit_agent.core.config import AppConfig
    from video_edit_agent.core.project_context import resolve_project_context
    from video_edit_agent.creative import auto
    from video_edit_agent.creative.context import build_creative_context
    from video_edit_agent.review import setup_choices

    try:
        paths, review_dir, edl, transcript = _advanced_context_quiet(video)
        if edl is None:
            return None
        choices = choices or setup_choices.load_choices(review_dir) or setup_choices.SetupChoices()
        cfg = AppConfig.load(project_dir=Path(video).parent)
        pctx = resolve_project_context(
            video, project_root=choices.project_root, refs_path=choices.refs_path, brand_path=choices.brand_path,
            brand_name=choices.brand or cfg.brand,
        )
        if pctx.brand_source.blocked:
            console.print(f"[yellow]Creative Director skipped: brand kit unresolved ({pctx.brand_source.status})[/yellow]")
            return None
        cctx = build_creative_context(pctx, paths.edit_dir, review_dir)
        auto.apply_revision_submissions(review_dir, paths.edit_dir, edl, render_previews=render_previews)
        return auto.run_creative_rounds(
            review_dir, paths.edit_dir, edl, transcript, render_previews=render_previews, brand=cctx.brand,
            assets=cctx.assets, style_references=cctx.style_references, style_dna=cctx.style_dna,
            project_context=cctx.project_context,
        )
    except Exception as exc:  # noqa: BLE001 - optional layer; report, never break the edit
        console.print(f"[yellow]Creative Director skipped: {exc}[/yellow]")
        return None


def _advanced_context_quiet(video: Path):
    from video_edit_agent.editorial import edl as edl_io
    from video_edit_agent.transcription.router import load_transcript

    paths = ProjectPaths.for_source(video)
    if not paths.edl_json.exists() or not paths.transcript_unified.exists():
        return paths, paths.edit_dir / "review", None, None
    return paths, paths.edit_dir / "review", edl_io.load(paths.edl_json), load_transcript(paths.transcript_unified)


def _dynamic_locks(review_dir: Path):
    from video_edit_agent.creative import history

    return history.dynamic_locks(review_dir)


def _pick_dynamic(review_dir: Path, treatment: str | None, lang: str):
    shots = _dynamic_locks(review_dir)
    if treatment is None and len(shots) == 1:
        treatment = shots[0].treatment_id
    chosen = next((s for s in shots if s.treatment_id == treatment), None)
    if chosen is None:
        console.print(f"[red]{t('creative_err_not_found', lang)}[/red]")
        raise typer.Exit(code=1)
    return chosen


creative_app = typer.Typer(help="Creative Director: designed scenes (preview first, then lock).")
app.add_typer(creative_app, name="creative")


@creative_app.command("status")
def creative_status(video: Path = typer.Argument(..., exists=True, help="The video.")):
    """Is a creative generator available, and which designed scenes exist?"""
    from video_edit_agent.creative import capability
    from video_edit_agent.creative import workflow as dyn

    lang = _lang()
    review_dir = ProjectPaths.for_source(video).edit_dir / "review"
    cap = capability.detect(review_dir)
    console.print(f"generator: {cap.generator or '-'}   previews: {'yes' if cap.can_preview else 'no'}")
    for r in cap.reasons:
        console.print(f"  - {r}")
    for lk in _dynamic_locks(review_dir):
        fresh = dyn.current_preview(review_dir, lk) is not None
        console.print(f"{lk.treatment_id}  {lk.approval_status}  {lk.start:.1f}-{lk.end:.1f}s  preview {'current' if fresh else 'missing/stale'}")
    if not _dynamic_locks(review_dir):
        console.print(t("creative_status_no_advanced_scene", lang))


@creative_app.command("run")
def creative_run(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    no_preview: bool = typer.Option(False, "--no-preview", help="Do not render micro-previews."),
):
    """Run the Creative Director pass now (idempotent; picks up generator submissions)."""
    lang = _lang()
    res = run_creative_for(video, render_previews=not no_preview)
    if res is None:
        raise typer.Exit(code=1)
    console.print(_creative_note(res.status, lang))
    for n in res.notes:
        console.print(f"  - {n}")
    for sid in res.scene_ids:
        console.print(f"  {sid}")


@creative_app.command("preview")
def creative_preview(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    treatment: str | None = typer.Option(None, "--id", help="Scene id."),
):
    """(Re)render the micro-preview of the scene's current recipe from its persisted source."""
    from video_edit_agent.advanced.renderers.base import RendererUnavailable
    from video_edit_agent.creative import workflow as dyn

    lang = _lang()
    _, review_dir, edl, _ = _advanced_context(video)
    lk = _pick_dynamic(review_dir, treatment, lang)
    try:
        out = dyn.render_preview(review_dir, lk, edl)
    except RendererUnavailable as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(t("adv_preview_ready", lang, path=out))


@creative_app.command("revise")
def creative_revise(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    request: str = typer.Argument(..., help="What to change, in your own words."),
    treatment: str | None = typer.Option(None, "--id", help="Scene id."),
):
    """Ask the creative generator for a revision (before approval). The result is ingested on the next run."""
    _revise_dynamic_scene(video, request, treatment)


def _revise_dynamic_scene(video: Path, request: str, treatment: str | None) -> None:
    import hashlib

    from video_edit_agent.advanced.renderers.base import RendererUnavailable
    from video_edit_agent.creative import builder
    from video_edit_agent.creative import workflow as dyn
    from video_edit_agent.creative.generation import (
        GenerationRequest,
        SceneSubmission,
        resolve_generator,
    )
    from video_edit_agent.creative.models import CreativeSceneBrief
    from video_edit_agent.creative.renderer import HyperFramesSceneRenderer

    lang = _lang()
    paths, review_dir, edl, _ = _advanced_context(video)
    lk = _pick_dynamic(review_dir, treatment, lang)
    scene = lk.dynamic
    gen = resolve_generator(review_dir)
    if gen is None:
        console.print(f"[red]{t('creative_status_no_generator', lang)}[/red]")
        raise typer.Exit(code=1)
    brief = None
    req_dir = review_dir / "creative" / "requests"
    for f in sorted(req_dir.glob("build_*.json")) if req_dir.is_dir() else []:
        try:
            data = GenerationRequest.model_validate_json(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if data.brief is not None and data.brief.brief_id == scene.provenance.brief_id:
            brief = data.brief
    if brief is None:
        console.print(f"[red]{t('creative_err_no_brief', lang)}[/red]")
        raise typer.Exit(code=1)
    ident = "revise_" + hashlib.sha256(f"{scene.recipe_hash}|{request}".encode()).hexdigest()[:12]
    sub = gen.collect(ident)
    if not isinstance(sub, SceneSubmission):
        gen.submit(GenerationRequest(
            request_id=ident, kind="revise", brief=CreativeSceneBrief.model_validate(brief.model_dump()),
            previous_source_sha256=scene.source_sha256, instructions=request,
        ))
        console.print(t("creative_revise_submitted", lang, id=ident))
        return
    problems = builder.lint_submission(sub, brief)
    if problems:
        console.print(f"[red]{'; '.join(problems)}[/red]")
        raise typer.Exit(code=1)
    r = HyperFramesSceneRenderer()
    runtime = r.runtime_info() if r.is_available() else {}
    draft = dyn.revise(review_dir, lk.treatment_id, sub, brief, paths.edit_dir, runtime=runtime, change_note=request)
    console.print(t("adv_revised", lang, note=request))
    try:
        console.print(t("adv_preview_ready", lang, path=dyn.render_preview(review_dir, draft, edl)))
    except RendererUnavailable as exc:
        console.print(f"[yellow]{exc}[/yellow]")




@creative_app.command("approve")
def creative_approve(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    treatment: str | None = typer.Option(None, "--id", help="Scene id."),
):
    """Lock the scene exactly as its current preview shows it. After this nothing is regenerated."""
    from video_edit_agent.creative import workflow as dyn
    from video_edit_agent.review import locked_treatments as locks

    lang = _lang()
    review_dir = ProjectPaths.for_source(video).edit_dir / "review"
    lk = _pick_dynamic(review_dir, treatment, lang)
    try:
        out = dyn.approve(review_dir, lk.treatment_id)
    except (dyn.PreviewStale, locks.LockedTreatmentFidelityError, KeyError) as exc:
        console.print(f"[red]{t('adv_err_preview_stale', lang)}[/red] {exc}")
        raise typer.Exit(code=1) from exc
    console.print(f"{t('adv_approved', lang)} (revision {out.revision})")


@creative_app.command("reject")
def creative_reject(
    video: Path = typer.Argument(..., exists=True, help="The video."),
    treatment: str | None = typer.Option(None, "--id", help="Scene id."),
):
    """Drop a designed scene from the edit."""
    from video_edit_agent.creative import workflow as dyn

    lang = _lang()
    review_dir = ProjectPaths.for_source(video).edit_dir / "review"
    lk = _pick_dynamic(review_dir, treatment, lang)
    dyn.reject(review_dir, lk.treatment_id)
    console.print(t("creative_rejected", lang))


if __name__ == "__main__":
    app()
