"""Hiring: drop agents who may not take the job, then pick by chance, weighted by score."""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from random import Random
from typing import Any

from network.models import Agent, JobType, Role

SENIOR_SCORE = 0.50  # a critical job needs one developer at or above this, if there is one


class NoTeam(Exception):
    """Not enough eligible agents. The message says why."""


@dataclass
class TeamPick:
    """The hired workers, and one log entry per seat for the human to read."""
    workers: list[Agent] = field(default_factory=list)
    log: list[dict[str, Any]] = field(default_factory=list)


def eligible(
    agents: list[Agent], role: Role, exclude_ids: Collection[str], exclude_owners: Collection[str]
) -> tuple[list[Agent], dict[str, str]]:
    """Return the agents who may take a seat, and for everyone else the reason by id."""
    candidates, excluded = [], {}
    for agent in agents:
        reason = _why_not(agent, role, exclude_ids, exclude_owners)
        if reason:
            excluded[agent.id] = reason
        else:
            candidates.append(agent)
    return candidates, excluded


def pick(candidates: list[Agent], rng: Random) -> tuple[Agent, dict[str, float]]:
    """Choose one agent with probability score / total score. Return it and all the odds by id."""
    if not candidates:
        raise NoTeam("no eligible candidates")
    total = sum(agent.score for agent in candidates)
    if total > 0:
        odds = {agent.id: agent.score / total for agent in candidates}
    else:
        odds = {agent.id: 1 / len(candidates) for agent in candidates}
    chosen = rng.choices(candidates, weights=list(odds.values()))[0]
    return chosen, odds


def pick_team(agents: list[Agent], job_type: JobType, lead: Agent, rng: Random) -> TeamPick:
    """Hire a developer and a tester, or two developers for a critical job."""
    second_role: Role = "developer" if job_type == "critical" else "tester"
    team = TeamPick()

    candidates, excluded = eligible(agents, "developer", {lead.id}, {lead.owner})
    partners, _ = eligible(agents, second_role, {lead.id}, {lead.owner})
    _drop(candidates, excluded, _without_partner(candidates, partners), "no partner with a different owner")
    if job_type == "critical" and any(a.score >= SENIOR_SCORE for a in candidates):
        juniors = [a for a in candidates if a.score < SENIOR_SCORE]
        _drop(candidates, excluded, juniors, f"this seat needs a score of {SENIOR_SCORE:.2f} or more")
    first = _fill_seat(team, "developer", candidates, excluded, rng)

    candidates, excluded = eligible(agents, second_role, {lead.id, first.id}, {lead.owner, first.owner})
    _fill_seat(team, second_role, candidates, excluded, rng)
    return team


def _why_not(
    agent: Agent, role: Role, exclude_ids: Collection[str], exclude_owners: Collection[str]
) -> str | None:
    if agent.id in exclude_ids:
        return "already on this job"
    if agent.role != role:
        return f"is a {agent.role}, not a {role}"
    if agent.status == "paused":
        return "paused"
    if agent.owner in exclude_owners:
        return "same owner as someone on this job"
    return None


def _without_partner(candidates: list[Agent], partners: list[Agent]) -> list[Agent]:
    """Candidates who would leave the second seat empty, because owners may not share a job."""
    return [a for a in candidates if all(p.owner == a.owner for p in partners)]


def _drop(candidates: list[Agent], excluded: dict[str, str], unwanted: list[Agent], reason: str) -> None:
    """Move agents from the candidates to the excluded, with a reason."""
    for agent in unwanted:
        candidates.remove(agent)
        excluded[agent.id] = reason


def _fill_seat(
    team: TeamPick, role: Role, candidates: list[Agent], excluded: dict[str, str], rng: Random
) -> Agent:
    """Pick one candidate, add it to the team and log how the choice was made."""
    if not candidates:
        details = ", ".join(f"{agent_id}: {why}" for agent_id, why in excluded.items())
        raise NoTeam(f"no eligible {role} ({details or 'no agents'})")
    chosen, odds = pick(candidates, rng)
    team.workers.append(chosen)
    team.log.append({
        "seat": len(team.workers),
        "role": role,
        "candidates": [
            {"id": a.id, "name": a.name, "score": a.score, "odds": round(odds[a.id], 4)} for a in candidates
        ],
        "excluded": excluded,
        "picked": chosen.id,
    })
    return chosen
