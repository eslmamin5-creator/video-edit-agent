"""Failure UX: what failed, whether the source is safe, whether finished work is kept, and the next action.

A failure is described by a short `kind`; the wording lives in the localization catalog (`p4_fail_<kind>`,
`p4_next_<kind>`), so the model/CLI never has to improvise it. A partial render is never presented as finished.
"""
from __future__ import annotations

from dataclasses import dataclass

from video_edit_agent.localization.interface import t

KINDS = (
    "disk-space", "remotion-missing", "browser-missing", "node-missing", "ffmpeg-missing", "asr-unavailable",
    "asr-model-missing", "render-failed", "bad-media", "edit-failed", "validation-failed", "blockers-remain",
    "no-permission", "stale-review",
)


@dataclass
class Failure:
    kind: str
    what: str
    source_safe: str
    work_kept: str
    next_action: str
    detail: str | None = None

    def lines(self) -> list[str]:
        out = [self.what, self.source_safe, self.work_kept, self.next_action]
        if self.detail:
            out.append(self.detail)
        return out


def classify(text: str) -> str:
    """Best-effort mapping from an error message to a kind. Only used to pick wording, never to decide behavior."""
    s = text.lower()
    rules = (
        ("disk-space", ("disk space", "no space left", "not enough disk")),
        ("remotion-missing", ("remotion is not installed", "studio install")),
        ("browser-missing", ("no chrome", "chromium", "vea_browser", "videoedit_browser")),
        ("node-missing", ("node.js", "npm was not found")),
        ("ffmpeg-missing", ("ffmpeg is required", "ffmpeg not found", "ffprobe")),
        ("asr-model-missing", ("speech model", "whisper model")),
        ("asr-unavailable", ("transcription", "no transcription provider")),
        ("bad-media", ("could not probe", "invalid data", "moov atom", "no video stream", "not a playable")),
    )
    for kind, needles in rules:
        if any(n in s for n in needles):
            return kind
    return "edit-failed"


def explain(kind: str, lang: str = "en", *, detail: str | None = None, work_kept: bool = True) -> Failure:
    if kind not in KINDS:
        kind = "edit-failed"
    return Failure(
        kind=kind,
        what=t(f"p4_fail_{kind}", lang),
        source_safe=t("p4_source_safe", lang),
        work_kept=t("p4_work_kept" if work_kept else "p4_work_none", lang),
        next_action=t(f"p4_next_{kind}", lang),
        detail=detail,
    )


__all__ = ["KINDS", "Failure", "classify", "explain"]
