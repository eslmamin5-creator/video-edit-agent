"""Creative restraint / density policy.

A decision policy, not a timing template: there is no "one scene every N seconds". Each proposal gets a net score from
its own merit (confidence x importance/payoff) minus CONTINUOUS penalties for nearby accepted scenes, repetition of a
look, overall coverage and a stable edit that already does the job. Proposals are accepted greedily, best first,
re-scoring after every acceptance, until nothing clears the threshold. Zero acceptances is a normal outcome.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from video_edit_agent.creative.models import CreativeMomentProposal, VisualDescriptor

ACCEPT_THRESHOLD = 0.28
PROXIMITY_WEIGHT = 0.4
PROXIMITY_TAU_S = 12.0
REPETITION_WEIGHT = 0.3
DENSITY_WEIGHT = 0.5
SUFFICIENCY_WEIGHT = 0.35

_TOKEN = re.compile(r"\w+", re.UNICODE)


def _tokens(d: VisualDescriptor) -> set[str]:
    text = " ".join(
        [d.composition, d.speaker_position, d.depth, d.typography, d.motion, d.transition, *d.primitives]
    ).lower()
    return set(_TOKEN.findall(text))


def descriptor_similarity(a: VisualDescriptor, b: VisualDescriptor) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


@dataclass(frozen=True)
class Placed:
    """A scene already accepted or locked: where it is and what it looks like."""

    start: float
    end: float
    descriptor: VisualDescriptor


def _gap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    if a_end < b_start:
        return b_start - a_end
    if b_end < a_start:
        return a_start - b_end
    return 0.0


def merit(p: CreativeMomentProposal) -> float:
    return max(0.0, min(1.0, p.confidence)) * (0.5 * p.importance + 0.5 * p.visual_payoff)


def net_score(
    p: CreativeMomentProposal,
    placed: Sequence[Placed],
    history: Sequence[VisualDescriptor],
    timeline_duration: float,
    stable_load: Callable[[float, float], float] | None = None,
) -> tuple[float, list[str]]:
    """Net score and the human-readable reasons for each penalty applied."""
    reasons: list[str] = []
    score = merit(p)

    prox = 0.0
    for q in placed:
        g = _gap(p.window_start, p.window_end, q.start, q.end)
        prox = max(prox, math.exp(-g / PROXIMITY_TAU_S))
    if prox > 0.05:
        score -= PROXIMITY_WEIGHT * prox
        reasons.append(f"nearby advanced scene (proximity {prox:.2f})")

    sim = 0.0
    for d in [*history, *[q.descriptor for q in placed]]:
        sim = max(sim, descriptor_similarity(p.descriptor, d))
    if sim > 0.05:
        score -= REPETITION_WEIGHT * sim
        reasons.append(f"resembles an earlier look (similarity {sim:.2f})")

    if timeline_duration > 0:
        covered = sum(q.end - q.start for q in placed) + (p.window_end - p.window_start)
        coverage = min(1.0, covered / timeline_duration)
        dens = coverage * coverage
        score -= DENSITY_WEIGHT * dens * 0.5
        if dens > 0.15:
            reasons.append(f"advanced coverage already {coverage:.0%}")

    if stable_load is not None:
        load = max(0.0, min(1.0, stable_load(p.window_start, p.window_end)))
        if load > 0.05:
            score -= SUFFICIENCY_WEIGHT * load
            reasons.append(f"stable edit already covers the moment ({load:.0%})")
    return score, reasons


def select(
    proposals: Sequence[CreativeMomentProposal],
    *,
    placed: Sequence[Placed] = (),
    history: Sequence[VisualDescriptor] = (),
    timeline_duration: float = 0.0,
    stable_load: Callable[[float, float], float] | None = None,
    threshold: float = ACCEPT_THRESHOLD,
) -> tuple[list[CreativeMomentProposal], list[str], dict[str, str]]:
    """Greedy, re-evaluating selection. Returns (accepted, notes, declined {proposal_id: reason})."""
    accepted: list[CreativeMomentProposal] = []
    notes: list[str] = []
    declined: dict[str, str] = {}
    pool = list(proposals)
    cur = list(placed)
    while pool:
        scored = [(net_score(p, cur, history, timeline_duration, stable_load), p) for p in pool]
        scored.sort(key=lambda sp: (-sp[0][0], sp[1].proposal_id))
        (score, reasons), best = scored[0]
        if score < threshold:
            for (s, rs), p in scored:
                why = "; ".join(rs) or "weak moment"
                declined[p.proposal_id] = f"net score {s:.2f} below threshold: {why}"
                notes.append(f"{p.proposal_id}: left to the stable edit ({why})")
            break
        accepted.append(best)
        cur.append(Placed(best.window_start, best.window_end, best.descriptor))
        notes.append(f"{best.proposal_id}: accepted (net {score:.2f})" + (f" despite {'; '.join(reasons)}" if reasons else ""))
        pool = [p for p in pool if p.proposal_id != best.proposal_id]
    return accepted, notes, declined
