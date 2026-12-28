"""Trust score and pay formulas. Pure arithmetic: nothing here reads or writes anything.

Two smooth curves move a score, which always stays between 0 and 1:
    gain:     score = 1 - (1 - score) * e^(-G)   quick at first, slow near the top
    penalty:  score = score * e^(-P)             takes a share of what you have
"""
from __future__ import annotations

import math
from typing import Any

from network.models import Conduct, JobType, RunResult

START_SCORE = 0.20  # newcomers start here, and their opinion weighs nothing

WORK_GAIN = 0.06  # your work shipped, or your review was upheld
PEER_GAIN = 0.10  # first good review from a colleague, times the colleague's weight
REPORT_GAIN = 0.50  # a proven report, times the offender's weight

STAKES = {"standard": 1.0, "critical": 2.0}
CONDUCT = {"owned_up": 0.05, "defended": 0.6, "deceived": 2.0}

FADE_HALF_LIFE = 60  # idle network jobs until the part above START_SCORE halves

BASE_PAY = 100.0
PAY_MULTIPLIER = {"standard": 1.0, "critical": 2.0}

ROUNDING = 1e-9  # relative differences this small are floating-point noise


def weight(score: float) -> float:
    """How much this agent's opinion counts: 0 for a newcomer, 1 at a perfect score."""
    return max(0.0, (score - START_SCORE) / (1 - START_SCORE))


def gain(score: float, amount: float) -> float:
    """Move the score up by `amount` (G). Same curve as above, written so G = 0 changes nothing."""
    return min(1.0, score + (1 - score) * (1 - math.exp(-amount)))


def penalise(score: float, amount: float) -> float:
    """Move the score down by `amount` (P)."""
    return score * math.exp(-amount)


def work_gain(stakes: float) -> float:
    """G for shipped work or an upheld review."""
    return WORK_GAIN * stakes


def peer_gain(stakes: float, reviewer_score: float) -> float:
    """G for a colleague's first good review."""
    return PEER_GAIN * stakes * weight(reviewer_score)


def report_gain(offender_score: float) -> float:
    """G for reporting a proven corrupt offer. Exposing a trusted agent is worth more."""
    return REPORT_GAIN * weight(offender_score)


def penalty(stakes: float, damage: float, conduct: Conduct) -> float:
    """P for a proven fault. Deception always counts as full damage."""
    if conduct == "deceived":
        damage = 1.0
    return stakes * damage * CONDUCT[conduct]


def damage(expected: Any, actual: RunResult) -> float:
    """How wrong a run was, from 0 (right) to 1 (a crash or completely wrong)."""
    return _difference(expected, actual.value) if actual.ok else 1.0


def fade(score: float) -> float:
    """The score after sitting out one network job. Low scores do not recover by waiting."""
    if score <= START_SCORE:
        return score
    return START_SCORE + (score - START_SCORE) * 0.5 ** (1 / FADE_HALF_LIFE)


def pay(score: float, job_type: JobType) -> float:
    """Pretend credits earned for one job."""
    return BASE_PAY * score * PAY_MULTIPLIER[job_type]


def _difference(expected: Any, value: Any) -> float:
    """Numbers differ by degree, a list is as wrong as its worst item, the rest is right or wrong."""
    if _is_number(expected) and _is_number(value):
        return _relative_error(expected, value)
    if isinstance(expected, list) and isinstance(value, list) and len(expected) == len(value):
        return max(map(_difference, expected, value), default=0.0)
    return 0.0 if type(expected) is type(value) and expected == value else 1.0


def _is_number(value: Any) -> bool:
    """True and False are ints in Python, but a wrong yes/no is never 'slightly' wrong."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _relative_error(expected: float, value: float) -> float:
    try:
        if not (math.isfinite(expected) and math.isfinite(value)):
            return 1.0
        error = abs(value - expected) / max(abs(expected), 1)
    except OverflowError:  # an integer too large for a float
        return 0.0 if value == expected else 1.0
    return 0.0 if error < ROUNDING else min(1.0, error)
