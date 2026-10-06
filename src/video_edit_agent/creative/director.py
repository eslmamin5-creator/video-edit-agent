"""Creative Director: validates and filters generator proposals, deterministically and fail-closed.

The Director never invents a moment and never maps a semantic category to a look. It checks that each proposal is
grounded in the verified transcript, derives timing itself, enforces prerequisites and text provenance, applies the
restraint policy and returns an honest `no_advanced_scene` when nothing earns its place.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from video_edit_agent.advanced.workflow import source_to_timeline
from video_edit_agent.core.schemas import EDL, Word
from video_edit_agent.creative import restraint
from video_edit_agent.creative.models import (
    AllowedText,
    CreativeMomentProposal,
    DirectorDecision,
    Rejection,
    VisualDescriptor,
)

MIN_WINDOW_S = 1.0
MAX_WINDOW_S = 25.0
MIN_TEXT_CONFIDENCE = 0.8
ANCHOR_LOW_CONFIDENCE = 0.6

BAD_WINDOW = "BAD_WINDOW"
BAD_ANCHOR = "BAD_ANCHOR"
PREREQ_MISSING = "PREREQ_MISSING"
LOCK_COLLISION = "LOCK_COLLISION"
NOT_WORTH_IT = "NOT_WORTH_IT"

# Tashkeel, superscript alef, tatweel: stripped only for COMPARISON. Letters are never altered.
_MARKS = re.compile("[ً-ٰٟـ]")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def normalize(text: str) -> str:
    """Comparison form: no tashkeel/tatweel/punctuation, collapsed spaces. Never used for display."""
    return " ".join(_PUNCT.sub("", _MARKS.sub("", text)).split())


def _overlaps(a0: float, a1: float, b0: float, b1: float) -> bool:
    return a0 < b1 and b0 < a1


def _check_text(
    p: CreativeMomentProposal, words: Sequence[Word]
) -> tuple[list[AllowedText], list[str]]:
    """Keep only text that is verbatim from confident transcript words (or user-verified); demote the rest."""
    kept: list[AllowedText] = []
    uncertain = list(p.uncertain_text)
    for at in p.allowed_text:
        if at.source == "user_verified":
            kept.append(at)
            continue
        ok = False
        if at.word_start is not None and at.word_end is not None and 0 <= at.word_start <= at.word_end < len(words):
            span = words[at.word_start : at.word_end + 1]
            same = normalize(at.text) == normalize(" ".join(w.word for w in span))
            ok = same and min(w.confidence for w in span) >= MIN_TEXT_CONFIDENCE
        if ok:
            kept.append(at)
        else:
            uncertain.append(at.text)
    return kept, uncertain


def _validate_anchor(
    p: CreativeMomentProposal, words: Sequence[Word], edl: EDL
) -> tuple[Rejection | None, CreativeMomentProposal]:
    a = p.anchor
    if not (0 <= a.word_start <= a.word_end < len(words)):
        return Rejection(proposal_id=p.proposal_id, code=BAD_ANCHOR, reason="anchor word indexes out of range"), p
    span = words[a.word_start : a.word_end + 1]
    if normalize(" ".join(a.words)) != normalize(" ".join(w.word for w in span)):
        return Rejection(proposal_id=p.proposal_id, code=BAD_ANCHOR, reason="anchor words are not verbatim transcript"), p
    t0, t1 = source_to_timeline(edl, span[0].start), source_to_timeline(edl, span[-1].end)
    if t0 is None or t1 is None:
        return Rejection(proposal_id=p.proposal_id, code=BAD_ANCHOR, reason="anchor was cut from the edit"), p
    if not (p.window_start - 1e-6 <= t0 and t1 <= p.window_end + 1e-6):
        return Rejection(proposal_id=p.proposal_id, code=BAD_ANCHOR, reason="window does not contain its anchor"), p
    conf = min(w.confidence for w in span)
    anchor = a.model_copy(update={"start": round(t0, 3), "end": round(t1, 3), "confidence": round(conf, 3)})
    out = p.model_copy(update={"anchor": anchor})
    if conf < ANCHOR_LOW_CONFIDENCE:
        out = out.model_copy(update={"confidence": out.confidence * 0.7})
    return None, out


def _apply_prerequisites(p: CreativeMomentProposal) -> tuple[Rejection | None, CreativeMomentProposal]:
    missing = [q for q in p.prerequisites if q.required and not q.present]
    if not missing:
        return None, p
    if all(q.downgrade_to for q in missing):
        note = "; ".join(q.downgrade_to for q in missing)
        return None, p.model_copy(
            update={
                "concept": note,
                "assets": [],
                "confidence": p.confidence * 0.8,
                "downgraded": True,
                "prerequisites": [q.model_copy(update={"required": False}) if q in missing else q for q in p.prerequisites],
            }
        )
    ids = ", ".join(q.id for q in missing if not q.downgrade_to)
    return Rejection(proposal_id=p.proposal_id, code=PREREQ_MISSING, reason=f"missing prerequisite: {ids}"), p


def review(
    proposals: Sequence[CreativeMomentProposal],
    *,
    words: Sequence[Word],
    edl: EDL,
    locked_windows: Sequence[tuple[float, float]] = (),
    placed: Sequence[restraint.Placed] = (),
    history: Sequence[VisualDescriptor] = (),
    stable_load: Callable[[float, float], float] | None = None,
    generator_available: bool = True,
) -> DirectorDecision:
    """The Director's decision. Pure and deterministic given its inputs."""
    if not generator_available:
        return DirectorDecision(no_advanced_scene=True, no_scene_reason="no creative generator available")
    duration = edl.total_duration
    rejections: list[Rejection] = []
    viable: list[CreativeMomentProposal] = []
    for p in proposals:
        span = p.window_end - p.window_start
        if span < MIN_WINDOW_S or span > MAX_WINDOW_S or p.window_start < 0 or p.window_end > duration + 1e-6:
            rejections.append(Rejection(proposal_id=p.proposal_id, code=BAD_WINDOW, reason="window out of bounds"))
            continue
        rej, p2 = _validate_anchor(p, words, edl)
        if rej:
            rejections.append(rej)
            continue
        if any(_overlaps(p2.window_start, p2.window_end, a, b) for a, b in locked_windows):
            rejections.append(Rejection(proposal_id=p.proposal_id, code=LOCK_COLLISION, reason="overlaps an active lock"))
            continue
        rej, p3 = _apply_prerequisites(p2)
        if rej:
            rejections.append(rej)
            continue
        kept, uncertain = _check_text(p3, words)
        viable.append(p3.model_copy(update={"allowed_text": kept, "uncertain_text": uncertain}))

    accepted, notes, declined = restraint.select(
        viable, placed=placed, history=history, timeline_duration=duration, stable_load=stable_load
    )
    for pid, why in declined.items():
        rejections.append(Rejection(proposal_id=pid, code=NOT_WORTH_IT, reason=why))
    if not accepted:
        return DirectorDecision(
            rejections=rejections,
            notes=notes,
            no_advanced_scene=True,
            no_scene_reason="the stable edit is sufficient" if not rejections else "no proposal earned an advanced scene",
        )
    return DirectorDecision(accepted=accepted, rejections=rejections, notes=notes)
