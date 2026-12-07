"""`videoedit doctor` (spec section 28): prints the full capability matrix so
the user can see exactly what will run locally vs. via cloud providers, with
zero ambiguity about what "auto" mode will actually do.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.table import Table

from video_edit_agent.bootstrap.report import load_state
from video_edit_agent.bootstrap.setup import capability_matrix_for_project

CONFLICTING_EXTERNAL_SKILLS = ("video-ad-editor", "remotion-best-practices")

_CONFLICT_METADATA: dict[str, tuple[str, str]] = {
    "video-ad-editor": (
        "Assumes a separate Puppeteer/Canvas pipeline that conflicts with this repository's Remotion workspace.",
        (
            "Ignore this external skill here; repo-owned `creative_motion/guidance/remotion_contract/` and "
            "`videoedit studio` take absolute precedence. External files are left untouched."
        ),
    ),
    "remotion-best-practices": (
        "Can instruct raw `npx remotion studio`/`render` or standalone project creation, contradicting repo gates.",
        (
            "Follow repo-owned `creative_motion/guidance/remotion_contract/` and `videoedit studio` instead; "
            "repo rules take absolute precedence. External files are left untouched."
        ),
    ),
}


@dataclass
class ExternalSkillConflict:
    skill_name: str
    path: str
    reason: str
    guidance: str


def detect_external_skill_conflicts(
    *,
    home_dir: Path | None = None,
    search_roots: Sequence[Path] | None = None,
) -> list[ExternalSkillConflict]:
    """Strictly read-only detection of external skills that conflict with repo-owned creative gates."""
    if search_roots is None:
        base = Path(home_dir) if home_dir is not None else Path.home()
        roots: tuple[Path, ...] = (
            base / ".claude" / "skills",
            base / ".codex" / "skills",
            base / ".agents" / "skills",
        )
    else:
        roots = tuple(Path(r) for r in search_roots)

    targets = {name.lower(): name for name in CONFLICTING_EXTERNAL_SKILLS}
    seen_paths: set[str] = set()
    conflicts: list[ExternalSkillConflict] = []

    for root in roots:
        try:
            if not root.is_dir():
                continue
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue

        for entry in entries:
            try:
                if entry.is_dir():
                    key = entry.name.lower()
                elif entry.is_file() and entry.suffix.lower() == ".md":
                    key = entry.stem.lower()
                else:
                    continue
            except OSError:
                continue

            skill_name = targets.get(key)
            if skill_name is None:
                continue

            try:
                resolved = str(entry.resolve())
            except OSError:
                resolved = str(entry)

            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)

            reason, guidance = _CONFLICT_METADATA[skill_name]
            conflicts.append(
                ExternalSkillConflict(
                    skill_name=skill_name,
                    path=resolved,
                    reason=reason,
                    guidance=guidance,
                )
            )

    return conflicts


def print_doctor_report(console: Console) -> None:
    matrix = capability_matrix_for_project(Path.cwd())
    table = Table(title="videoedit doctor — capability matrix")
    table.add_column("Capability")
    table.add_column("Installed/Configured")
    table.add_column("Verified")
    table.add_column("Detail")

    for cap in matrix.values():
        status = "[green]yes[/green]" if cap.available else "[yellow]no[/yellow]"
        if cap.verified is None:
            verified = "n/a"
        elif cap.verified:
            verified = "[green]yes[/green]"
        else:
            verified = "[yellow]not yet[/yellow]"
        table.add_row(cap.name, status, verified, cap.detail)

    console.print(table)

    from video_edit_agent.core.runtime_identity import collect_identity

    ident = collect_identity(Path.cwd())
    console.print(f"[dim]{ident.header()}[/dim]")
    if ident.mismatch:
        console.print(f"[bold red]WARNING: {ident.mismatch}[/bold red]")

    if not matrix["ffmpeg"].available or not matrix["ffprobe"].available:
        console.print("[red]ffmpeg/ffprobe are required for any rendering. Install ffmpeg and re-run.[/red]")

    if not matrix["faster-whisper"].available and not matrix["gemini_key"].available and not matrix["elevenlabs_key"].available:
        console.print(
            "[yellow]No transcription path is available yet. Run `videoedit setup --profile local` "
            "for offline transcription, or set GEMINI_API_KEY / ELEVENLABS_API_KEY.[/yellow]"
        )

    state = load_state(Path.cwd())
    if state is not None:
        console.print(
            f"\nLast `videoedit setup`: profile={state.profile}, python={state.python_version}, "
            f"verified={state.last_verified_at}"
        )
    else:
        console.print("\n[yellow]No bootstrap setup state found.[/yellow] Run `videoedit setup` first.")

    conflicts = detect_external_skill_conflicts()
    if conflicts:
        console.print(
            "\n[yellow]External skill conflict(s) detected (read-only check; no external files were modified):[/yellow]"
        )
        for conflict in conflicts:
            console.print(
                f"  [yellow]- {conflict.skill_name}[/yellow] ({conflict.path}): {conflict.reason}"
            )
        console.print(
            "  [yellow]Precedence:[/yellow] repo-owned `creative_motion/guidance/remotion_contract/` and "
            "`videoedit studio` take absolute precedence over external skills."
        )


__all__ = [
    "CONFLICTING_EXTERNAL_SKILLS",
    "ExternalSkillConflict",
    "detect_external_skill_conflicts",
    "print_doctor_report",
]
