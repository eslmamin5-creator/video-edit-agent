"""Take analysis: combine repetition groups + false-start signals into a
per-segment editorial verdict (spec section 11)."""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from video_edit_agent.core.schemas import Segment, Transcript
from video_edit_agent.editorial.false_starts import FalseStart, analyze_segment
from video_edit_agent.editorial.repetition import find_repetition_groups, pick_best_take
from video_edit_agent.editorial.retakes import (
    KIND_PARTIAL,
    _is_complete,
    _is_deliberate_repetition,
    _tokens,
    find_retakes,
    find_stutters,
)
from video_edit_agent.editorial.retakes import _pair_finding as _find_pair


@dataclass
class TakeVerdict:
    segment_id: str
    keep: bool
    reason: str
    false_starts: list[FalseStart] = field(default_factory=list)
    # Source-time spans to cut out of a KEPT segment (repeated-clause restarts).
    cut_spans: list[tuple[float, float]] = field(default_factory=list)
    signals: dict[str, float] = field(default_factory=dict)
    superseded_by: str | None = None  # the retained alternative, for a removed take
    kind: str | None = None


def _drop_is_supported(drop: Segment, keep: Segment) -> tuple[bool, str]:
    """Similar wording alone never removes speech. The dropped line must show abandonment, correction, hesitation
    or be clearly weaker than the line that is kept."""
    if drop.start < keep.start:
        f = _find_pair(drop, keep)
        return (True, f.kind) if f is not None else (False, "")
    # the earlier line is the keeper: the later one goes only when it is a fragment of it
    ta, tk = _tokens(drop), _tokens(keep)
    if not _is_complete(drop) or len(ta) < 0.75 * len(tk):
        return True, KIND_PARTIAL
    return False, ""


def analyze_takes(transcript: Transcript) -> list[TakeVerdict]:
    segments_by_id = {s.id: s for s in transcript.segments}
    verdicts: dict[str, TakeVerdict] = {
        s.id: TakeVerdict(segment_id=s.id, keep=True, reason="kept") for s in transcript.segments
    }

    for group in find_repetition_groups(transcript.segments):
        if _group_is_deliberate(group.segment_ids, segments_by_id):
            continue
        best_id = pick_best_take(group, segments_by_id)
        for sid in group.segment_ids:
            if sid == best_id:
                continue
            ok, kind = _drop_is_supported(segments_by_id[sid], segments_by_id[best_id])
            if ok:
                verdicts[sid] = TakeVerdict(
                    segment_id=sid, keep=False, reason=f"repetition: superseded by {best_id}",
                    superseded_by=best_id, kind=kind,
                )

    for f in find_retakes(transcript.segments):
        if verdicts[f.segment_id].keep and verdicts.get(f.superseded_by, verdicts[f.segment_id]).keep:
            verdicts[f.segment_id] = TakeVerdict(
                segment_id=f.segment_id, keep=False,
                reason=f"{f.kind}: superseded by {f.superseded_by}", signals={"score": f.score, **f.signals},
                superseded_by=f.superseded_by, kind=f.kind,
            )

    for seg in transcript.segments:
        if not verdicts[seg.id].keep:
            continue
        fs = analyze_segment(seg)
        verdicts[seg.id].false_starts = fs
        # A segment that is *almost entirely* fillers/self-correction with no
        # other content is a false start and should be dropped outright.
        if fs and len(" ".join(f.word for f in fs)) > 0.7 * len(seg.text):
            verdicts[seg.id] = TakeVerdict(segment_id=seg.id, keep=False, reason="false_start", false_starts=fs)
            continue
        spans = find_stutters(seg)
        if spans:
            verdicts[seg.id].cut_spans = [(sp.start, sp.end) for sp in spans]

    return list(verdicts.values())


def _group_is_deliberate(segment_ids: list[str], by_id: dict) -> bool:
    """A group of short, finished, clean, near-identical lines is a rhetorical
    repeat, not a retake: every consecutive pair must read as deliberate."""
    segs = [by_id[i] for i in segment_ids]
    for a, b in itertools.pairwise(segs):
        ta, tb = _tokens(a), _tokens(b)
        union = set(ta) | set(tb)
        sim = len(set(ta) & set(tb)) / len(union) if union else 0.0
        if not _is_deliberate_repetition(a, b, ta, tb, sim):
            return False
    return True
