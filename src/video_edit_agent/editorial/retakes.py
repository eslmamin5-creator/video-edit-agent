"""Multi-signal retake / false-start detection.

Whole-phrase token overlap alone misses the common real-world cases: a sentence
abandoned half way and restarted, a clause repeated after a hesitation, wording
corrected on the second try. Equally, a single overlap threshold would delete
deliberate rhetorical repetition. So no single score decides: text similarity,
temporal proximity, incomplete-vs-complete delivery, filler/hesitation signals,
transcript confidence and clause structure are combined, and when the evidence
is not clear the segment is KEPT (fail conservative).
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from video_edit_agent.core.schemas import Segment
from video_edit_agent.editorial.false_starts import ARABIC_FILLERS, ENGLISH_FILLERS
from video_edit_agent.editorial.repetition import _normalize

KIND_RETAKE = "retake"
KIND_PARTIAL = "partial_false_start"
KIND_RESTART = "restart"
KIND_CORRECTED = "corrected_wording"
KIND_STUTTER = "repeated_clause"

_TERMINAL = ".!؟?…"
_FILLERS = {f.lower() for f in ARABIC_FILLERS | ENGLISH_FILLERS}
_CORRECTION_MARKERS = {"لا", "اقصد", "أقصد", "قصدي", "sorry", "no", "wait", "i mean", "اسف", "آسف"}
_WINDOW = 4            # how many following segments are considered a candidate restart
_MAX_GAP_S = 12.0
_MIN_SCORE = 0.65
_LOW_CONFIDENCE = 0.5


@dataclass
class RetakeFinding:
    segment_id: str          # the abandoned (earlier) segment to drop
    superseded_by: str
    kind: str
    score: float
    signals: dict[str, float] = field(default_factory=dict)


@dataclass
class StutterSpan:
    segment_id: str
    start: float             # source seconds, word boundary
    end: float
    kind: str = KIND_STUTTER
    text: str = ""


def _tokens(seg: Segment) -> list[str]:
    return [t for t in _normalize(seg.text).split() if t]


def _is_complete(seg: Segment) -> bool:
    return seg.text.rstrip()[-1:] in _TERMINAL


def _mean_conf(seg: Segment) -> float:
    if not seg.words:
        return 1.0
    return sum(w.confidence for w in seg.words) / len(seg.words)


def _common_prefix(a: list[str], b: list[str]) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _cut_off(a: list[str], b: list[str]) -> bool:
    """True when `a` ends on a truncated word (its last token is a strict
    prefix of the token at the same place in `b`)."""
    if not a or len(b) < len(a):
        return False
    last, other = a[-1], b[len(a) - 1]
    return len(last) < len(other) and other.startswith(last) and a[:-1] == b[: len(a) - 1]


def _a_incomplete(a: Segment, ta: list[str], tb: list[str]) -> tuple[float, bool]:
    """(strength 0..1 that `a` was abandoned, has_filler_tail)."""
    score = 0.0
    if not _is_complete(a):
        score += 0.4
    if a.text.rstrip()[-1:] in "-–—…" or a.text.rstrip().endswith("..."):
        score += 0.3
    if _cut_off(ta, tb):
        score += 0.3
    if len(ta) < 0.75 * len(tb):
        score += 0.2
    if a.words and a.words[-1].confidence < _LOW_CONFIDENCE:
        score += 0.15
    tail_filler = bool(ta) and ta[-1] in _FILLERS
    if tail_filler:
        score += 0.25
    return min(1.0, score), tail_filler


def _proximity(gap: float) -> float:
    if gap <= 1.5:
        return 1.0
    if gap <= 4.0:
        return 0.7
    if gap <= 8.0:
        return 0.3
    return 0.0


def _is_deliberate_repetition(a: Segment, b: Segment, ta: list[str], tb: list[str], sim: float) -> bool:
    """Rhetorical / emphatic repetition: both deliveries are finished, clean and
    short, or they share an opening but complete it differently (anaphora)."""
    if not (_is_complete(a) and _is_complete(b)):
        return False
    clean = _mean_conf(a) >= 0.8 and _mean_conf(b) >= 0.8
    if not clean:
        return False
    if max(len(ta), len(tb)) <= 4 and sim >= 0.7:
        return True
    prefix = _common_prefix(ta, tb)
    # same opening, different completion
    return prefix >= 1 and len(ta) > prefix and len(tb) > prefix and ta[prefix:] != tb[prefix:] and sim < 0.9


def inspect_pair(a: Segment, b: Segment) -> tuple[RetakeFinding | None, str | None]:
    """(finding, preserve_reason). `preserve_reason` is set only for a pair that LOOKS like a repetition but was
    deliberately left alone, and says why, so a report can show what was kept and for what reason."""
    ta, tb = _tokens(a), _tokens(b)
    if len(ta) < 2 or len(tb) < 2:
        return None, None
    gap = b.start - a.end
    if gap > _MAX_GAP_S or gap < -0.1:
        return None, None

    seq = difflib.SequenceMatcher(None, ta, tb).ratio()
    prefix = _common_prefix(ta, tb)
    prefix_ratio = prefix / len(ta)
    contain = len(set(ta) & set(tb)) / len(set(ta))
    sim = max(seq, prefix_ratio if prefix >= 2 else 0.0)
    if sim < 0.5 and contain < 0.8:
        return None, None

    if _is_deliberate_repetition(a, b, ta, tb, sim):
        return None, (
            "deliberate repetition: both lines are finished and delivered cleanly "
            "(emphasis, contrast or rhetorical parallel)"
        )

    incomplete, tail_filler = _a_incomplete(a, ta, tb)
    prox = _proximity(gap)
    b_better = 1.0 if (_is_complete(b) or len(tb) > len(ta)) else 0.0
    conf_delta = 1.0 if _mean_conf(b) >= _mean_conf(a) else 0.0
    starts_with_marker = tb[0] in _CORRECTION_MARKERS or " ".join(tb[:2]) in _CORRECTION_MARKERS
    filler = 1.0 if (tail_filler or any(t in _FILLERS for t in ta)) else 0.0

    score = (
        0.35 * sim
        + 0.20 * incomplete
        + 0.15 * prox
        + 0.10 * filler
        + 0.10 * conf_delta
        + 0.10 * b_better
    )
    signals = {
        "sequence_similarity": round(seq, 3), "prefix_ratio": round(prefix_ratio, 3),
        "containment": round(contain, 3), "incomplete": round(incomplete, 3),
        "proximity": round(prox, 3), "filler": filler, "confidence_delta": conf_delta,
        "gap_s": round(gap, 3),
    }

    if score < _MIN_SCORE or not b_better:
        return None, "similar wording, but no sign the earlier line was abandoned or corrected"

    # The earlier take is only dropped when it is either clearly abandoned or a
    # near-complete restatement; two finished, similar-but-different sentences
    # are left alone.
    if incomplete >= 0.4 and prefix >= 2 and prefix_ratio >= 0.5:
        kind = KIND_PARTIAL if prefix == len(ta) or prefix_ratio >= 0.8 else KIND_RESTART
    elif incomplete >= 0.4 and contain >= 0.6:
        kind = KIND_RESTART
    elif starts_with_marker and sim >= 0.6:
        kind = KIND_CORRECTED
    elif seq >= 0.75 and prox >= 0.7:
        # Two finished deliveries of the same line are only a retake when the later one is clearly the stronger
        # (the earlier one hesitant/less confident, or the later one fuller). Equal strength may be emphasis: keep.
        stronger = (
            incomplete >= 0.2 or filler > 0
            or _mean_conf(b) - _mean_conf(a) >= 0.08 or len(tb) >= 1.2 * len(ta)
        )
        if not stronger:
            return None, "two equally strong finished deliveries of the same line; kept in case it is emphasis"
        kind = KIND_RETAKE
    else:
        return None, "similar but different finished lines; kept"
    return RetakeFinding(
        segment_id=a.id, superseded_by=b.id, kind=kind, score=round(score, 3), signals=signals,
    ), None


def _pair_finding(a: Segment, b: Segment) -> RetakeFinding | None:
    return inspect_pair(a, b)[0]


def find_retakes(segments: list[Segment]) -> list[RetakeFinding]:
    """Earlier segments that a later, better delivery supersedes."""
    spoken = [s for s in segments if s.text.strip()]
    findings: dict[str, RetakeFinding] = {}
    for i, a in enumerate(spoken):
        if a.id in findings:
            continue
        for b in spoken[i + 1: i + 1 + _WINDOW]:
            if b.id in findings:
                continue
            f = _pair_finding(a, b)
            if f is not None:
                findings[a.id] = f
                break
    return list(findings.values())


def _word_token(raw: str) -> str:
    return _normalize(raw)


def find_stutters(seg: Segment, *, max_gap_s: float = 0.30) -> list[StutterSpan]:
    """Repeated multi-word clauses inside one segment ("we offer we offer the
    best"): the first occurrence is a restart and is cut at a word boundary.
    Repeats separated by punctuation or a deliberate pause, or occurring three
    times (anaphora), are deliberate and left alone."""
    words = seg.words
    if len(words) < 4:
        return []
    toks = [_word_token(w.word) for w in words]
    spans: list[StutterSpan] = []
    i = 0
    skip_to = 0
    while i < len(words):
        if i < skip_to:
            i += 1
            continue
        cut = False
        for n in (4, 3, 2):
            if i + 2 * n > len(words):
                continue
            first, second = toks[i:i + n], toks[i + n:i + 2 * n]
            if "" in first or first != second:
                continue
            if i + 3 * n <= len(words) and toks[i + 2 * n:i + 3 * n] == first:
                skip_to = i + 3 * n  # triple repeat: rhetorical anaphora, leave the whole run
                break
            boundary = words[i + n - 1]
            if re.search(r"[.!؟?…,،:;]$", boundary.word.strip()):
                continue  # punctuated: deliberate
            if words[i + n].start - boundary.end > max_gap_s:
                continue  # paused between: deliberate beat
            spans.append(StutterSpan(
                segment_id=seg.id, start=words[i].start, end=words[i + n].start,
                text=" ".join(w.word for w in words[i:i + n]),
            ))
            i += 2 * n
            cut = True
            break
        if not cut:
            i += 1
    return spans
