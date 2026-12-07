"""Pause policy: decide how much of the silence between two spoken phrases to keep.

A fixed "trim every gap to ~0.05 s" rule destroys delivery: rhetorical beats,
comedic timing and emphasis all live in the pauses. This module classifies each
inter-phrase gap from generic signals only (gap length, punctuation, phrase
length, fillers, word confidence, measured silence) and returns the retained
pause. The decision is persisted on the EDL clip (`pause_after_s`,
`pause_kind`) so replay is deterministic.
"""
from __future__ import annotations

from dataclasses import dataclass

from video_edit_agent.core.schemas import Segment
from video_edit_agent.editorial.false_starts import ARABIC_FILLERS, ENGLISH_FILLERS
from video_edit_agent.editorial.silence import SilenceSpan

PAUSE_NATURAL = "natural"
PAUSE_DEAD_AIR = "dead_air"
PAUSE_HESITATION = "hesitation"
PAUSE_EMPHASIS = "emphasis"
PAUSE_RHETORICAL = "rhetorical"
PAUSE_COMEDIC = "comedic"

_TERMINAL = ".!؟?…"
_QUESTION = "؟?"
_SOFT_BREAK = ":;،,-–—"
_LOW_CONFIDENCE = 0.5
_FILLERS = {f.lower() for f in ARABIC_FILLERS | ENGLISH_FILLERS}


@dataclass(frozen=True)
class PausePolicy:
    natural_max_s: float = 0.30      # a gap this short is ordinary speech rhythm: kept whole
    beat_min_s: float = 0.40         # a gap must reach this to read as a deliberate beat
    emphasis_cap_s: float = 0.80
    rhetorical_cap_s: float = 1.00
    comedic_cap_s: float = 0.90
    breath_cap_s: float = 0.35       # mid-sentence breath
    hesitation_keep_s: float = 0.20
    dead_air_min_s: float = 2.5      # beyond this a gap is accidental dead air
    dead_air_keep_s: float = 0.50
    min_keep_s: float = 0.05


DEFAULT_POLICY = PausePolicy()


@dataclass(frozen=True)
class PauseDecision:
    kind: str
    keep_s: float
    gap_s: float
    reason: str


def _last_token(seg: Segment) -> tuple[str, float]:
    if seg.words:
        w = seg.words[-1]
        return w.word.strip().strip(".,،!؟?…").lower(), w.confidence
    parts = seg.text.split()
    return (parts[-1].strip(".,،!؟?…").lower() if parts else ""), 1.0


def _first_token(seg: Segment) -> tuple[str, float]:
    if seg.words:
        w = seg.words[0]
        return w.word.strip().strip(".,،!؟?…").lower(), w.confidence
    parts = seg.text.split()
    return (parts[0].strip(".,،!؟?…").lower() if parts else ""), 1.0


def _word_count(seg: Segment) -> int:
    return len(seg.words) if seg.words else len(seg.text.split())


def _silent_fraction(start: float, end: float, silences: list[SilenceSpan]) -> float | None:
    if not silences or end <= start:
        return None
    covered = 0.0
    for s in silences:
        covered += max(0.0, min(end, s.end) - max(start, s.start))
    return covered / (end - start)


def classify_pause(
    prev: Segment,
    nxt: Segment,
    *,
    before_prev: Segment | None = None,
    silences: list[SilenceSpan] | None = None,
    policy: PausePolicy = DEFAULT_POLICY,
) -> PauseDecision:
    """Classify the gap between consecutive, uncut phrases `prev` -> `nxt`."""
    gap = max(0.0, nxt.start - prev.end)
    if gap <= policy.natural_max_s:
        return PauseDecision(PAUSE_NATURAL, gap, gap, "short gap is natural speech rhythm")

    text = prev.text.rstrip()
    last_char = text[-1:] if text else ""
    last_tok, last_conf = _last_token(prev)
    first_tok, first_conf = _first_token(nxt)

    # Hesitation: a filler hugging the gap, or a long gap that sits between
    # uncertain (low-confidence) words rather than between confident phrases.
    if last_tok in _FILLERS or first_tok in _FILLERS:
        return PauseDecision(PAUSE_HESITATION, min(gap, policy.hesitation_keep_s), gap, "filler adjacent to gap")

    # The measured silence tells whether the gap is genuinely empty; a gap
    # filled with sound (breath, room noise, unrecognised speech) is not dead air.
    silent = _silent_fraction(prev.end, nxt.start, silences or [])

    if gap >= policy.dead_air_min_s and (silent is None or silent >= 0.5):
        keep = policy.dead_air_keep_s if last_char in _TERMINAL else policy.hesitation_keep_s
        return PauseDecision(PAUSE_DEAD_AIR, min(gap, keep), gap, "long empty gap")

    uncertain = last_conf < _LOW_CONFIDENCE and first_conf < _LOW_CONFIDENCE
    if uncertain and gap >= 0.6:
        return PauseDecision(PAUSE_HESITATION, min(gap, policy.hesitation_keep_s), gap, "gap between uncertain words")

    if last_char in _TERMINAL:
        if gap >= policy.beat_min_s:
            if last_char in _QUESTION:
                return PauseDecision(PAUSE_RHETORICAL, min(gap, policy.rhetorical_cap_s), gap, "beat after a question")
            punchline = (
                before_prev is not None
                and _word_count(prev) <= 3
                and _word_count(before_prev) >= 2 * _word_count(prev)
                and nxt.start - prev.end <= 2.0
            )
            if punchline:
                return PauseDecision(PAUSE_COMEDIC, min(gap, policy.comedic_cap_s), gap, "beat after a short punchline")
            return PauseDecision(PAUSE_EMPHASIS, min(gap, policy.emphasis_cap_s), gap, "beat after a finished sentence")
        return PauseDecision(PAUSE_NATURAL, gap, gap, "short sentence gap")

    if last_char and last_char in _SOFT_BREAK and gap >= policy.beat_min_s:
        return PauseDecision(PAUSE_EMPHASIS, min(gap, policy.emphasis_cap_s), gap, "beat after a colon or comma")

    # Mid-sentence gap with no punctuation: a breath at most.
    if gap > 1.0:
        return PauseDecision(PAUSE_HESITATION, min(gap, policy.hesitation_keep_s), gap, "long mid-sentence gap")
    return PauseDecision(PAUSE_NATURAL, min(gap, policy.breath_cap_s), gap, "mid-sentence breath")
