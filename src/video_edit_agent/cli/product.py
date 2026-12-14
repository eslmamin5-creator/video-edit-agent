"""The conversation entry points: open a project folder, show one status, check what a request needs.

  videoedit open [folder-or-video]     inspect a folder, say what is in it, remember it (changes nothing)
  videoedit status [folder-or-video]   one concise PROJECT / RUNTIME / EDIT STATE view and the next step
  videoedit check [--creative]         what is ready for basic editing and for creative editing
  videoedit guide                      a short list of things you can say

The chat agent chooses what to run from what the user says; these commands only report and set up.
"""
from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console

from video_edit_agent.localization.interface import t
from video_edit_agent.product import home, preflight
from video_edit_agent.product import status as status_mod
from video_edit_agent.product.discovery import discover_project

app = typer.Typer(help="Open a project, see its status, check what is ready.")
console = Console(highlight=False, soft_wrap=True)


def _out(text: str = "") -> None:
    console.print(text, markup=False)


def _json_out(payload: object) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def lang_of() -> str:
    from video_edit_agent.core.config import AppConfig

    try:
        lang = AppConfig.load().interface.language
    except Exception:  # noqa: BLE001 - wording must never block a command
        lang = "auto"
    if lang != "auto":
        return lang
    import locale as _locale

    try:
        loc = _locale.getlocale()[0] or ""
    except (ValueError, TypeError):
        loc = ""
    return "ar" if loc.lower().startswith("ar") else "en"


def resolve_target(target: Path | None) -> Path:
    if target is not None:
        return Path(target)
    last = home.last_project()
    if last is None:
        _out(t("p4_open_none", lang_of()))
        raise typer.Exit(code=1)
    return Path(last["folder"])


def resolve_source_video(target: Path, lang: str) -> Path:
    """A video path from a video OR a folder. A folder with one plausible source resolves to it; otherwise the
    choices are listed and nothing is guessed."""
    p = Path(target)
    if p.is_file():
        return p
    inv = discover_project(p)
    if inv.source:
        return Path(inv.folder) / inv.source
    _out(t("p4_open_choose" if inv.sources else "p4_open_none", lang))
    for c in inv.sources:
        _out("  - " + c)
    raise typer.Exit(code=2)


@app.command("open")
def open_project(
    target: Path = typer.Argument(None, help="The project folder (or a video in it). Default: the last project."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
):
    """Use this folder: say what is in it and remember it. Nothing in the folder is moved, copied or changed."""
    lang = lang_of()
    p = resolve_target(target)
    if not p.exists():
        _out(t("p4_open_none", lang))
        raise typer.Exit(code=1)
    inv = discover_project(p)
    resumed = inv.has_edit_state
    if as_json:
        _json_out({"inventory": inv.as_dict(), "status": status_mod.collect_status(p)})
        home.remember_project(inv.folder, inv.source)
        return
    _out(t("p4_open_found", lang, folder=inv.folder))
    _out(t("p4_open_resumed" if resumed else "p4_open_new", lang))
    if inv.excluded:
        _out("  (skipped earlier output: " + ", ".join(inv.excluded[:6]) + ")")
    if inv.fonts or inv.logos or inv.guides:
        _out(f"  brand: {len(inv.logos)} logo(s), {len(inv.fonts)} font(s), {len(inv.guides)} guide(s)")
    if inv.audio:
        _out(f"  audio: {len(inv.audio)} audio/SFX file(s)")
    home.remember_project(inv.folder, inv.source)
    for line in status_mod.render_status(status_mod.collect_status(p), lang):
        _out(line)


@app.command("status")
def status(
    target: Path = typer.Argument(None, help="The project folder (or a video in it). Default: the last project."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
    details: bool = typer.Option(False, "--details", help="Troubleshooting: add the full runtime identity."),
):
    """One concise view: PROJECT, RUNTIME, EDIT STATE and what comes next."""
    lang = lang_of()
    p = resolve_target(target)
    data = status_mod.collect_status(p)
    if as_json:
        _json_out(data)
        return
    for line in status_mod.render_status(data, lang):
        _out(line)
    if details:
        from video_edit_agent.core import runtime_identity

        _out("")
        for line in runtime_identity.format_report(runtime_identity.collect_identity(Path.cwd())):
            _out(line)


def _print_group(title: str, needs: list[preflight.Need], lang: str) -> None:
    _out(title)
    for n in needs:
        mark = "[ok]     " if n.ok else "[missing]"
        _out(f"  {mark} {n.detail}")
        if not n.ok and n.fix:
            _out(f"            {t('p4_check_fix', lang)}: {n.fix}")


@app.command("check")
def check(
    video: Path = typer.Argument(None, help="Optional: a video or folder, to also check scratch space and Remotion."),
    creative: bool = typer.Option(True, "--creative/--basic-only", help="Also report what creative editing needs."),
    fetch_asr_model: bool = typer.Option(
        False, "--fetch-asr-model", help="Approve and download the local speech model now (one time).",
    ),
    as_json: bool = typer.Option(False, "--json"),
):
    """What is ready, split into basic editing and creative editing. Nothing is installed or downloaded unless
    you pass --fetch-asr-model."""
    from video_edit_agent.core.config import AppConfig

    lang = lang_of()
    cfg = AppConfig.load()
    if fetch_asr_model:
        _, model, _ = preflight.asr_model_state(cfg)
        try:
            preflight.fetch_asr_model(model)
        except Exception as exc:
            from video_edit_agent.product import failures

            for line in failures.explain("asr-model-missing", lang, detail=str(exc)).lines():
                _out(line)
            raise typer.Exit(code=1) from exc
        if not as_json:
            _out(t("p4_model_fetched", lang))
    src = edit_dir = ws = None
    if video is not None:
        p = Path(video)
        inv = discover_project(p)
        if inv.source:
            src = Path(inv.folder) / inv.source
        edit_dir = Path(inv.folder) / "edit"
        ws = edit_dir / "creative" / "workspace"
    r = preflight.readiness(needs_asr=True, creative=creative, config=cfg, video=src, edit_dir=edit_dir, workspace=ws)
    if as_json:
        _json_out(r.as_dict())
        return
    _print_group(t("p4_check_basic", lang), r.basic, lang)
    _out(t("p4_check_basic_ready", lang) if r.basic_ready else "")
    if creative:
        _print_group(t("p4_check_creative", lang), r.creative, lang)
        if not r.creative_ready:
            _out(t("p4_check_creative_not", lang))
        elif r.missing("creative"):
            _out(t("p4_check_creative_setup", lang))
        else:
            _out(t("p4_check_creative_ready", lang))


@app.command("guide")
def guide():
    """A short list of things you can say."""
    lang = lang_of()
    for i in range(1, 8):
        _out("  • " + t(f"p4_guide_{i}", lang))


__all__ = ["app", "lang_of", "resolve_source_video", "resolve_target"]
