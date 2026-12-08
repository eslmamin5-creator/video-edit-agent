"""Behind-subject Arabic display typography helpers (smart kashida + forehead Y-placement).

Applies typographic kashida stretching (`\u0640` ـ) strictly for short/medium Arabic display
words rendered on the `behind_subject` layer — never for bottom captions (`public/captions.json`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

KASHIDA = "\u0640"

# Arabic letters that NEVER connect to the following (left) letter.
NON_LEFT_CONNECTING_LETTERS = frozenset("اأإآدذرزوؤءةىٱـ")

# Standard dual-joining Arabic letters (connect both right and left).
DUAL_JOINING_ARABIC_LETTERS = frozenset("بتثجحخسشصضطظعغفقكلمنهيئ")

# Arabic letters that accept an incoming connection from the right (all Arabic letters except standalone hamza `ء`).
RIGHT_JOINING_ARABIC_LETTERS = DUAL_JOINING_ARABIC_LETTERS | frozenset("اأإآدذرزوؤةىٱ")

_ALEF_LIGATURE_TARGETS = frozenset("اأإآٱ")
_DIACRITIC_RE = re.compile(r"[\u064b-\u065f\u0670]")
_TOKEN_SPLIT_RE = re.compile(r"(\s+)")

# Upper head / forehead anchor ratio (fraction from top of canvas) so behind-subject text
# sits cleanly around/above the forehead without key letters hiding behind the center of the head.
BEHIND_SUBJECT_DEFAULT_Y_RATIO = 0.18
BEHIND_SUBJECT_Y_MIN_RATIO = 0.12
BEHIND_SUBJECT_Y_MAX_RATIO = 0.28


@dataclass(frozen=True)
class BehindSubjectTextLayout:
    """Display text and vertical placement spec for the `behind_subject` layer."""

    text: str
    original_text: str
    y_ratio: float
    y_px: int
    y_percent: str
    anchor: str = "upper_head_forehead"
    kashida_applied: bool = False


def _split_clusters(token: str) -> list[tuple[str, str]]:
    """Group each base character with any immediately following Arabic combining diacritics."""
    clusters: list[tuple[str, str]] = []
    for ch in token:
        if _DIACRITIC_RE.fullmatch(ch) and clusters:
            base, chunk = clusters[-1]
            clusters[-1] = (base, chunk + ch)
        else:
            clusters.append((ch, ch))
    return clusters


def _stretch_arabic_token(
    token: str,
    *,
    kashida_count: int | None = None,
    min_letters: int = 2,
    max_letters: int = 10,
) -> str:
    if not token or KASHIDA in token:
        return token

    clusters = _split_clusters(token)
    arabic_indices = [
        idx
        for idx, (base, _chunk) in enumerate(clusters)
        if base in DUAL_JOINING_ARABIC_LETTERS or base in NON_LEFT_CONNECTING_LETTERS
    ]
    letter_count = len(arabic_indices)
    if letter_count < min_letters or letter_count > max_letters:
        return token

    valid_joins: list[int] = []
    for idx in range(len(clusters) - 1):
        left_base = clusters[idx][0]
        right_base = clusters[idx + 1][0]
        if left_base in NON_LEFT_CONNECTING_LETTERS:
            continue
        if left_base not in DUAL_JOINING_ARABIC_LETTERS:
            continue
        if right_base not in RIGHT_JOINING_ARABIC_LETTERS:
            continue
        # Never split the mandatory Lam-Alef (`لا`) ligature with a kashida.
        if left_base == "ل" and right_base in _ALEF_LIGATURE_TARGETS:
            continue
        valid_joins.append(idx)

    if not valid_joins:
        return token

    # Pick the valid join closest to the middle of the Arabic word.
    mid = (arabic_indices[0] + arabic_indices[-1]) / 2.0
    best_idx = min(valid_joins, key=lambda i: (abs((i + 0.5) - mid), i))

    if kashida_count is None:
        count = 2 if letter_count <= 3 else 3
    else:
        if isinstance(kashida_count, bool) or int(kashida_count) < 1:
            raise ValueError("kashida_count must be a positive integer")
        count = int(kashida_count)

    parts = [chunk for _base, chunk in clusters]
    parts[best_idx] = parts[best_idx] + (KASHIDA * count)
    return "".join(parts)


def apply_behind_subject_kashida(
    text: str,
    *,
    kashida_count: int | None = None,
    min_letters: int = 2,
    max_letters: int = 10,
) -> str:
    """Stretch short/medium Arabic words for the `behind_subject` layer using kashida (`\u0640`).

    Inserts 2-3 kashida characters in the middle of each eligible Arabic word strictly between
    valid left-connecting letters (never after `ا أ إ آ د ذ ر ز و ؤ ء ة ى`, never splitting `لا`,
    and never touching non-Arabic tokens). Bottom captions must NOT use this helper.
    """
    if not text:
        return text
    pieces = _TOKEN_SPLIT_RE.split(text)
    out: list[str] = []
    for piece in pieces:
        if not piece or piece.isspace():
            out.append(piece)
        else:
            out.append(
                _stretch_arabic_token(
                    piece,
                    kashida_count=kashida_count,
                    min_letters=min_letters,
                    max_letters=max_letters,
                )
            )
    return "".join(out)


def behind_subject_typography_layout(
    text: str,
    *,
    frame_height: int = 1920,
    kashida_count: int | None = None,
    head_top_ratio: float | None = None,
    min_letters: int = 2,
    max_letters: int = 10,
) -> BehindSubjectTextLayout:
    """Return kashida-stretched behind-subject text and an upper-head/forehead Y position."""
    if frame_height <= 0:
        raise ValueError("frame_height must be > 0")
    stretched = apply_behind_subject_kashida(
        text,
        kashida_count=kashida_count,
        min_letters=min_letters,
        max_letters=max_letters,
    )
    if head_top_ratio is not None:
        raw_ratio = float(head_top_ratio) - 0.04
        y_ratio = max(BEHIND_SUBJECT_Y_MIN_RATIO, min(BEHIND_SUBJECT_Y_MAX_RATIO, raw_ratio))
    else:
        y_ratio = BEHIND_SUBJECT_DEFAULT_Y_RATIO
    y_ratio = round(y_ratio, 4)
    return BehindSubjectTextLayout(
        text=stretched,
        original_text=text,
        y_ratio=y_ratio,
        y_px=round(y_ratio * frame_height),
        y_percent=f"{round(y_ratio * 100.0, 1)}%",
        anchor="upper_head_forehead",
        kashida_applied=stretched != text,
    )


__all__ = [
    "BEHIND_SUBJECT_DEFAULT_Y_RATIO",
    "BEHIND_SUBJECT_Y_MAX_RATIO",
    "BEHIND_SUBJECT_Y_MIN_RATIO",
    "DUAL_JOINING_ARABIC_LETTERS",
    "KASHIDA",
    "NON_LEFT_CONNECTING_LETTERS",
    "RIGHT_JOINING_ARABIC_LETTERS",
    "BehindSubjectTextLayout",
    "apply_behind_subject_kashida",
    "behind_subject_typography_layout",
]
