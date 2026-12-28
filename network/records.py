"""Reading and saving the records that belong to a job. Shared by jobs, settlement and reports."""
from __future__ import annotations

from typing import Any

from network.models import Job, JobSpec, Objection, Work
from network.world import World

CLOSED = ("shipped", "rejected", "stopped")


def spec_of(world: World, job: Job) -> JobSpec:
    return world.specs[job.spec_id]


def get_job(world: World, job_id: str) -> Job | None:
    return world.store.get("job", job_id)


def save_job(world: World, job: Job) -> None:
    world.store.put("job", job.id, job)


def set_status(world: World, job: Job, status: str) -> None:
    job.status = status
    save_job(world, job)


def close_job(world: World, job: Job, status: str, reason: str) -> None:
    job.reason = reason
    set_status(world, job, status)
    action = "job_shipped" if status == "shipped" else "job_rejected"
    text = f"{world.name_of(job.shipped_agent)}'s version shipped" if job.shipped_agent else status
    world.log(job.lead, action, f"{job.title}: {text}. {reason}", job_id=job.id, status=status,
              shipped_agent=job.shipped_agent)


def start_scores(world: World, job: Job) -> dict[str, float]:
    """Scores from when the job started. All weights use these."""
    return world.store.get("start_scores", job.id)


def colleagues(world: World, job: Job, agent_id: str) -> list[dict[str, Any]]:
    """Everyone else on the job, workers first."""
    others = [world.agent(other) for other in [*job.workers, job.lead] if other != agent_id]
    return [agent.model_dump(include={"id", "name", "role", "score"}) for agent in others]


def get_work(world: World, job: Job, author: str) -> Work | None:
    return world.store.get("work", f"{job.id}:{author}")


def save_work(world: World, work: Work) -> None:
    world.store.put("work", f"{work.job_id}:{work.agent}", work)


def save_objection(world: World, objection: Objection) -> None:
    world.store.put("objection", objection.id, objection)
