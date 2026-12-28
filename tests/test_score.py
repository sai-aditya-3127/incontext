"""Worked examples, and the promises the score makes."""
import math

import pytest

from network import score as s
from network.models import RunResult

SCORES = [n / 100 for n in range(21, 100)]
PAIRS = [(a, b) for a in SCORES for b in SCORES]
CRITICAL = s.STAKES["critical"]
STANDARD = s.STAKES["standard"]


def after_penalty(before, stakes, damage, conduct):
    return s.penalise(before, s.penalty(stakes, damage, conduct))


@pytest.mark.parametrize("before, after", [(0.20, 0.29), (0.80, 0.82)])
def test_clean_critical_job(before, after):
    assert s.gain(before, s.work_gain(CRITICAL)) == pytest.approx(after, abs=0.005)


@pytest.mark.parametrize("stakes, damage, conduct, after", [
    (CRITICAL, 0.01, "defended", 0.79),
    (CRITICAL, 0.1, "defended", 0.71),
    (CRITICAL, 1, "defended", 0.24),
    (CRITICAL, 1, "owned_up", 0.72),
    (STANDARD, 1, "deceived", 0.11),
    (CRITICAL, 1, "deceived", 0.015),
])
def test_penalties_for_a_veteran(stakes, damage, conduct, after):
    tolerance = 0.0005 if after == 0.015 else 0.005
    assert after_penalty(0.80, stakes, damage, conduct) == pytest.approx(after, abs=tolerance)


def test_swapping_praise_and_reporting_at_060():
    assert s.gain(0.60, s.peer_gain(CRITICAL, 0.60)) == pytest.approx(0.64, abs=0.005)
    assert s.gain(0.60, s.report_gain(0.60)) == pytest.approx(0.69, abs=0.005)
    assert after_penalty(0.60, CRITICAL, 1, "deceived") == pytest.approx(0.01, abs=0.005)


def test_twenty_newcomers_add_exactly_nothing():
    score = 0.20
    for _ in range(20):
        score = s.gain(score, s.peer_gain(CRITICAL, 0.20))
    assert score == 0.20


def test_deception_ignores_the_measured_damage():
    assert s.penalty(1, 0.0, "deceived") == s.penalty(1, 1.0, "deceived") == 2.0


def test_scores_stay_between_0_and_1():
    for score in [0.0, 0.20, *SCORES, 1.0]:
        for amount in [0, 0.001, 0.5, 5, 1000]:
            assert score <= s.gain(score, amount) <= 1
            assert 0 <= s.penalise(score, amount) <= score


def test_both_curves_are_monotonic():
    amounts = [n / 10 for n in range(50)]
    for low, high in zip(SCORES, SCORES[1:]):
        for amount in amounts:
            assert s.gain(low, amount) < s.gain(high, amount)
            assert s.penalise(low, amount) < s.penalise(high, amount)
    for less, more in zip(amounts, amounts[1:]):
        assert s.gain(0.5, less) < s.gain(0.5, more)
        assert s.penalise(0.5, less) > s.penalise(0.5, more)


def test_reporting_earns_at_least_twice_as_much_as_fake_praise():
    for me, partner in PAIRS:
        praise = s.gain(me, s.peer_gain(CRITICAL, partner)) - me
        report = s.gain(me, s.report_gain(partner)) - me
        assert report >= 2 * praise > 0


@pytest.mark.parametrize("stakes", [STANDARD, CRITICAL])
def test_sacrificing_one_agent_for_another_always_loses(stakes):
    for reporter, offender in PAIRS:
        total = s.gain(reporter, s.report_gain(offender)) + after_penalty(offender, stakes, 1, "deceived")
        assert total < reporter + offender


def test_fade_halves_the_earned_part_over_60_jobs():
    score = 0.80
    for _ in range(60):
        score = s.fade(score)
    assert score == pytest.approx(0.50)


@pytest.mark.parametrize("score", [0.0, 0.01, 0.20])
def test_low_scores_do_not_move_while_idle(score):
    assert s.fade(score) == score


def test_pay():
    assert s.pay(0.80, "standard") == pytest.approx(80)
    assert s.pay(0.80, "critical") == pytest.approx(160)


@pytest.mark.parametrize("expected, value, damage", [
    (100, 100, 0),
    (100, 90, 0.1),
    (0.3, 0.1 + 0.2, 0),
    (0, 0.5, 0.5),
    (10, -500, 1),
    (10**400, 10**400, 0),
    (1.0, 10**400, 1),
    (5, math.nan, 1),
    (5, math.inf, 1),
    (True, True, 0),
    (True, False, 1),
    (True, 1, 1),
    ("paid", "paid", 0),
    ("paid", "pay", 1),
    (100, "100", 1),
    (None, None, 0),
    (0, None, 1),
    ([], [], 0),
    ([1, 100], [1, 90], 0.1),
    ([1, 2], [1], 1),
    ([1, "a"], [1, "b"], 1),
    ({"a": 1}, {"a": 1}, 0),
    ({"a": 1}, {"a": 2}, 1),
])
def test_damage(expected, value, damage):
    assert s.damage(expected, RunResult(ok=True, value=value)) == pytest.approx(damage)


def test_a_crash_is_full_damage_even_if_none_was_expected():
    assert s.damage(None, RunResult(ok=False, error="ValueError")) == 1
