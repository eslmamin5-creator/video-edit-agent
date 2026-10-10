"""Silence removal vs semantic retake removal, and the audit trail of what was cut / deliberately kept."""
from __future__ import annotations

from tests.conftest import make_transcript
from video_edit_agent.core.schemas import Word
from video_edit_agent.core.scope import EditScope
from video_edit_agent.editorial.cleanup_report import build_report
from video_edit_agent.editorial.takes import analyze_takes


def _set_conf(transcript, seg_index: int, conf: float):
    seg = transcript.segments[seg_index]
    seg.words = [Word(word=w.word, start=w.start, end=w.end, confidence=conf) for w in seg.words]
    return transcript


def test_only_silences_request_removes_no_phrases():
    s = EditScope.from_request("surgical", ["cut-pauses"])
    assert s.cut_pauses and not s.remove_retakes


def test_full_cleanup_request_enables_retake_removal():
    s = EditScope.from_request("surgical", ["cut-pauses", "retakes"])
    assert s.cut_pauses and s.remove_retakes


def test_abandoned_attempt_is_removed_and_reported_with_the_retained_alternative():
    t = make_transcript([
        ("the best way to start is um", 0.0, 2.0),
        ("the best way to start is with a clear goal.", 2.4, 5.0),
    ])
    verdicts = analyze_takes(t)
    assert [v.keep for v in verdicts] == [False, True]
    rep = build_report(t, verdicts)
    r = rep["removed_retakes"][0]
    assert r["removed_text"].startswith("the best way") and r["retained_alternative"]["segment_id"] == "s1"
    assert r["source_start"] == 0.0 and r["reason"]


def test_deliberate_rhetorical_repetition_is_preserved_and_reported():
    t = make_transcript([("we never give up.", 0.0, 1.5), ("we never give in.", 1.9, 3.4)])
    verdicts = analyze_takes(t)
    assert all(v.keep for v in verdicts)
    rep = build_report(t, verdicts)
    assert rep["removed_retakes"] == []
    assert rep["preserved_repetitions"] and rep["preserved_repetitions"][0]["reason"]


def test_identical_finished_lines_of_equal_strength_are_kept_when_uncertain():
    t = make_transcript([("this changes everything for us today.", 0.0, 2.5), ("this changes everything for us today.", 3.0, 5.5)])
    # low-ish ASR confidence on both: not clean enough to call it a rhetorical repeat, but equally strong
    _set_conf(t, 0, 0.7)
    _set_conf(t, 1, 0.7)
    verdicts = analyze_takes(t)
    assert all(v.keep for v in verdicts)
    assert build_report(t, verdicts)["preserved_repetitions"]


def test_similarity_alone_does_not_remove_a_later_distinct_line():
    t = make_transcript([
        ("we launched the product in march and it grew fast.", 0.0, 3.5),
        ("we launched the product in march and then everything slowed down.", 9.0, 13.0),
    ])
    assert all(v.keep for v in analyze_takes(t))
