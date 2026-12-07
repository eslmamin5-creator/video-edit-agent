"""Semantic eligibility of an advanced explainer shot.

A shot is proposed only when the SPOKEN content carries 2-4 distinct points: an enumeration ("first ... second"),
a process ("first ... then ... finally"), parallel options ("if you want X do A; if you want Y do B"), a cause/effect
pair or a definition. Everything on screen is a verbatim span of the transcript and every beat is anchored to the
word timing of that span. Weak, ambiguous or noisy speech FAILS CLOSED (a `Rejection` with a reason code) -- the
detector never invents points, rewrites wording, or proposes a shot just to make the video busier.

Matching is dialect-tolerant (Egyptian / Gulf / MSA markers) and works on a normalised copy of each word; the
transcript text itself is never altered.
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

from video_edit_agent.advanced.spec import Beat
from video_edit_agent.core.schemas import Transcript, Word

KIND_ENUMERATION = "enumeration"
KIND_PROCESS = "process"
KIND_OPTIONS = "parallel_options"
KIND_CAUSE_EFFECT = "cause_effect"
KIND_DEFINITION = "definition"
KIND_CONTRAST = "contrast_comparison"
KIND_MULTI_STATE = "multi_state_sequence"

MIN_POINTS, MAX_POINTS = 2, 4
MAX_WINDOW_S = 30.0
MIN_POINT_GAP_S = 1.2
MAX_LABEL_WORDS = 6
MIN_LABEL_WORDS = 2
MIN_SCORE = 0.62
MIN_WORD_CONFIDENCE = 0.45
MIN_WORDS_PER_SECOND = 0.9
MATERIAL_LOW_CONFIDENCE = 0.5  # a word below this must be verified before it is shown on screen
MIN_CONTRAST_SPAN_S, MAX_CONTRAST_SPAN_S = 2.5, 9.0
MAX_SIDE_WORDS = 7
MAX_CLAUSE_GAP_S = 1.2
# multi_state_sequence: three consecutive beats of one spoken sequence, each becoming one visual state
MS_BEATS = 3
MS_MIN_BEAT_S, MS_MAX_BEAT_S = 1.5, 6.0
MS_MIN_TOTAL_S, MS_MAX_TOTAL_S, MS_TARGET_TOTAL_S = 4.5, 20.0, 12.0
MS_MIN_CONTENT_WORDS = 3
MS_MIN_MARKER_GAP_S = 1.5
MS_MAX_BEAT_GAP_S = 2.0  # silence allowed between the end of one beat and the next marker
MS_TAIL_MIN_CONTENT = 4  # a resolve connective only ends the last beat after this many content words
LABEL_VERIFY_BELOW = 0.8  # a derived label built from a word below this is flagged for verification

_TASHKEEL = re.compile(r"[ً-ْٰـ]")
_PUNCT = re.compile(r"[^\w]+", re.UNICODE)


def normalize(word: str) -> str:
    w = _TASHKEEL.sub("", word.strip().lower())
    w = w.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"}))
    return _PUNCT.sub("", w)


_ORDINALS: dict[str, int] = {
    "اولا": 1, "ثانيا": 2, "ثالثا": 3, "رابعا": 4, "الاول": 1, "الاولي": 1, "التاني": 2, "الثاني": 2, "التانيه": 2,
    "الثانيه": 2, "التالت": 3, "الثالث": 3, "التالته": 3, "الثالثه": 3, "الرابع": 4, "الرابعه": 4,
    "first": 1, "firstly": 1, "second": 2, "secondly": 2, "third": 3, "thirdly": 3, "fourth": 4, "fourthly": 4,
}
_ORDINAL_PAIRS: dict[tuple[str, str], int] = {
    (a, b): n
    for (a, n) in (("اول", 1), ("تاني", 2), ("ثاني", 2), ("تالت", 3), ("ثالث", 3), ("رابع", 4))
    for b in ("حاجه", "نقطه", "خطوه", "شي", "شيء", "عنصر", "سبب", "مرحله", "point", "step", "thing")
}
_NUMBER_WORDS = {"واحد": 1, "اتنين": 2, "اثنين": 2, "تلاته": 3, "ثلاثه": 3, "اربعه": 4, "one": 1, "two": 2, "three": 3, "four": 4,
                 "1": 1, "2": 2, "3": 3, "4": 4}
_LABEL_NOUNS = {"نقطه", "خطوه", "سبب", "مرحله", "point", "step", "reason", "tip", "number"}
_PROCESS_START = {"الاول", "اولا", "first", "firstly", "البدايه"}
_PROCESS_NEXT = {"بعدين", "بعدها", "ثم", "وبعدها", "وبعدين", "then", "next", "after"}
_PROCESS_LAST = {"واخيرا", "اخيرا", "finally", "lastly"}
# continuation connectives that open the next beat of a spoken sequence ("ويبقى ...", "وبعدين ...", "then ...")
_SEQ_CONNECT = {"ويبقي", "وبعدين", "بعدين", "وبعدها", "بعدها", "ثم", "وثم", "وكمان", "كمان", "وكذلك", "also", "then", "next",
                "additionally", "afterwards"} | _PROCESS_LAST
_CONDITIONALS = {"لو", "اذا", "ولو", "واذا", "if", "when", "كان"}
_CAUSE = {"عشان", "علشان", "لان", "بسبب", "because", "since"}
_DEFINE_PAIRS = {("عباره", "عن"), ("معناه", ""), ("means", "that"), ("stands", "for")}
# contrast / comparison connectives. STRONG pivots are unambiguous; WEAK ones (ambiguous between "but" and "only")
# count only when the two sides are parallel or exactly one side is negated.
_PIVOT_SYMBOLIC = {"vs", "versus", "مقابل"}
_PIVOT_STRONG = {"but", "however", "whereas", "while", "instead", "though", "لكن", "لاكن", "بينما", "بدل", "بدلا", "عكس",
                 "بالعكس", "بل"} | _PIVOT_SYMBOLIC
_PIVOT_WEAK = {"بس"}
_BEFORE_AFTER = {"before": "after", "قبل": "بعد"}
_NEGATIONS = {"مش", "مو", "ما", "لا", "not", "no", "never", "dont", "cant", "without", "بدون"}
_INTERJ = {"اه", "اوه", "ايوه", "يعني", "يا", "جماعه", "يلا", "ok", "okay", "so", "well", "um", "uh", "like", "اي"}
_LEAD_PREP = {"في", "من", "على", "الي", "عن", "in", "on", "at", "for", "about", "to"}
_RIGHT_LEAD = {"من", "than", "of", "ما"}
_TERMINAL = (".", "?", "!", "؟", "…")
_FILLERS = {"انت", "انتي", "انتو", "أنت", "you", "ان", "انه"}
_STOP_EDGE = {"و", "ف", "ب", "ل", "ثم", "and", "the", "a", "of", "to", "that"}


@dataclass
class Point:
    label: str
    words: list[Word]
    first: int  # index into the transcript word list
    last: int

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return self.words[-1].end


@dataclass
class Candidate:
    kind: str
    start: float  # first spoken word of the headline/lead (timeline-of-source seconds)
    end: float  # end of the last point
    headline: str
    headline_words: list[Word]
    points: list[Point]
    score: float
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    uncertain: list[dict] = field(default_factory=list)  # materially low-confidence words inside the span
    extra: dict = field(default_factory=dict)  # kind-specific provenance (multi_state_sequence: per-state label records)

    @property
    def needs_verification(self) -> bool:
        return bool(self.uncertain)

    def beats(self) -> list[Beat]:
        return [
            Beat(index=i, text=p.label, anchor_start=round(p.start, 3), anchor_end=round(p.end, 3), word_span=(p.first, p.last))
            for i, p in enumerate(self.points)
        ]


@dataclass
class Rejection:
    code: str
    detail: str = ""
    start: float | None = None
    end: float | None = None


@dataclass
class EligibilityResult:
    candidates: list[Candidate] = field(default_factory=list)
    rejections: list[Rejection] = field(default_factory=list)

    @property
    def best(self) -> Candidate | None:
        return self.candidates[0] if self.candidates else None


@dataclass
class _Tok:
    i: int
    norm: str
    word: Word
    seg: int


def _tokens(transcript: Transcript) -> list[_Tok]:
    toks: list[_Tok] = []
    for si, seg in enumerate(transcript.segments):
        for w in seg.words:
            n = normalize(w.word)
            if n:
                toks.append(_Tok(len(toks), n, w, si))
    return toks


def _label_from(toks: list[_Tok], begin: int, stop: int) -> Point | None:
    """A verbatim span starting at `begin` (skipping edge fillers), ending at the segment end / `stop` / the word cap."""
    seg = toks[begin].seg
    j = begin
    while j < stop and toks[j].seg == seg and toks[j].norm in _FILLERS | _STOP_EDGE:
        j += 1
    span: list[_Tok] = []
    while j < stop and toks[j].seg == seg and len(span) < MAX_LABEL_WORDS:
        span.append(toks[j])
        j += 1
    while span and span[-1].norm in _STOP_EDGE:
        span.pop()
    if len(span) < MIN_LABEL_WORDS:
        return None
    return Point(label=" ".join(t.word.word.strip() for t in span), words=[t.word for t in span], first=span[0].i, last=span[-1].i)


def _headline_before(toks: list[_Tok], first_marker: int, floor_t: float) -> tuple[str, list[Word]] | None:
    """The spoken lead-in just before the first marker: the last (<=5) words of the preceding clause, <= 6 s earlier."""
    if first_marker <= 0:
        return None
    anchor_t = toks[first_marker].word.start
    seg = toks[first_marker - 1].seg
    span: list[_Tok] = []
    k = first_marker - 1
    while k >= 0 and toks[k].seg == seg and anchor_t - toks[k].word.start <= 6.0 and toks[k].word.start >= floor_t and len(span) < 5:
        span.insert(0, toks[k])
        k -= 1
    while span and span[0].norm in _STOP_EDGE | _FILLERS:
        span.pop(0)
    while span and span[-1].norm in _STOP_EDGE | _CONDITIONALS | _CAUSE:
        span.pop()
    if len(span) < 2:
        return None
    return " ".join(t.word.word.strip() for t in span), [t.word for t in span]


def _find_markers(toks: list[_Tok]) -> dict[str, list[int]]:
    """Token indexes of each marker family."""
    out: dict[str, list[int]] = {"ord": [], "num": [], "process": [], "cond": [], "cause": [], "define": []}
    for k, t in enumerate(toks):
        nxt = toks[k + 1].norm if k + 1 < len(toks) else ""
        if t.norm in _ORDINALS or (t.norm, nxt) in _ORDINAL_PAIRS:
            out["ord"].append(k)
        elif t.norm in _NUMBER_WORDS and (nxt in _LABEL_NOUNS or (k > 0 and toks[k - 1].norm in _LABEL_NOUNS)):
            out["num"].append(k)
        if t.norm in _PROCESS_START | _PROCESS_NEXT | _PROCESS_LAST:
            out["process"].append(k)
        if t.norm in _CONDITIONALS:
            out["cond"].append(k)
        if t.norm in _CAUSE:
            out["cause"].append(k)
        if (t.norm, nxt) in _DEFINE_PAIRS or (t.norm, "") in _DEFINE_PAIRS:
            out["define"].append(k)
    return out


def _build_points(toks: list[_Tok], starts: list[int], skip: int = 1) -> list[Point]:
    pts: list[Point] = []
    for n, k in enumerate(starts):
        stop = starts[n + 1] if n + 1 < len(starts) else len(toks)
        p = _label_from(toks, min(k + skip, len(toks) - 1), stop)
        if p is not None:
            pts.append(p)
    return pts


def _spaced(points: list[Point]) -> list[Point]:
    out: list[Point] = []
    for p in points:
        if out and p.start - out[-1].start < MIN_POINT_GAP_S:
            continue
        if any(p.label == q.label for q in out):
            continue
        out.append(p)
    return out


def _confidence(toks: list[_Tok], a: int, b: int) -> float:
    ws = [toks[k].word.confidence for k in range(a, b + 1)]
    return sum(ws) / len(ws) if ws else 0.0


def _density(toks: list[_Tok], a: int, b: int) -> float:
    span = max(toks[b].word.end - toks[a].word.start, 1e-6)
    return (b - a + 1) / span


def _group(kind: str, toks: list[_Tok], starts: list[int], skip: int, reasons_key: str, base: float) -> list[Candidate | Rejection]:
    """Windows of up to MAX_POINTS consecutive marker starts within MAX_WINDOW_S."""
    results: list[Candidate | Rejection] = []
    i = 0
    while i < len(starts):
        j = i
        while j + 1 < len(starts) and j + 1 - i < MAX_POINTS and toks[starts[j + 1]].word.start - toks[starts[i]].word.start <= MAX_WINDOW_S:
            j += 1
        chunk = starts[i:j + 1]
        pts = _spaced(_build_points(toks, chunk, skip))
        if len(pts) < MIN_POINTS:
            results.append(Rejection("too_few_points", f"{kind}: {len(pts)} usable point(s)", toks[chunk[0]].word.start, toks[chunk[-1]].word.end))
            i = j + 1
            continue
        a, b = pts[0].first, pts[-1].last
        conf, dens = _confidence(toks, a, b), _density(toks, a, b)
        if conf < MIN_WORD_CONFIDENCE:
            results.append(Rejection("low_asr_confidence", f"{conf:.2f}", pts[0].start, pts[-1].end))
            i = j + 1
            continue
        if dens < MIN_WORDS_PER_SECOND:
            results.append(Rejection("sparse_speech", f"{dens:.2f} words/s", pts[0].start, pts[-1].end))
            i = j + 1
            continue
        head = _headline_before(toks, chunk[0], toks[chunk[0]].word.start - 6.0)
        if head is None:
            results.append(Rejection("no_verbatim_headline", kind, pts[0].start, pts[-1].end))
            i = j + 1
            continue
        score = min(1.0, base + 0.06 * (len(pts) - MIN_POINTS) + 0.1 * conf - 0.1 * (1 - min(dens / 2.5, 1.0)))
        if score < MIN_SCORE:
            results.append(Rejection("weak_structure", f"{kind} score {score:.2f}", pts[0].start, pts[-1].end))
            i = j + 1
            continue
        results.append(Candidate(
            kind=kind, start=head[1][0].start, end=pts[-1].end, headline=head[0], headline_words=head[1], points=pts,
            score=round(score, 3), reasons=[reasons_key, f"points={len(pts)}"],
        ))
        i = j + 1
    return results


def _pair_candidates(kind: str, toks: list[_Tok], idxs: list[int], base: float, skip_after: int) -> list[Candidate | Rejection]:
    """cause/effect and definition: a two-sided statement split at the connective (cause|effect, term|meaning)."""
    results: list[Candidate | Rejection] = []
    for k in idxs:
        seg = toks[k].seg
        left = [t for t in toks[: k] if t.seg == seg][-MAX_LABEL_WORDS:]
        right_start = k + skip_after
        right = [t for t in toks[right_start:] if t.seg == seg][:MAX_LABEL_WORDS] if right_start < len(toks) else []
        while left and left[0].norm in _STOP_EDGE | _FILLERS:
            left.pop(0)
        while right and right[-1].norm in _STOP_EDGE:
            right.pop()
        if len(left) < 3 or len(right) < 3:
            results.append(Rejection("too_few_points", f"{kind}: one side too short", toks[k].word.start, toks[k].word.end))
            continue
        pts = [
            Point(" ".join(t.word.word.strip() for t in side), [t.word for t in side], side[0].i, side[-1].i) for side in (left, right)
        ]
        a, b = pts[0].first, pts[1].last
        if _confidence(toks, a, b) < MIN_WORD_CONFIDENCE or _density(toks, a, b) < MIN_WORDS_PER_SECOND:
            results.append(Rejection("low_asr_confidence", kind, pts[0].start, pts[1].end))
            continue
        head = _headline_before(toks, a, toks[a].word.start - 6.0)
        if head is None:
            results.append(Rejection("no_verbatim_headline", kind, pts[0].start, pts[1].end))
            continue
        score = base + 0.1 * _confidence(toks, a, b)
        if score < MIN_SCORE:
            results.append(Rejection("weak_structure", f"{kind} score {score:.2f}", pts[0].start, pts[1].end))
            continue
        results.append(Candidate(kind=kind, start=head[1][0].start, end=pts[1].end, headline=head[0], headline_words=head[1], points=pts,
                                 score=round(score, 3), reasons=[kind, "points=2"]))
    return results


def _is_pause(toks: list[_Tok], a: int, b: int) -> bool:
    return toks[b].word.start - toks[a].word.end > MAX_CLAUSE_GAP_S


def _trim_edges(side: list[_Tok], lead: frozenset[str] | set[str] = frozenset()) -> list[_Tok]:
    junk = _STOP_EDGE | _FILLERS | _INTERJ
    while side and (side[0].norm in junk or side[0].norm in lead):
        side.pop(0)
    while side and side[-1].norm in junk:
        side.pop()
    return side


def _content(side: list[_Tok]) -> set[str]:
    return {t.norm for t in side if t.norm not in _STOP_EDGE | _FILLERS | _INTERJ and len(t.norm) > 1}


def _contrast_sides(toks: list[_Tok], k: int, left_from: int | None = None) -> tuple[list[_Tok], list[_Tok]]:
    """The clause before and after pivot `k`, bounded by sentence ends, pauses, other connectives and a word cap."""
    left: list[_Tok] = []
    j = k - 1
    floor = left_from if left_from is not None else 0
    while j >= floor and len(left) < MAX_SIDE_WORDS:
        if left and (toks[j].word.word.rstrip().endswith(_TERMINAL) or _is_pause(toks, j, j + 1)):
            break
        if not left and toks[j].word.word.rstrip().endswith(_TERMINAL):
            break
        left.insert(0, toks[j])
        j -= 1
    right: list[_Tok] = []
    j = k + 1
    while j < len(toks) and len(right) < MAX_SIDE_WORDS:
        if right and (toks[j].norm in _CAUSE | _PIVOT_STRONG | _PIVOT_WEAK or _is_pause(toks, j - 1, j)):
            break
        right.append(toks[j])
        j += 1
        if right[-1].word.word.rstrip().endswith(_TERMINAL):
            break
    return _trim_edges(left), _trim_edges(right, _RIGHT_LEAD)


def _pivots(toks: list[_Tok]) -> list[tuple[int, str, int | None]]:
    """(token index, strength, start of the left side) for every contrast connective."""
    out: list[tuple[int, str, int | None]] = []
    for k, t in enumerate(toks):
        if t.norm in _PIVOT_STRONG:
            out.append((k, "strong", None))
        elif t.norm in _PIVOT_WEAK:
            out.append((k, "weak", None))
        elif t.norm in _BEFORE_AFTER.values():
            for m in range(k - 1, max(k - 12, -1), -1):
                if _BEFORE_AFTER.get(toks[m].norm) == t.norm and t.word.start - toks[m].word.start <= 8.0:
                    out.append((k, "strong", m + 1))
                    break
        elif t.norm == "rather" and k + 1 < len(toks) and toks[k + 1].norm == "than":
            out.append((k + 1, "strong", None))
    return out


def _shared_lead(left: list[_Tok], right: list[_Tok]) -> int:
    """How many leading tokens (the repeated verb and its preposition) both parallel sides share. They are dropped from
    the on-screen LABEL only -- the point keeps every spoken word for timing and confidence checks."""
    n = 0
    while n < min(len(left), len(right)) - 1 and left[n].norm == right[n].norm and len(left[n].norm) > 2:
        n += 1
    while n < min(len(left), len(right)) - 1 and left[n].norm in _LEAD_PREP and right[n].norm in _LEAD_PREP:
        n += 1
    return n


def _contrast_candidates(toks: list[_Tok]) -> list[Candidate | Rejection]:
    """contrast_comparison: two meaningful, distinct sides joined by a contrast connective. A connective with one
    usable side, an ambiguous "but/only", or a span too short or too long fails closed."""
    results: list[Candidate | Rejection] = []
    for k, strength, left_from in _pivots(toks):
        left, right = _contrast_sides(toks, k, left_from)
        at, end = toks[k].word.start, toks[k].word.end
        need = 1 if toks[k].norm in _PIVOT_SYMBOLIC else 2
        if len(left) < need or len(right) < need:
            results.append(Rejection("too_few_points", "contrast_comparison: one side missing or too short", at, end))
            continue
        ls, rs = _content(left), _content(right)
        if not ls or not rs or len(ls & rs) / max(len(ls | rs), 1) >= 0.8:
            results.append(Rejection("weak_structure", "contrast_comparison: sides are not distinct", at, end))
            continue
        neg_l = any(t.norm in _NEGATIONS for t in left)
        neg_r = any(t.norm in _NEGATIONS for t in right)
        parallel = left[0].norm == right[0].norm and len(left[0].norm) > 2
        if strength == "weak" and not (parallel or neg_l != neg_r):
            results.append(Rejection("weak_structure", "contrast_comparison: ambiguous connective, sides not parallel", at, end))
            continue
        a, b = left[0].i, right[-1].i
        span = toks[b].word.end - toks[a].word.start
        if span < MIN_CONTRAST_SPAN_S:
            results.append(Rejection("too_short", f"contrast_comparison: {span:.1f}s", toks[a].word.start, toks[b].word.end))
            continue
        if span > MAX_CONTRAST_SPAN_S:
            results.append(Rejection("too_long", f"contrast_comparison: {span:.1f}s", toks[a].word.start, toks[b].word.end))
            continue
        conf, dens = _confidence(toks, a, b), _density(toks, a, b)
        if conf < MIN_WORD_CONFIDENCE or dens < MIN_WORDS_PER_SECOND:
            results.append(Rejection("low_asr_confidence", f"contrast_comparison: conf {conf:.2f}", toks[a].word.start, toks[b].word.end))
            continue
        base = 0.68 if strength == "strong" else 0.64
        score = base + 0.1 * conf + (0.04 if parallel else 0.0) + (0.03 if neg_l != neg_r else 0.0)
        lead = _shared_lead(left, right) if parallel else 0
        pts = [
            Point(" ".join(t.word.word.strip() for t in side[lead:]), [t.word for t in side], side[0].i, side[-1].i)
            for side in (left, right)
        ]
        reasons = ["contrast_sides", "points=2"] + (["parallel_structure"] if parallel else []) + (
            ["negated_side"] if neg_l != neg_r else [])
        results.append(Candidate(
            kind=KIND_CONTRAST, start=pts[0].start, end=pts[1].end, headline="", headline_words=[], points=pts,
            score=round(min(score, 0.95), 3), reasons=reasons,
        ))
    return results


# ---- multi_state_sequence -----------------------------------------------------------------------------------------
# Three consecutive beats of ONE spoken sequence ("first X ... and then Y ... and then Z"). Generic: nothing here knows
# a topic, a phrase or a clip. A beat starts at an ordinal / sequence connective, ends where the next beat starts (the
# last beat also ends before a trailing "because ..." resolve), and must carry enough spoken content and time to be a
# visual state of its own. Anything weaker fails closed with a reason code.

_LABEL_PREP = re.compile(r"^[وف]?(?:[بك]ال|لل)(?P<rest>\S{2,})$")
_LABEL_DEF = re.compile(r"^[وف]?ال(?P<rest>\S{2,})$")
_LABEL_PREFIX = re.compile(r"^[وف]?(?:[بك]ال|لل|ال)")


@dataclass
class _Marker:
    k: int  # token index
    kind: str  # ordinal | sequence


def _clean(word: str) -> str:
    return _PUNCT.sub("", word.strip())


def _ms_markers(toks: list[_Tok]) -> list[_Marker]:
    out: list[_Marker] = []
    for k, t in enumerate(toks):
        nxt = toks[k + 1].norm if k + 1 < len(toks) else ""
        kind = None
        if t.norm in _ORDINALS or (t.norm, nxt) in _ORDINAL_PAIRS or t.norm in _PROCESS_START or t.norm in _NUMBER_WORDS and (nxt in _LABEL_NOUNS or (k > 0 and toks[k - 1].norm in _LABEL_NOUNS)):
            kind = "ordinal"
        elif t.norm in _SEQ_CONNECT or t.norm in _PROCESS_NEXT:
            kind = "sequence"
        if kind is None:
            continue
        if out and t.word.start - toks[out[-1].k].word.start < MS_MIN_MARKER_GAP_S:
            continue  # "وبعدين بعدين": one marker, not two beats
        out.append(_Marker(k, kind))
    return out


def _content_norms(span: list[_Tok]) -> list[str]:
    return [t.norm for t in span if t.norm not in _STOP_EDGE | _FILLERS | _INTERJ and len(t.norm) > 1]


def _bare_noun(nx: _Tok, head: _Tok) -> bool:
    """A following word that can continue a noun phrase: adjacent, no conjunction/possessive-style clitic, not a stop
    or connective, and not materially uncertain."""
    nraw = _clean(nx.word.word)
    return (
        nx.seg == head.seg and nx.word.start - head.word.end < 0.3 and len(nx.norm) > 2
        and nx.norm not in _STOP_EDGE | _FILLERS | _INTERJ | _CAUSE | _PIVOT_STRONG | _PIVOT_WEAK
        and not nraw.startswith(("و", "ف")) and _LABEL_PREFIX.match(nraw) is None
        and nx.word.confidence >= MATERIAL_LOW_CONFIDENCE
    )


def _ms_derive_label(beat: list[_Tok], skip: set[str]) -> dict:
    """The on-screen label of a beat, derived WITHOUT altering the speech: the first clitic-prefixed noun
    ("بالريسيرش", "للسوق") loses its preposition clitic and keeps its article; a bare following noun may continue the
    phrase (max 2 words). The source word and the transform are recorded; with no such noun the label is the verbatim
    words and is flagged for verification."""
    for pattern in (_LABEL_PREP, _LABEL_DEF):
        for n, t in enumerate(beat):
            raw = _clean(t.word.word)
            m = pattern.match(raw)
            if m is None or t.norm in skip:
                continue
            label = "ال" + m.group("rest")
            transform = "strip_preposition_clitic" if pattern is _LABEL_PREP else "strip_conjunction"
            if raw == label:
                transform = "verbatim"
            words = [t]
            if n + 1 < len(beat) and _bare_noun(beat[n + 1], t):
                label += " " + _clean(beat[n + 1].word.word)
                words.append(beat[n + 1])
            return {"label": label, "label_source": "derived", "source_words": [_clean(w.word.word) for w in words],
                    "transform": transform, "confidence": round(min(w.word.confidence for w in words), 3)}
    content = [t for t in beat if t.norm not in skip | _STOP_EDGE | _FILLERS | _INTERJ and len(t.norm) > 1][:2]
    words = content or beat[:2]
    return {"label": " ".join(_clean(w.word.word) for w in words), "label_source": "verbatim",
            "source_words": [_clean(w.word.word) for w in words], "transform": "none",
            "confidence": round(min(w.word.confidence for w in words), 3)}


def _ms_beat_end(toks: list[_Tok], first: int, limit: int, last_beat: bool) -> tuple[int, int | None]:
    """(index of the beat's last token, index where a trimmed resolve begins or None)."""
    stop = limit
    tail: int | None = None
    if last_beat:
        seg = toks[first].seg
        content = 0
        j = first + 1
        while j < limit:
            t = toks[j]
            if t.seg != seg and t.word.start - toks[j - 1].word.end > MAX_CLAUSE_GAP_S:
                stop = j
                break
            if t.norm in _CAUSE and content >= MS_TAIL_MIN_CONTENT:
                stop, tail = j, j
                break
            if t.word.end - toks[first].word.start > MS_MAX_BEAT_S:
                stop = j
                break
            if t.norm not in _STOP_EDGE | _FILLERS | _INTERJ:
                content += 1
            if t.word.word.rstrip().endswith(_TERMINAL):
                stop = j + 1
                break
            j += 1
    return stop - 1, tail


def _ms_window(toks: list[_Tok], marks: list[_Marker], verified: dict[int, str]) -> Candidate | Rejection:
    """One candidate from exactly `MS_BEATS` consecutive markers."""
    bounds: list[tuple[int, int]] = []
    tail_i: int | None = None
    for n, mk in enumerate(marks):
        last = n == len(marks) - 1
        limit = len(toks) if last else marks[n + 1].k
        end, tail = _ms_beat_end(toks, mk.k, limit, last)
        bounds.append((mk.k, end))
        tail_i = tail if tail is not None else tail_i
    first_t, last_t = toks[bounds[0][0]], toks[bounds[-1][1]]
    total = last_t.word.end - first_t.word.start
    at = first_t.word.start
    for n, (s, e) in enumerate(bounds):
        dur = toks[e].word.end - toks[s].word.start
        if dur < MS_MIN_BEAT_S:
            return Rejection("too_short", f"{KIND_MULTI_STATE}: beat {n + 1} is {dur:.1f}s", at, last_t.word.end)
        if dur > MS_MAX_BEAT_S:
            return Rejection("too_long", f"{KIND_MULTI_STATE}: beat {n + 1} is {dur:.1f}s", at, last_t.word.end)
        if len(_content_norms(toks[s + 1:e + 1])) < MS_MIN_CONTENT_WORDS:
            return Rejection("weak_structure", f"{KIND_MULTI_STATE}: beat {n + 1} carries too little speech", at, last_t.word.end)
        if n + 1 < len(bounds) and toks[bounds[n + 1][0]].word.start - toks[e].word.end > MS_MAX_BEAT_GAP_S:
            return Rejection("weak_structure", f"{KIND_MULTI_STATE}: gap before beat {n + 2}", at, last_t.word.end)
    if total < MS_MIN_TOTAL_S:
        return Rejection("too_short", f"{KIND_MULTI_STATE}: {total:.1f}s", at, last_t.word.end)
    if total > MS_MAX_TOTAL_S:
        return Rejection("too_long", f"{KIND_MULTI_STATE}: {total:.1f}s", at, last_t.word.end)

    conns = [toks[m.k].norm for m in marks]
    bodies = [set(_content_norms(toks[s + 1:e + 1])) for s, e in bounds]
    frame_pairs = sum(1 for x, y in itertools.pairwise(bodies) if len(x & y) >= 2)
    repeated = max((conns.count(c) for c in set(conns)), default=0)
    ordinal_start = marks[0].kind == "ordinal"
    if not (ordinal_start or repeated >= MS_BEATS or conns[-1] in _PROCESS_LAST or frame_pairs >= 1):
        return Rejection("weak_structure", f"{KIND_MULTI_STATE}: markers without a parallel structure", at, last_t.word.end)
    a_i, b_i = bounds[0][0], bounds[-1][1]
    conf, dens = _confidence(toks, a_i, b_i), _density(toks, a_i, b_i)
    if conf < MIN_WORD_CONFIDENCE:
        return Rejection("low_asr_confidence", f"{KIND_MULTI_STATE}: conf {conf:.2f}", at, last_t.word.end)
    if dens < MIN_WORDS_PER_SECOND:
        return Rejection("sparse_speech", f"{KIND_MULTI_STATE}: {dens:.2f} words/s", at, last_t.word.end)

    skip: set[str] = set()
    for x, y in itertools.pairwise(bodies):
        skip |= x & y  # a repeated frame ("عندنا دراسة كاملة") is never a label
    points: list[Point] = []
    meta: list[dict] = []
    warnings: list[str] = []
    for n, (s, e) in enumerate(bounds):
        info = _ms_derive_label(toks[s + 1:e + 1], skip)
        if n in verified:
            info = {**info, "label": verified[n], "label_source": "user_verified", "transform": "user_override"}
        info.update(marker=toks[s].word.word.strip(), marker_kind=marks[n].kind, start=round(toks[s].word.start, 3),
                    end=round(toks[e].word.end, 3))
        if info["label_source"] == "derived" and info["confidence"] < LABEL_VERIFY_BELOW:
            warnings.append(f"label_below_{LABEL_VERIFY_BELOW}:state{n + 1}:{info['confidence']}")
        if info["label_source"] == "verbatim":
            warnings.append(f"label_unverified:state{n + 1}")
        meta.append(info)
        points.append(Point(info["label"], [t.word for t in toks[s:e + 1]], s, e))
    if total > MS_TARGET_TOTAL_S:
        warnings.append(f"long_for_short_shot:{total:.1f}s")
    reasons = ["multi_state_sequence", f"points={MS_BEATS}"] + (["ordinal_start"] if ordinal_start else []) + (
        ["repeated_connective"] if repeated >= 2 else []) + (["repeated_frame"] if frame_pairs else [])
    score = min(0.95, 0.66 + 0.08 * ordinal_start + 0.05 * (repeated >= 2) + 0.06 * min(frame_pairs, 1) + 0.12 * (conf - 0.5))
    extra: dict = {"states": meta, "total_s": round(total, 3)}
    if tail_i is not None:
        te = tail_i
        while te + 1 < len(toks) and toks[te + 1].seg == toks[tail_i].seg and not toks[te].word.word.rstrip().endswith(_TERMINAL):
            te += 1
        extra["tail_resolve"] = {"start": round(toks[tail_i].word.start, 3), "end": round(toks[te].word.end, 3),
                                 "text": " ".join(t.word.word.strip() for t in toks[tail_i:te + 1]), "used": False}
    return Candidate(
        kind=KIND_MULTI_STATE, start=first_t.word.start, end=last_t.word.end, headline="", headline_words=[], points=points,
        score=round(score, 3), reasons=reasons, warnings=warnings, extra=extra,
    )


def _multi_state_candidates(toks: list[_Tok], verified: dict[int, str] | None = None) -> list[Candidate | Rejection]:
    marks = _ms_markers(toks)
    if len(marks) < MS_BEATS:
        if len(marks) == 2:
            return [Rejection("too_few_points", f"{KIND_MULTI_STATE}: 2 beats, {MS_BEATS} states needed",
                              toks[marks[0].k].word.start, toks[marks[1].k].word.end)]
        return []
    results: list[Candidate | Rejection] = []
    for i in range(len(marks) - MS_BEATS + 1):
        run = marks[i:i + MS_BEATS]
        if any(toks[b.k].word.start - toks[a.k].word.start > MS_MAX_BEAT_S + MS_MAX_BEAT_GAP_S for a, b in itertools.pairwise(run)):
            continue
        r = _ms_window(toks, run, verified or {})
        nxt = marks[i + MS_BEATS] if len(marks) > i + MS_BEATS else None
        if isinstance(r, Candidate) and nxt is not None and (
                toks[nxt.k].word.start - toks[run[-1].k].word.start <= MS_MAX_BEAT_S + MS_MAX_BEAT_GAP_S):
            r.warnings.append(f"trimmed_to_{MS_BEATS}_beats")
        results.append(r)
    if not results:
        results.append(Rejection("weak_structure", f"{KIND_MULTI_STATE}: markers are not consecutive"))
    return results


def find_multi_state(
    transcript: Transcript, *, window: tuple[float, float] | None = None, verified_labels: dict[int, str] | None = None,
    max_candidates: int = 3, min_spacing_s: float = 8.0,
) -> EligibilityResult:
    """Ranked, non-overlapping `multi_state_sequence` candidates (or rejections; fail closed). `verified_labels` maps a
    state index to a label the user has verified (it replaces the derived label and is recorded as user_verified)."""
    toks = _tokens(transcript)
    if window is not None:
        toks = [t for t in toks if window[0] - 1e-6 <= t.word.start and t.word.end <= window[1] + 1e-6]
        for n, t in enumerate(toks):
            t.i = n
    result = EligibilityResult()
    if len(toks) < 8:
        result.rejections.append(Rejection("no_speech", "not enough timed words"))
        return result
    found = _multi_state_candidates(toks, verified_labels)
    cands = sorted((f for f in found if isinstance(f, Candidate)), key=lambda c: (-c.score, c.start))
    taken: list[Candidate] = []
    for c in cands:
        if any(c.start < o.end + min_spacing_s and o.start < c.end + min_spacing_s for o in taken):
            continue
        taken.append(c)
        if len(taken) >= max_candidates:
            break
    _annotate_uncertainty(taken)
    result.candidates = taken
    result.rejections = [f for f in found if isinstance(f, Rejection)]
    if not result.candidates and not result.rejections:
        result.rejections.append(Rejection("no_structure", "no three-beat spoken sequence"))
    return result


def _annotate_uncertainty(cands: list[Candidate]) -> None:
    for c in cands:
        words = [*c.headline_words, *[w for p in c.points for w in p.words]]
        c.uncertain = [
            {"word": w.word, "start": round(w.start, 3), "end": round(w.end, 3), "confidence": round(w.confidence, 3)}
            for w in words if w.confidence < MATERIAL_LOW_CONFIDENCE
        ]
        if c.uncertain:
            c.warnings.append("verify_low_confidence_words")


def find_candidates(
    transcript: Transcript, *, window: tuple[float, float] | None = None, max_candidates: int = 3, min_spacing_s: float = 20.0,
    include_multi_state: bool = False,
) -> EligibilityResult:
    """Ranked, non-overlapping candidates, or an empty list with rejection reasons (fail closed)."""
    toks = _tokens(transcript)
    if window is not None:
        toks = [t for t in toks if window[0] - 1e-6 <= t.word.start and t.word.end <= window[1] + 1e-6]
        for n, t in enumerate(toks):
            t.i = n
    result = EligibilityResult()
    if len(toks) < 8:
        result.rejections.append(Rejection("no_speech", "not enough timed words"))
        return result
    m = _find_markers(toks)
    found: list[Candidate | Rejection] = []
    ords = sorted({*m["ord"], *m["num"]})
    if len(ords) >= 2:
        found += _group(KIND_ENUMERATION, toks, ords, 1, "enumerated_points", 0.82)
    proc = m["process"]
    if len(proc) >= 2 and any(toks[k].norm in _PROCESS_NEXT | _PROCESS_LAST for k in proc):
        found += _group(KIND_PROCESS, toks, proc, 1, "ordered_steps", 0.74)
    if len(m["cond"]) >= 2:
        found += _group(KIND_OPTIONS, toks, m["cond"], 1, "parallel_options", 0.66)
    found += _pair_candidates(KIND_CAUSE_EFFECT, toks, m["cause"], 0.58, 1)
    found += _pair_candidates(KIND_DEFINITION, toks, m["define"], 0.58, 2)
    found += _contrast_candidates(toks)
    if include_multi_state:
        found += _multi_state_candidates(toks)

    cands = sorted((f for f in found if isinstance(f, Candidate)), key=lambda c: (-c.score, c.start))
    taken: list[Candidate] = []
    for c in cands:
        if any(c.start < o.end + min_spacing_s and o.start < c.end + min_spacing_s for o in taken):
            continue
        taken.append(c)
        if len(taken) >= max_candidates:
            break
    _annotate_uncertainty(taken)
    result.candidates = sorted(taken, key=lambda c: -c.score)
    result.rejections = [f for f in found if isinstance(f, Rejection)]
    if not result.candidates and not result.rejections:
        result.rejections.append(Rejection("no_structure", "no enumeration, process, options, cause/effect, definition or contrast"))
    return result
