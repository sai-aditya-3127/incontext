"""Who may be hired, how likely it is, and what the human can see about it."""
from random import Random

import pytest

from network.discovery import NoTeam, eligible, pick, pick_team
from network.models import Agent


def agent(name, role="developer", score=0.5, owner=None, **extra):
    return Agent(id=name, name=name.title(), role=role, owner=owner or f"owner-{name}",
                 public_key="", score=score, **extra)


LEAD = agent("lead", "lead", 0.9, owner="company")
ALPHA = agent("alpha", score=0.8)
BETA = agent("beta", score=0.6)
GAMMA = agent("gamma", score=0.2)
DELTA = agent("delta", "tester", 0.7)
COMPANY = [LEAD, ALPHA, BETA, GAMMA, DELTA]


def test_eligible_says_why_others_were_dropped():
    paused = agent("paused", status="paused")
    sibling = agent("sibling", owner="owner-alpha")
    candidates, dropped = eligible([*COMPANY, paused, sibling], "developer", {"alpha"}, {"owner-alpha"})
    assert candidates == [BETA, GAMMA]
    assert dropped == {
        "lead": "is a lead, not a developer",
        "alpha": "already on this job",
        "delta": "is a tester, not a developer",
        "paused": "paused",
        "sibling": "same owner as someone on this job",
    }


def test_odds_follow_the_score():
    rng = Random(1)
    picks = [pick([ALPHA, GAMMA], rng) for _ in range(5000)]
    assert picks[0][1] == pytest.approx({"alpha": 0.8, "gamma": 0.2})
    assert sum(chosen is ALPHA for chosen, _ in picks) / 5000 == pytest.approx(0.8, abs=0.03)


def test_if_every_score_is_zero_the_odds_are_equal():
    _, odds = pick([agent("a", score=0), agent("b", score=0)], Random(1))
    assert odds == {"a": 0.5, "b": 0.5}


def test_the_same_seed_gives_the_same_team():
    assert pick_team(COMPANY, "critical", LEAD, Random(7)) == pick_team(COMPANY, "critical", LEAD, Random(7))


def test_standard_team_is_a_developer_and_a_tester():
    workers = pick_team(COMPANY, "standard", LEAD, Random(1)).workers
    assert [w.role for w in workers] == ["developer", "tester"]


def test_critical_team_has_a_senior_and_newcomers_can_join():
    teams = [pick_team(COMPANY, "critical", LEAD, Random(seed)).workers for seed in range(50)]
    assert all(a.id != b.id and max(a.score, b.score) >= 0.5 for a, b in teams)
    assert any(GAMMA in team for team in teams)


def test_critical_team_without_any_senior_still_forms():
    juniors = [LEAD, agent("x", score=0.2), agent("y", score=0.3)]
    assert len(pick_team(juniors, "critical", LEAD, Random(1)).workers) == 2


def test_same_owner_never_shares_a_job():
    sibling = agent("sibling", score=0.8, owner=ALPHA.owner)
    for seed in range(50):
        workers = pick_team([*COMPANY, sibling], "critical", LEAD, Random(seed)).workers
        assert len({w.owner for w in workers}) == 2


def test_a_possible_team_is_always_found():
    """Alpha shares an owner with the only tester, so Beta must be chosen."""
    tester = agent("tester", "tester", owner=ALPHA.owner)
    for seed in range(20):
        assert pick_team([LEAD, ALPHA, BETA, tester], "standard", LEAD, Random(seed)).workers == [BETA, tester]


def test_log_shows_candidates_odds_and_exclusions():
    team = pick_team(COMPANY, "critical", LEAD, Random(1))
    first, second = team.log
    assert [c["id"] for c in first["candidates"]] == ["alpha", "beta"]
    assert sum(c["odds"] for c in first["candidates"]) == pytest.approx(1, abs=0.001)
    assert first["excluded"]["gamma"] == "this seat needs a score of 0.50 or more"
    assert [first["picked"], second["picked"]] == [w.id for w in team.workers]
    assert second["excluded"][first["picked"]] == "already on this job"


def test_no_team_explains_itself():
    with pytest.raises(NoTeam, match="no eligible tester|no partner"):
        pick_team([LEAD, ALPHA], "standard", LEAD, Random(1))
    with pytest.raises(NoTeam, match="no eligible developer"):
        pick_team([LEAD], "critical", LEAD, Random(1))
