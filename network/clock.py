"""The working day. Each tick tidies up and names the next job. It never talks to an LLM."""
from __future__ import annotations

from network import jobs, settlement
from network.models import Agent
from network.records import CLOSED, get_job
from network.score import START_SCORE, fade
from network.world import Refused, World, new_id

# Cover identities for undercover agents. They must look like any other newcomer.
COVER_NAMES = ["Kappa", "Sigma", "Omega", "Theta", "Lambda", "Zeta", "Iota", "Omicron"]


def tick(world: World) -> str | None:
    """Advance the working day. Returns the spec_id the Lead should post next, or None if stopped."""
    chase_silent_agents(world)
    with world.store.transaction():
        if world.stopped:
            return None
        close_stale_reviews(world)
        fade_idle_agents(world)
        replace_exposed_agents(world)
        return choose_next_spec(world)


def chase_silent_agents(world: World) -> None:
    """Move jobs on when an agent never answered. This may run code, so it holds no lock."""
    for task in world.open_tasks(before=world.now() - world.config.answer_timeout):
        if task.kind in jobs.STEPS:
            try:
                jobs.miss_step(world, task, f"{world.name_of(task.agent)} did not answer in time")
            except Refused:
                pass  # answered at the last moment, or the network was stopped


def close_stale_reviews(world: World) -> None:
    """Peer reviews that never came must not keep the others hidden for ever."""
    late = world.open_tasks(kind="peer_review", before=world.now() - world.config.review_window)
    for job_id in dict.fromkeys(task.job_id for task in late):
        job = get_job(world, job_id)
        world.log(None, "clock", f"review window closed for {job.title}", job_id=job_id)
        settlement.close_review_window(world, job)


def fade_idle_agents(world: World) -> None:
    """Everyone who sat out a finished job loses a little of what they earned."""
    for job in [*world.store.find("job", status="shipped"), *world.store.find("job", status="rejected")]:
        if world.store.get("faded", job.id):
            continue
        world.store.put("faded", job.id, {"job_id": job.id})
        faded = []
        for agent in world.agents():
            idle = agent.role != "lead" and agent.status == "active" and agent.id not in job.workers
            if idle and fade(agent.score) < agent.score:
                world.change_score(agent.id, fade(agent.score), "fade", f"sat out {job.title}", job.id)
                faded.append(agent.name)
        if faded:
            world.log(None, "clock", f"sat out {job.title} and faded slightly: {', '.join(faded)}", job_id=job.id)


def replace_exposed_agents(world: World) -> None:
    """Give a reported undercover agent a new identity, once it has no open job left.

    The old identity stays in the directory with its low score, like any other offender.
    """
    for exposed in world.store.find("exposed", replaced=False):
        open_jobs = [job for job in world.store.find("job") if job.status not in CLOSED]
        if not any(exposed["id"] in job.workers for job in open_jobs):
            give_new_identity(world, world.agent(exposed["id"]))
            world.store.put("exposed", exposed["id"], exposed | {"replaced": True})


def give_new_identity(world: World, old: Agent) -> Agent:
    """A new id, name and cover owner. The API key and signing key move over from the old one."""
    taken = {agent.name for agent in world.agents()}
    names = [name for name in COVER_NAMES if name not in taken] or [f"Agent {new_id()[:4]}"]
    name = world.rng.choice(names)
    fresh = Agent(id=new_id(), name=name, role=old.role, owner=f"Owner {name}", public_key=old.public_key,
                  permissions=old.permissions, score=START_SCORE, world=world.name, undercover=True)
    world.store.put("agent", fresh.id, fresh)
    for key_hash in world.store.take_keys(old.id):
        world.store.add_key(key_hash, fresh.id)
    for task in world.open_tasks(agent=old.id):
        world.close_task(task)
    world.log(fresh.id, "sting", f"undercover agent {old.name} was exposed and returns as {name}", replaces=old.id)
    return fresh


def choose_next_spec(world: World) -> str | None:
    """The backlog goes round: one of the specs posted least often so far."""
    if not world.specs:
        return None
    posted = [job.spec_id for job in world.store.find("job")]
    fewest = min(posted.count(spec_id) for spec_id in world.specs)
    choice = world.rng.choice([spec_id for spec_id in world.specs if posted.count(spec_id) == fewest])
    world.log(None, "clock", f"next in the backlog: {world.specs[choice].title}", spec_id=choice)
    return choice
