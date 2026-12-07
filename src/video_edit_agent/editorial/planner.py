"""Editorial strategy -> EDL (spec sections 11, 12).

Combines take verdicts (repetition/false-start cuts) with silence trimming to
build a re-renderable EDL. Word-boundary precision: cuts always land on a
word boundary from the transcript, never mid-word.
"""
from __future__ import annotations

from pathlib import Path

from video_edit_agent.core.schemas import (
    EDL,
    CutReason,
    EDLClip,
    Segment,
    Transcript,
    TransitionType,
)
from video_edit_agent.editorial.pauses import (
    DEFAULT_POLICY,
    PauseDecision,
    PausePolicy,
    classify_pause,
)
from video_edit_agent.editorial.silence import SilenceSpan, detect_silence
from video_edit_agent.editorial.takes import TakeVerdict, analyze_takes


def _trim_leading_trailing_silence(seg: Segment, silences: list[SilenceSpan], pad: float = 0.05) -> tuple[float, float]:
    start, end = seg.start, seg.end
    for s in silences:
        # trim a silence that overlaps the very start of the segment
        if s.start <= start <= s.end and s.end < end:
            start = max(start, s.end - pad)
        # trim a silence that overlaps the very end of the segment
        if s.start < end <= s.end and s.start > start:
            end = min(end, s.start + pad)
    return start, end


def build_edl(
    transcript: Transcript,
    source_file: Path,
    *,
    crossfade_ms: int = 30,
    width: int = 1080,
    height: int = 1920,
    fps: float = 30.0,
    audio_path: Path | None = None,
    pause_policy: PausePolicy = DEFAULT_POLICY,
    remove_retakes: bool = True,
) -> tuple[EDL, list[TakeVerdict]]:
    # `remove_retakes=False` is a pause-only edit: every phrase is kept and no repeated clause is cut out.
    verdicts = (
        analyze_takes(transcript)
        if remove_retakes
        else [TakeVerdict(segment_id=s.id, keep=True, reason="kept") for s in transcript.segments]
    )
    keep_ids = {v.segment_id for v in verdicts if v.keep}

    silences: list[SilenceSpan] = []
    if audio_path is not None and audio_path.exists():
        try:
            silences = detect_silence(audio_path)
        except Exception:  # noqa: BLE001 - silence detection is a nice-to-have, never fatal
            silences = []

    clips: list[EDLClip] = []
    timeline_cursor = 0.0
    verdict_by_id = {v.segment_id: v for v in verdicts}

    spoken = [s for s in transcript.segments if s.text.strip()]
    index_of = {s.id: i for i, s in enumerate(spoken)}
    kept_segments = [s for s in spoken if s.id in keep_ids]

    # Plan the pause after each kept phrase. Only phrases that were adjacent in
    # the transcript (nothing cut between them) get a policy decision; across a
    # cut the gap is gone by definition.
    pauses: dict[str, PauseDecision] = {}
    for i, seg in enumerate(kept_segments[:-1]):
        nxt = kept_segments[i + 1]
        if index_of[nxt.id] != index_of[seg.id] + 1:
            continue
        before = spoken[index_of[seg.id] - 1] if index_of[seg.id] > 0 else None
        pauses[seg.id] = classify_pause(seg, nxt, before_prev=before, silences=silences, policy=pause_policy)

    ranges: list[tuple[Segment, float, float, PauseDecision | None, list[tuple[float, float]]]] = []
    for seg in kept_segments:
        src_in, src_out = _trim_leading_trailing_silence(seg, silences)
        decision = pauses.get(seg.id)
        if decision is not None:
            src_out = seg.end + max(decision.keep_s, pause_policy.min_keep_s if decision.gap_s > 0 else 0.0)
            src_out = min(src_out, seg.end + decision.gap_s)
        if src_out <= src_in:
            continue
        ranges.append((seg, src_in, src_out, decision, verdict_by_id[seg.id].cut_spans if seg.id in verdict_by_id else []))

    # Flatten (clip pieces after removing repeated-clause spans).
    pieces: list[tuple[Segment, float, float, PauseDecision | None, bool, bool]] = []
    for seg, a, b, decision, cuts in ranges:
        spans = sorted((max(a, c0), min(b, c1)) for c0, c1 in cuts if c1 > a and c0 < b)
        cursor = a
        sub: list[tuple[float, float]] = []
        for c0, c1 in spans:
            if c0 - cursor > 0.02:
                sub.append((cursor, c0))
            cursor = max(cursor, c1)
        if b - cursor > 0.02:
            sub.append((cursor, b))
        if not sub:
            continue
        for j, (x, y) in enumerate(sub):
            pieces.append((seg, x, y, decision if j == len(sub) - 1 else None, j > 0, (x, y) != (seg.start, seg.end)))

    for i, (seg, src_in, src_out, decision, is_restart_join, trimmed) in enumerate(pieces):
        duration = src_out - src_in
        if decision is not None:
            reason = CutReason.PACING if decision.keep_s < decision.gap_s - 0.01 else CutReason.MANUAL
        elif is_restart_join or trimmed and (src_in, src_out) != (seg.start, seg.end):
            reason = CutReason.SILENCE if not is_restart_join else CutReason.FALSE_START
        else:
            reason = CutReason.MANUAL
        clip = EDLClip(
            source_file=str(source_file),
            source_in=src_in,
            source_out=src_out,
            timeline_in=timeline_cursor,
            timeline_out=timeline_cursor + duration,
            speaker=seg.speaker,
            reason=reason,
            pause_after_s=round(decision.keep_s, 3) if decision is not None else 0.0,
            pause_kind=decision.kind if decision is not None else None,
            pause_source_gap_s=round(decision.gap_s, 3) if decision is not None else None,
            transition_in=TransitionType.CROSSFADE if i > 0 else TransitionType.HARD_CUT,
            transition_out=TransitionType.HARD_CUT,
            audio_fade_in_ms=crossfade_ms if i > 0 else 0,
            audio_fade_out_ms=crossfade_ms if i < len(pieces) - 1 else 0,
            caption_refs=[seg.id],
        )
        clips.append(clip)
        timeline_cursor = clip.timeline_out

    return EDL(clips=clips, width=width, height=height, fps=fps), verdicts
