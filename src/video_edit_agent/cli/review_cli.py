"""Chat-first review commands for the direct-Remotion creative path.

The model talks to the user and calls these with ids / ordinals / timestamps it resolved from the conversation.
They only read and write review state (see `creative_motion/review.py`); none of them parse prose, and none of
them starts a full render on its own.

  videoedit review summary|moments|moment|captions <video>
  videoedit caption build|present|approve|revise|reset|approve-all <video> ...
  videoedit moment present|approve|reject|reopen|note|remove|status <video> <ref> ...
  videoedit caption-decision show|set|recommend <video>
  videoedit full-review status|allow|revoke|render|present|approve <video>

HUMAN GATES. `moment approve`, `full-review allow` and `full-review approve` are the USER's decisions. Each needs
`--user-quote` (the user's own words, from a message they sent AFTER the item was presented) and refuses otherwise;
moments and the full render also need a presentation receipt (`moment present` / `full-review present`) for the
current revision. The agent presents, then STOPS and waits for the user's next message. It never supplies a quote
the user did not write, and a valid render or a passing QA check is not an approval.
"""
from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from video_edit_agent.core.project import ProjectPaths
from video_edit_agent.creative_motion import audio_check as rv_audio
from video_edit_agent.creative_motion import review as rv
from video_edit_agent.creative_motion import workspace

review_app = typer.Typer(help="Review state in chat: summary, captions, creative moments.")
asset_app = typer.Typer(help="Human approval gate for cloud-generated creative assets.")
review_app.add_typer(asset_app, name="asset")
caption_app = typer.Typer(help="Caption review actions (display text only; the transcript is never edited).")
caption_decision_app = typer.Typer(help="The persisted INCLUDE / EXCLUDE / ASK_USER caption decision.")
moment_app = typer.Typer(help="Creative moment review actions.")
full_app = typer.Typer(help="The explicit full-review gate and revisioned full renders.")
console = Console(highlight=False, soft_wrap=True)


def _out(text: str = "") -> None:
    console.print(text, markup=False)


def _ctx(video: Path) -> tuple[Path, Path, Path, str]:
    p = Path(video)
    edit_dir = p if p.is_dir() else ProjectPaths.for_source(p).edit_dir
    manifest = workspace.load_manifest(edit_dir)
    if manifest is None:
        console.print(f"[red]No creative workspace yet. Run: videoedit studio init {video}[/red]")
        raise typer.Exit(code=1)
    return edit_dir, workspace.creative_dir(edit_dir), workspace.workspace_dir(edit_dir), manifest["clean"]["sha"]


def _guard(fn):
    try:
        return fn()
    except rv.ReviewError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc


def _moment_block(cdir: Path, v: rv.MomentView, *, frames: bool = True) -> None:
    flags = []
    if v.stale and v.has_preview:
        flags.append("STALE preview")
    if v.invalidated:
        flags.append("approval invalidated")
    _out(f"[{v.ordinal}] {v.id}  {rv.fmt_time(v.start)}–{rv.fmt_time(v.end)}  {v.stage}  r{v.revision}"
         + (f"  ({'; '.join(flags)})" if flags else ""))
    if v.concept:
        _out(f"    concept: {v.concept}")
    if v.why:
        _out(f"    why: {v.why}")
    if v.invalidated:
        _out(f"    note: {v.invalidated}")
    if v.note:
        _out(f"    user note: {v.note}")
    if v.agent_note:
        _out(f"    agent note (not user feedback): {v.agent_note}")
    if v.approval:
        _out(f"    approved by the user: \"{v.approval.get('quote', '')}\" ({v.approval.get('at', '')})")
    if v.has_preview:
        _out(f"    PREVIEW {cdir / v.preview}")
        if frames:
            try:
                for rel in rv.review_frames(cdir, v):
                    _out(f"    IMAGE {cdir / rel}")
            except (OSError, RuntimeError, ValueError) as exc:  # stills are a convenience; the MP4 is authoritative
                _out(f"    (could not extract review frames: {exc})")
    else:
        _out("    (no preview rendered yet)")


def _print_summary(s: rv.Summary) -> None:
    if s.captions is None:
        _out("CAPTIONS: not active")
    else:
        done = sum(1 for c in s.captions if c.status == rv.APPROVED)
        low = sum(1 for c in s.captions if c.low_confidence and c.status != rv.APPROVED)
        _out(f"CAPTIONS: reviewed {done}/{len(s.captions)} | pending {len(s.captions) - done} | "
             f"low confidence pending {low}")
    d = s.caption_decision
    if d is None:
        _out("CAPTION DECISION: not made")
    else:
        _out(f"CAPTION DECISION: {d['decision']} ({d.get('decided_by', 'agent')}): {d.get('reason', '')}")
    c = s.counts()
    ready = sum(1 for m in s.moments if m.stage == rv.READY_FOR_REVIEW)
    shown = sum(1 for m in s.moments if m.stage == rv.PRESENTED_FOR_REVIEW)
    _out(f"CREATIVE: user-approved {c[rv.APPROVED]} | needs revision {c[rv.NEEDS_REVISION]} | "
         f"ready for review {ready} | presented, awaiting the user {shown} | "
         f"other pending {c[rv.PENDING] - ready - shown} | rejected {c[rv.REJECTED]}")
    _out(f"BLOCKERS: {len(s.blockers)}")
    for b in s.blockers:
        _out(f"  - {b}")


@review_app.command("summary")
def review_summary(video: Path = typer.Argument(..., exists=True)):
    """One concise view: captions reviewed, creative moment states, blocker count."""
    _, cdir, ws, sha = _ctx(video)
    _print_summary(rv.summary(cdir, ws, sha))
    full = rv.full_state(cdir)
    if full.get("final"):
        _out(f"FULL REVIEW: v{int(full['final']['version']):03d} approved as the whole video")
    elif full.get("versions"):
        _out(f"FULL REVIEW: v{int(full['versions'][-1]['version']):03d} rendered, whole-video approval pending")
    else:
        _out("FULL REVIEW: not rendered")


@review_app.command("moments")
def review_moments(
    video: Path = typer.Argument(..., exists=True),
    no_frames: bool = typer.Option(False, "--no-frames", help="Skip representative stills."),
):
    """Every moment, numbered in time order, with its range, concept, status, preview and stills."""
    _, cdir, ws, sha = _ctx(video)
    views = rv.sync(cdir, ws, sha)
    if not views:
        _out("No creative moments are registered yet.")
        return
    pending = sum(1 for v in views if v.status != rv.APPROVED)
    _out(f"{len(views)} moments ({pending} not approved)")
    for v in views:
        _moment_block(cdir, v, frames=not no_frames)


@review_app.command("moment")
def review_moment(video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...)):
    """One moment by id, number, first/last or time (00:37)."""
    _, cdir, ws, sha = _ctx(video)
    view = _guard(lambda: rv.resolve_moment(rv.sync(cdir, ws, sha), ref))
    _moment_block(cdir, view)


@review_app.command("captions")
def review_captions(video: Path = typer.Argument(..., exists=True)):
    """The displayed caption blocks with stable ids. Prints nothing invented when captions are not active."""
    _, cdir, _, _ = _ctx(video)
    if not rv.captions_active(cdir):
        _out("Captions are not active for this project.")
        return
    for c in rv.caption_views(cdir):
        tags = [c.status.lower()]
        if c.edited:
            tags.append("edited")
        if c.override_stale:
            tags.append("edit stale: source text changed")
        low = "  confidence: low" if c.low_confidence else ""
        _out(f"[{c.id}] {rv.fmt_time(c.start)}–{rv.fmt_time(c.end)} \"{c.displayed}\"{low}  ({', '.join(tags)})")
        if c.edited:
            _out(f"      source: \"{c.verbatim}\"")


_QUOTE = typer.Option(
    None, "--user-quote",
    help="The user's own words for this decision, from a message they sent after seeing the item.",
)


# ---- captions ------------------------------------------------------------------------------------------------


def _caption_line(c: rv.CaptionView) -> None:
    _out(f"[{c.id}] {rv.fmt_time(c.start)}–{rv.fmt_time(c.end)} \"{c.displayed}\"  {c.status}"
         + ("  edited" if c.edited else ""))


@caption_app.command("build")
def caption_build(video: Path = typer.Argument(..., exists=True)):
    """Activate captions: verbatim blocks from the clean-timeline transcript, with stable ids."""
    _, cdir, ws, _ = _ctx(video)
    blocks = rv.build_caption_blocks(cdir, ws / "public" / "transcript.json")
    _out(f"{len(blocks)} caption blocks created from the transcript (text kept verbatim).")


@caption_app.command("present")
def caption_present(video: Path = typer.Argument(..., exists=True)):
    """Show every caption block in chat (stable ids + timestamps) and record that they were presented. Then STOP:
    the user's reply is the review."""
    _, cdir, _, _ = _ctx(video)
    views = _guard(lambda: rv.present_captions(cdir))
    for c in views:
        flags = ("  (edited)" if c.edited else "") + ("  (low confidence)" if c.low_confidence else "")
        _out(f"[{c.id:02d}] {rv.fmt_time(c.start)}–{rv.fmt_time(c.end)}")
        _out(f'"{c.displayed}"{flags}')
        _out()
    _out("Presented. Wait for the user's wording review before approving or revising anything.")


@caption_app.command("approve")
def caption_approve(
    video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...), user_quote: str | None = _QUOTE,
):
    """Approve a caption block by id or timestamp (the user's decision: needs --user-quote and a presentation)."""
    _, cdir, _, _ = _ctx(video)
    for c in _guard(lambda: rv.caption_action(cdir, ref, "approve", user_quote=user_quote)):
        _caption_line(c)


@caption_app.command("revise")
def caption_revise(
    video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...), text: str = typer.Argument(...),
    user_quote: str | None = _QUOTE,
):
    """Change the DISPLAYED text of a block (the verbatim transcript stays as it was). Needs the user's words."""
    _, cdir, _, _ = _ctx(video)
    for c in _guard(lambda: rv.caption_action(cdir, ref, "revise", text=text, user_quote=user_quote)):
        _caption_line(c)
        _out(f'      source: "{c.verbatim}"')


@caption_app.command("reset")
def caption_reset(video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...)):
    """Drop the display edit of a block and return it to the verbatim text."""
    _, cdir, _, _ = _ctx(video)
    for c in _guard(lambda: rv.caption_action(cdir, ref, "reset")):
        _caption_line(c)


@caption_app.command("approve-all")
def caption_approve_all(video: Path = typer.Argument(..., exists=True), user_quote: str | None = _QUOTE):
    """Approve every caption block as displayed (needs --user-quote and a presentation)."""
    _, cdir, _, _ = _ctx(video)
    done = _guard(lambda: rv.caption_action(cdir, None, "approve-all", user_quote=user_quote))
    _out(f"{len(done)} caption blocks approved.")


# ---- moments -------------------------------------------------------------------------------------------------


def _moment_cmd(video: Path, ref: str, action: str, **kw) -> rv.MomentView:
    _, cdir, ws, sha = _ctx(video)
    return _guard(lambda: rv.moment_action(cdir, ws, sha, ref, action, **kw))




@moment_app.command("present")
def moment_present(video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...)):
    """Record that this moment (as it is now) was shown to the user. Then STOP and wait for their answer."""
    v = _moment_cmd(video, ref, "present")
    _out(f"Moment {v.id} presented for review (r{v.revision}). Stop here: wait for the user's answer; "
         "do not approve it yourself.")


@moment_app.command("approve")
def moment_approve(
    video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...), user_quote: str = _QUOTE,
):
    """Record the USER's approval of a presented moment. Refused without --user-quote or a presentation receipt."""
    v = _moment_cmd(video, ref, "approve", user_quote=user_quote)
    _out(f"Moment {v.id} approved by the user (r{v.revision}).")


@moment_app.command("reject")
def moment_reject(
    video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...), user_quote: str = _QUOTE,
):
    """Reject a moment's design. It stays a blocker until it is redone (reopen) or removed."""
    v = _moment_cmd(video, ref, "reject", user_quote=user_quote)
    _out(f"Moment {v.id} rejected.")


@moment_app.command("reopen")
def moment_reopen(video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...)):
    """Put a moment back to PENDING (keeps its note)."""
    v = _moment_cmd(video, ref, "reopen")
    _out(f"Moment {v.id} reopened: {v.status}.")


@moment_app.command("note")
def moment_note(
    video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...), text: str = typer.Argument(...),
    keep_status: bool = typer.Option(False, "--keep-status", help="Record the note without marking NEEDS_REVISION."),
    user_quote: str = _QUOTE,
):
    """User feedback (with --user-quote) marks the moment NEEDS_REVISION unless --keep-status. Without
    --user-quote the text is only the agent's own remark: it is not feedback and changes no status."""
    v = _moment_cmd(video, ref, "note", note=text, keep_status=keep_status, user_quote=user_quote)
    if user_quote:
        _out(f"Moment {v.id}: {v.status}. Note kept: {v.note}")
    else:
        _out(f"Moment {v.id}: agent note recorded (not user feedback; status unchanged: {v.status}).")


@moment_app.command("remove")
def moment_remove(video: Path = typer.Argument(..., exists=True), ref: str = typer.Argument(...)):
    """Take a moment out of the registry (the model removes its TSX; the removal is recorded)."""
    v = _moment_cmd(video, ref, "remove")
    _out(f"Moment {v.id} ({rv.fmt_time(v.start)}–{rv.fmt_time(v.end)}) removed from the registry. "
         "Remove its composition from src/ too.")


@moment_app.command("status")
def moment_status(video: Path = typer.Argument(..., exists=True)):
    """Compact status of every moment."""
    _, cdir, ws, sha = _ctx(video)
    for v in rv.sync(cdir, ws, sha):
        _out(f"[{v.ordinal}] {v.id}  {rv.fmt_time(v.start)}–{rv.fmt_time(v.end)}  {v.stage}  r{v.revision}"
             + ("  STALE" if v.stale and v.has_preview else "") + (f"  note: {v.note}" if v.note else ""))


# ---- full review -----------------------------------------------------------------------------------------------


@full_app.command("status")
def full_status(video: Path = typer.Argument(..., exists=True)):
    """Blockers, permission state and the versions rendered so far."""
    _, cdir, ws, sha = _ctx(video)
    s = rv.summary(cdir, ws, sha)
    full = rv.full_state(cdir)
    _out(f"BLOCKERS: {len(s.blockers)}")
    for b in s.blockers:
        _out(f"  - {b}")
    perm = full.get("permission")
    _out("PERMISSION: " + (f"granted by the user {perm['granted_at']}" if perm else "not granted"))
    for r in full.get("versions", []):
        stage = "USER_APPROVED" if r.get("approved") else (
            "PRESENTED_FOR_REVIEW" if r.get("presented") else "READY_FOR_REVIEW")
        _out(f"v{int(r['version']):03d}  {r['file']}  {r.get('duration_s')}s  {stage}")
    if not full.get("versions"):
        _out("No full review render yet.")


@full_app.command("allow")
def full_allow(video: Path = typer.Argument(..., exists=True), user_quote: str = _QUOTE):
    """Record the USER's explicit permission for ONE full review render. Needs --user-quote; refused while
    blockers remain."""
    _, cdir, ws, sha = _ctx(video)
    _guard(lambda: rv.grant_full_review(cdir, ws, sha, user_quote=user_quote))
    _out("Permission recorded for one full review render. Run: videoedit full-review render")


@full_app.command("revoke")
def full_revoke(video: Path = typer.Argument(..., exists=True)):
    """Withdraw the recorded permission."""
    _, cdir, _, _ = _ctx(video)
    rv.revoke_full_review(cdir)
    _out("Permission withdrawn.")


def _lang() -> str:
    from video_edit_agent.cli.product import lang_of

    return lang_of()


def _full_failure(kind: str, detail: str):
    from video_edit_agent.product import failures

    for line in failures.explain(kind, _lang(), detail=detail, work_kept=True).lines():
        _out(line)
    raise typer.Exit(code=1)


def _set_aside(out: Path) -> Path | None:
    """A render that failed or did not validate is renamed so it can never be mistaken for a review version."""
    if not out.exists():
        return None
    dest = out.with_name(f"failed_{out.name}")
    try:
        if dest.exists():
            dest.unlink()
        out.rename(dest)
    except OSError:
        return None
    return dest


@full_app.command("render")
def full_render(
    video: Path = typer.Argument(..., exists=True),
    half_size: bool = typer.Option(False, "--half-size", help="Half-size render instead of full resolution."),
):
    """Render the complete review as full_review_vNNN.mp4. Needs zero blockers AND recorded permission."""
    from video_edit_agent.cli.studio import _temp_root
    from video_edit_agent.core.media import probe
    from video_edit_agent.creative_motion import audio_check, tools
    from video_edit_agent.creative_motion import runtime as runtime_mod

    edit_dir, cdir, ws, sha = _ctx(video)
    _guard(lambda: rv.require_full_review_permission(cdir, ws, sha))
    version = rv.next_full_version(cdir)
    out = cdir / "previews" / f"{rv.FULL_PREFIX}{version:03d}.mp4"
    if out.exists():
        console.print(f"[red]{out.name} already exists; full reviews are never overwritten.[/red]")
        raise typer.Exit(code=1)
    temp = _temp_root(edit_dir)
    try:
        tools.render(ws, out, preview=half_size, temp=temp,
                     on_warning=lambda w: console.print(f"[yellow]{w}[/yellow]"))
    except runtime_mod.StudioUnavailable as exc:
        _set_aside(out)
        _full_failure("remotion-missing", str(exc))
    except Exception as exc:  # noqa: BLE001 - any render failure: say it plainly, keep nothing half-finished
        _set_aside(out)
        _full_failure("render-failed", str(exc))
    problems: list[str] = []
    try:
        audio = audio_check.check_render_audio(
            out, ws / "public" / "clean.mp4", allow_silent=audio_check.is_intentionally_silent(cdir),
        )
        problems += audio.problems
    except (RuntimeError, ValueError) as exc:
        problems.append(f"audio could not be verified: {exc}")
        audio = None
    meta = rv._read(ws / "public" / "meta.json", {})
    expected = (meta["durationInFrames"] / meta["fps"]) if meta.get("fps") and meta.get("durationInFrames") else None
    got = probe(out).duration
    if expected and abs(got - expected) > max(0.5, expected * 0.05):
        problems.append(f"duration {got:.1f}s differs from the expected {expected:.1f}s")
    if problems:
        for p in problems:
            console.print(f"[bold red]{p}[/bold red]")
        aside = _set_aside(out)
        console.print(
            f"[red]{(aside or out).name} was not recorded as a review version; it is NOT a finished render. "
            f"Permission is kept, so you can render again.[/red]"
        )
        raise typer.Exit(code=1)
    rec = rv.record_full_review(
        cdir, ws, sha, version=version, rel_path=out.relative_to(cdir).as_posix(), duration_s=round(got, 2),
        audio=audio.as_dict() if audio else {}, expected_duration_s=round(expected, 2) if expected else None,
    )
    _out(f"Full review v{version:03d}: {out}")
    _out(f"duration {got:.1f}s | audio ok | sources archived at {cdir / rec['sources_archive']}")
    _out("This is a review render, not final: whole-video approval is a separate step.")


@full_app.command("present")
def full_present(
    video: Path = typer.Argument(..., exists=True),
    version: int | None = typer.Option(None, "--version", help="Default: the latest."),
):
    """Record that the full review render was shown to the user. Then STOP and wait for their answer."""
    _, cdir, ws, sha = _ctx(video)
    rec = _guard(lambda: rv.present_full_review(cdir, ws, sha, version))
    _out(f"Full review v{int(rec['version']):03d} presented for review. Stop here: whole-video approval is "
         "the user's decision.")


@full_app.command("approve")
def full_approve(
    video: Path = typer.Argument(..., exists=True),
    version: int | None = typer.Option(None, "--version", help="Default: the latest."),
    user_quote: str = _QUOTE,
):
    """Whole-video approval by the USER of a presented full review render; exports it to the final output.
    Needs --user-quote and a presentation receipt."""
    from video_edit_agent.localization.interface import t
    from video_edit_agent.product import final_export

    lang = _lang()
    edit_dir, cdir, ws, sha = _ctx(video)
    if not (user_quote or "").strip():
        _guard(lambda: rv.approve_full_review(cdir, ws, sha, version, user_quote=user_quote))  # raises: no quote
    state = rv.full_state(cdir)
    versions = state.get("versions", [])
    chosen = next(
        (r for r in versions if (version is None and r is versions[-1]) or r.get("version") == version), None,
    )
    original = Path(video) if Path(video).is_file() else None
    if chosen is not None:
        # Validate BEFORE recording approval: an unplayable / silent / wrong-length render is never "approved".
        expect_audio = not rv_audio.is_intentionally_silent(cdir)
        val = final_export.validate_render(
            cdir / chosen["file"], expected_duration=chosen.get("duration_s"), expect_audio=expect_audio,
        )
        if not val.ok:
            _out(t("p4_final_refused", lang, why="; ".join(val.problems)))
            raise typer.Exit(code=1)
    rec = _guard(lambda: rv.approve_full_review(cdir, ws, sha, version, user_quote=user_quote))
    _out(f"Full review v{int(rec['version']):03d} approved by the user as the whole video.")
    try:
        done = final_export.export_final(
            edit_dir, cdir / rec["file"], original=original, review_version=int(rec["version"]),
            expected_duration=rec.get("duration_s"), expect_audio=not rv_audio.is_intentionally_silent(cdir),
        )
    except ValueError as exc:
        _out(t("p4_final_refused", lang, why=str(exc)))
        raise typer.Exit(code=1) from exc
    _out(t("p4_final_exported", lang, path=edit_dir / done["file"], dur=done["duration_s"]))
    _out("Earlier full-review versions are kept; your original was not changed.")


# ---- the caption decision ------------------------------------------------------------------------------------


@caption_decision_app.command("show")
def caption_decision_show(video: Path = typer.Argument(..., exists=True)):
    """The persisted caption decision (or that none was made yet)."""
    _, cdir, _, _ = _ctx(video)
    d = rv.caption_decision(cdir)
    if d is None:
        _out("CAPTION DECISION: not made (INCLUDE, EXCLUDE or ASK_USER is required before review can finish).")
        return
    _out(f"CAPTION DECISION: {d['decision']} ({d.get('decided_by', 'agent')}): {d.get('reason', '')}")
    for e in d.get("evidence", []):
        _out(f"  evidence: {e}")


@caption_decision_app.command("set")
def caption_decision_set(
    video: Path = typer.Argument(..., exists=True),
    decision: str = typer.Argument(..., help="INCLUDE | EXCLUDE | ASK_USER"),
    reason: str = typer.Option(..., "--reason", help="Short reason."),
    evidence: list[str] = typer.Option([], "--evidence", help="Repeatable: request / reference / spoken / format."),
    user_quote: str = _QUOTE,
):
    """Record the caption decision. Resolving an ASK_USER needs the user's answer (--user-quote)."""
    _, cdir, _, _ = _ctx(video)
    d = _guard(lambda: rv.set_caption_decision(cdir, decision, reason, evidence=evidence, user_quote=user_quote))
    _out(f"Caption decision: {d['decision']} ({d['decided_by']}): {d['reason']}")
    if d["decision"] == rv.INCLUDE:
        _out("Build the caption blocks: videoedit caption build <video>")
    elif d["decision"] == rv.ASK_USER:
        _out("Ask the user in chat, then stop and wait for their answer.")


@caption_decision_app.command("recommend")
def caption_decision_recommend(
    references_total: int = typer.Option(0, "--references"),
    references_with_captions: int = typer.Option(0, "--references-with-captions"),
    user_request: str = typer.Option("", "--user-request", help="yes | no | (empty: not asked)"),
    no_speech: bool = typer.Option(False, "--no-speech"),
    target_format: str = typer.Option("", "--format"),
):
    """A deterministic starting point from the evidence. It is input to the decision, not the decision."""
    r = rv.recommend_caption_decision(
        user_request=user_request or None, references_total=references_total,
        references_with_captions=references_with_captions, has_spoken_content=not no_speech,
        target_format=target_format,
    )
    _out(f"{r['decision']} ({r['strength']}): {r['reason']}")


# ---- cloud asset generation approval gate --------------------------------------------------------------------


def _redact(text: str) -> str:
    from video_edit_agent.creative_motion import reference_analysis as ref_analysis_mod

    return ref_analysis_mod.redact_secrets(text)


@asset_app.command("status")
def asset_status(video: Path = typer.Argument(..., exists=True)):
    """Show tracked cloud asset generation approvals and asset_manifest.json statuses if present."""
    from video_edit_agent.creative_motion import asset_router

    _, cdir, _, _ = _ctx(video)
    views = rv.asset_generation_views(cdir)
    manifest_doc = asset_router.load_asset_manifest(cdir)
    manifest_assets = manifest_doc.get("assets", []) if isinstance(manifest_doc, dict) else []

    if not views and not manifest_assets:
        _out("No asset manifest or asset generation approvals recorded yet.")
        return

    if manifest_assets:
        _out(f"ASSET MANIFEST ({len(manifest_assets)}):")
        for entry in manifest_assets:
            if not isinstance(entry, dict):
                continue
            aid = entry.get("asset_id", "?")
            tier = entry.get("selected_tier") or "none"
            status_val = entry.get("status") or "?"
            req = "required" if entry.get("required") else "optional"
            line = f"  {aid}  [{req}]  tier={tier}  status={status_val}"
            if entry.get("public_path"):
                line += f"  public={entry['public_path']}"
            if entry.get("fallback_reason"):
                line += f"  reason={entry['fallback_reason']}"
            _out(_redact(line))
            if entry.get("fallback_plan"):
                _out(_redact(f"    fallback: {entry['fallback_plan']}"))

    if views:
        _out(f"ASSET GENERATION APPROVALS ({len(views)}):")
        for v in views:
            line = f"  {v.asset_id}  {v.status}"
            if v.prompt:
                line += f'  prompt="{v.prompt}"'
            _out(_redact(line))
            if v.approval:
                _out(_redact(
                    f'    approved by the user: "{v.approval.get("quote", "")}" ({v.approval.get("at", "")})'
                ))
            elif v.feedback:
                _out(_redact(
                    f'    user feedback: "{v.feedback.get("quote", "")}" ({v.feedback.get("at", "")})'
                ))


@asset_app.command("present")
def asset_present(
    video: Path = typer.Argument(..., exists=True),
    asset_id: str = typer.Argument(..., help="Asset ID from asset_manifest.json."),
    prompt: str = typer.Option("", "--prompt", help="Proposed generation prompt shown to the user."),
):
    """Record that a cloud asset generation request was shown to the user. Then STOP and wait for their reply."""
    _, cdir, _, _ = _ctx(video)
    v = _guard(lambda: rv.present_asset_generation(cdir, asset_id, prompt=prompt))
    _out(_redact(
        f"Asset generation for {v.asset_id} presented for review ({v.status}). "
        "Stop here: wait for the user's explicit answer before approving or generating."
    ))
    if v.prompt:
        _out(_redact(f"  prompt: {v.prompt}"))


@asset_app.command("approve")
def asset_approve(
    video: Path = typer.Argument(..., exists=True),
    asset_id: str = typer.Argument(..., help="Asset ID from asset_manifest.json."),
    user_quote: str | None = _QUOTE,
    prompt: str | None = typer.Option(None, "--prompt", help="Optional confirmed generation prompt."),
):
    """Record the USER's explicit approval for cloud asset generation. Needs --user-quote and prior presentation."""
    _, cdir, _, _ = _ctx(video)
    v = _guard(lambda: rv.approve_asset_generation(cdir, asset_id, user_quote=user_quote, prompt=prompt))
    _out(_redact(f"Asset generation for {v.asset_id} approved by the user ({v.status})."))


@asset_app.command("reject")
def asset_reject(
    video: Path = typer.Argument(..., exists=True),
    asset_id: str = typer.Argument(..., help="Asset ID from asset_manifest.json."),
    user_quote: str | None = _QUOTE,
):
    """Reject cloud asset generation for this asset and clear any prior approval."""
    _, cdir, _, _ = _ctx(video)
    v = _guard(lambda: rv.reject_asset_generation(cdir, asset_id, user_quote=user_quote))
    _out(_redact(f"Asset generation for {v.asset_id} rejected ({v.status})."))


@asset_app.command("revoke")
def asset_revoke(
    video: Path = typer.Argument(..., exists=True),
    asset_id: str = typer.Argument(..., help="Asset ID from asset_manifest.json."),
):
    """Withdraw a previously recorded asset generation approval and presentation receipt."""
    _, cdir, _, _ = _ctx(video)
    v = _guard(lambda: rv.revoke_asset_generation(cdir, asset_id))
    _out(_redact(f"Asset generation for {v.asset_id} revoked ({v.status})."))


__all__ = ["asset_app", "caption_app", "caption_decision_app", "full_app", "moment_app", "review_app"]
