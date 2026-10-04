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

import re
from dataclasses import dataclass, field

from video_edit_agent.advanced.spec import Beat
from video_edit_agent.core.schemas import Transcript, Word

KIND_ENUMERATION = "enumeration"
KIND_PROCESS = "process"
KIND_OPTIONS = "parallel_options"
KIND_CAUSE_EFFECT = "cause_effect"
KIND_DEFINITION = "definition"

MIN_POINTS, MAX_POINTS = 2, 4
MAX_WINDOW_S = 30.0
MIN_POINT_GAP_S = 1.2
MAX_LABEL_WORDS = 6
MIN_LABEL_WORDS = 2
MIN_SCORE = 0.62
MIN_WORD_CONFIDENCE = 0.45
MIN_WORDS_PER_SECOND = 0.9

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
_CONDITIONALS = {"لو", "اذا", "ولو", "واذا", "if", "when", "كان"}
_CAUSE = {"عشان", "علشان", "لان", "بسبب", "because", "since"}
_DEFINE_PAIRS = {("عباره", "عن"), ("معناه", ""), ("means", "that"), ("stands", "for")}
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


def find_candidates(
    transcript: Transcript, *, window: tuple[float, float] | None = None, max_candidates: int = 3, min_spacing_s: float = 20.0,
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

    cands = sorted((f for f in found if isinstance(f, Candidate)), key=lambda c: (-c.score, c.start))
    taken: list[Candidate] = []
    for c in cands:
        if any(c.start < o.end + min_spacing_s and o.start < c.end + min_spacing_s for o in taken):
            continue
        taken.append(c)
        if len(taken) >= max_candidates:
            break
    result.candidates = sorted(taken, key=lambda c: -c.score)
    result.rejections = [f for f in found if isinstance(f, Rejection)]
    if not result.candidates and not result.rejections:
        result.rejections.append(Rejection("no_structure", "no enumeration, process, options, cause/effect or definition"))
    return result
