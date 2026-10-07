"""Generic pause policy (U1) and multi-signal retake detection (U2).

All data is synthetic; nothing here depends on a particular recording."""
from __future__ import annotations

from video_edit_agent.core.schemas import Segment, Transcript, Word
from video_edit_agent.editorial.pauses import (
    PAUSE_DEAD_AIR,
    PAUSE_HESITATION,
    PAUSE_NATURAL,
    PAUSE_RHETORICAL,
    classify_pause,
)
from video_edit_agent.editorial.planner import build_edl
from video_edit_agent.editorial.retakes import find_retakes, find_stutters
from video_edit_agent.editorial.takes import analyze_takes


def _seg(sid: str, text: str, start: float, end: float, conf: float = 0.95) -> Segment:
    toks = text.split()
    step = (end - start) / len(toks)
    words = [Word(word=t, start=start + i * step, end=start + (i + 1) * step, confidence=conf)
             for i, t in enumerate(toks)]
    return Segment(id=sid, start=start, end=end, text=text, words=words)


def _tr(*segs: Segment) -> Transcript:
    return Transcript(provider="test", segments=list(segs))


# ----------------------------------------------------------------- U1 pauses

def test_intentional_pause_preserved_in_edl(sample_video):
    tr = _tr(
        _seg("s0", "Do you know what makes a great ad?", 0.0, 2.0),
        _seg("s1", "A clear promise delivered fast.", 3.0, 5.0),  # 1.0 s deliberate beat
    )
    edl, _ = build_edl(tr, sample_video)
    first = edl.clips[0]
    assert first.pause_kind == "rhetorical"
    assert 0.9 <= first.pause_after_s <= 1.0
    assert first.source_out >= 2.9  # the pause is real footage, not a gap
    assert abs((first.source_out - 2.0) - first.pause_after_s) < 0.02
    # persisted -> deterministic through the EDL JSON round trip
    again = type(edl).model_validate(edl.model_dump(mode="json"))
    assert again.clips[0].pause_after_s == first.pause_after_s


def test_accidental_dead_air_reduced(sample_video):
    tr = _tr(
        _seg("s0", "This is the opening line.", 0.0, 2.0),
        _seg("s1", "And this comes much later.", 8.0, 10.0),  # 6 s of nothing
    )
    edl, _ = build_edl(tr, sample_video)
    c = edl.clips[0]
    assert c.pause_kind == PAUSE_DEAD_AIR
    assert c.pause_after_s <= 0.5
    assert c.source_out < 3.0


def test_filler_gap_is_hesitation_and_short_gap_is_natural():
    a = _seg("a", "we start with the plan um", 0.0, 2.0)
    b = _seg("b", "then we ship", 3.2, 4.2)
    d = classify_pause(a, b)
    assert d.kind == PAUSE_HESITATION and d.keep_s <= 0.2
    c = _seg("c", "so we begin", 4.4, 5.4)
    assert classify_pause(b, c).kind == PAUSE_NATURAL


def test_question_beat_is_rhetorical():
    a = _seg("a", "Why does it matter?", 0.0, 1.5)
    b = _seg("b", "Because people decide quickly.", 2.7, 4.0)
    d = classify_pause(a, b)
    assert d.kind == PAUSE_RHETORICAL and 0.9 <= d.keep_s <= 1.0


# ----------------------------------------------------------------- U2 retakes

def test_partial_false_start_removed():
    tr = _tr(
        _seg("s0", "our new product gives you", 0.0, 1.6),
        _seg("s1", "our new product gives you the fastest results today.", 2.0, 5.0),
    )
    by_id = {v.segment_id: v for v in analyze_takes(tr)}
    assert by_id["s0"].keep is False
    assert by_id["s1"].keep is True
    assert by_id["s0"].reason.startswith(("partial_false_start", "restart", "repetition"))


def test_restarted_sentence_with_filler_removed():
    tr = _tr(
        _seg("s0", "we built this because um", 0.0, 1.8),
        _seg("s1", "we built this because customers kept asking for it.", 2.5, 5.5),
    )
    findings = find_retakes(tr.segments)
    assert [f.segment_id for f in findings] == ["s0"]


def test_deliberate_rhetorical_repetition_preserved():
    tr = _tr(
        _seg("s0", "Never give up.", 0.0, 1.2),
        _seg("s1", "Never give up.", 2.0, 3.2),
        _seg("s2", "That is the whole message.", 4.0, 6.0),
    )
    assert all(v.keep for v in analyze_takes(tr))
    assert find_retakes(tr.segments) == []


def test_anaphora_with_different_completions_preserved():
    tr = _tr(
        _seg("s0", "We design the product for people.", 0.0, 2.0),
        _seg("s1", "We design the product for trust.", 2.5, 4.5),
        _seg("s2", "We design the product for tomorrow.", 5.0, 7.0),
    )
    assert all(v.keep for v in analyze_takes(tr))


def test_distant_similar_lines_kept_when_uncertain():
    tr = _tr(
        _seg("s0", "our offer ends soon", 0.0, 1.5),
        _seg("s1", "something in between about delivery times and prices.", 2.0, 5.0),
        _seg("s2", "something else entirely different now.", 5.5, 8.0),
        _seg("s3", "more different words here.", 8.5, 10.0),
        _seg("s4", "our offer ends soon, act today.", 40.0, 43.0),
    )
    assert all(v.keep for v in analyze_takes(tr))


def test_repeated_clause_stutter_cut_inside_segment(sample_video):
    seg = _seg("s0", "we offer the we offer the best price in town", 0.0, 4.0)
    spans = find_stutters(seg)
    assert len(spans) == 1
    tr = _tr(seg)
    edl, verdicts = build_edl(tr, sample_video)
    assert verdicts[0].keep and verdicts[0].cut_spans
    # first occurrence removed -> clip starts after the stutter span
    assert edl.clips[0].source_in >= spans[0].end - 1e-6


def test_triple_repeat_and_paused_repeat_are_not_stutters():
    triple = _seg("s0", "go big go big go big and win", 0.0, 3.0)
    assert find_stutters(triple) == []
    words = [Word(word=w, start=s, end=s + 0.3) for w, s in
             [("so", 0.0), ("here", 0.3), ("we", 0.6), ("go", 0.9), ("here", 2.4), ("we", 2.7), ("go", 3.0)]]
    paused = Segment(id="p", start=0.0, end=4.0, text="so here we go here we go", words=words)
    assert find_stutters(paused) == []
