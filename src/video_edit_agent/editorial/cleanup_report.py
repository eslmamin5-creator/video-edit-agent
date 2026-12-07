"""Audit trail of a semantic raw-footage cleanup: what was removed as a retake (with the retained alternative and
why) and which repetitions were deliberately PRESERVED. Reporting only; it never changes a decision."""
from __future__ import annotations

from video_edit_agent.core.schemas import Segment, Transcript
from video_edit_agent.editorial.retakes import inspect_pair
from video_edit_agent.editorial.takes import TakeVerdict

_KIND_REASON = {
    "retake": "the same line was re-delivered and the later take is the stronger one",
    "partial_false_start": "the line was abandoned part-way and restarted",
    "restart": "the sentence was started, dropped and restarted more completely",
    "corrected_wording": "the speaker corrected the wording on the next try",
    "repeated_clause": "a clause was repeated straight after itself (a restart inside one line)",
    "false_start": "almost entirely filler / self-correction with no content",
}
_WINDOW = 4


def _ref(seg: Segment) -> dict:
    return {
        "segment_id": seg.id, "source_start": round(seg.start, 3), "source_end": round(seg.end, 3),
        "text": seg.text.strip(),
    }


def build_report(transcript: Transcript, verdicts: list[TakeVerdict]) -> dict:
    by_id = {s.id: s for s in transcript.segments}
    vmap = {v.segment_id: v for v in verdicts}
    removed: list[dict] = []
    for v in verdicts:
        seg = by_id.get(v.segment_id)
        if seg is None:
            continue
        if not v.keep:
            kind = v.kind or ("false_start" if v.reason == "false_start" else "retake")
            alt = by_id.get(v.superseded_by) if v.superseded_by else None
            removed.append({
                **_ref(seg), "removed_text": seg.text.strip(), "kind": kind,
                "retained_alternative": _ref(alt) if alt else None,
                "reason": _KIND_REASON.get(kind, v.reason),
            })
        for c0, c1 in v.cut_spans:
            text = " ".join(w.word for w in seg.words if w.start >= c0 - 1e-6 and w.end <= c1 + 1e-6)
            removed.append({
                "segment_id": seg.id, "source_start": round(c0, 3), "source_end": round(c1, 3),
                "removed_text": text, "kind": "repeated_clause", "retained_alternative": _ref(seg),
                "reason": _KIND_REASON["repeated_clause"],
            })

    preserved: list[dict] = []
    spoken = [s for s in transcript.segments if s.text.strip()]
    seen: set[tuple[str, str]] = set()
    for i, a in enumerate(spoken):
        for b in spoken[i + 1: i + 1 + _WINDOW]:
            if not (vmap.get(a.id, TakeVerdict(a.id, True, "")).keep and vmap.get(b.id, TakeVerdict(b.id, True, "")).keep):
                continue
            _finding, why = inspect_pair(a, b)
            if why and (a.id, b.id) not in seen:
                seen.add((a.id, b.id))
                preserved.append({
                    "segments": [_ref(a), _ref(b)],
                    "source_start": round(a.start, 3), "source_end": round(b.end, 3), "reason": why,
                })
    return {
        "performed": True, "removed_retakes": removed, "preserved_repetitions": preserved,
        "policy": "similarity alone never removes speech; uncertain repetitions are kept",
    }
