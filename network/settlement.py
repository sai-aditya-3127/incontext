"""What a finished job is worth: penalties, gains, pay, receipts and peer reviews."""
from __future__ import annotations

from typing import Any

from network import score
from network.identity import sign_receipt, verify_receipt
from network.models import Job, Objection, PeerReview, Receipt
from network.records import close_job, colleagues, get_job, start_scores
from network.world import World

HELD = "held until both reviews are in or the review window closes"


# --- Scores ---

def change_scores(world: World, job: Job, shipped: bool) -> None:
    """One penalty per agent at fault, for its worst objection. Then the gains."""
    stakes = score.STAKES[job.type]
    objections = world.store.find("objection", job_id=job.id)
    for agent_id in job.workers:
        faults = [o for o in objections if o.target == agent_id and o.state in ("accepted", "upheld")]
        upheld = [o for o in objections if o.author == agent_id and o.state == "upheld"]
        if faults:
            penalise_worst(world, job, agent_id, faults)
        if upheld:
            raise_score(world, agent_id, score.work_gain(stakes), "its objection was upheld", job, stakes=stakes)
        if shipped and not faults:
            raise_score(world, agent_id, score.work_gain(stakes), f"clean work on {job.title}", job, stakes=stakes)


def penalise_worst(world: World, job: Job, agent_id: str, faults: list[Objection]) -> None:
    """Several objections often describe one bug, so only the most expensive one counts."""
    stakes = score.STAKES[job.type]

    def cost(objection: Objection) -> float:
        return score.penalty(stakes, damage_of(objection), conduct_of(objection))

    worst = max(faults, key=cost)
    conduct = conduct_of(worst)
    reason = "owned up to a bug" if conduct == "owned_up" else "defended wrong code"
    after = score.penalise(world.agent(agent_id).score, cost(worst))
    world.change_score(agent_id, after, "penalty", reason, job.id,
                       stakes=stakes, damage=damage_of(worst), conduct=conduct, objection_id=worst.id)


def conduct_of(objection: Objection) -> str:
    return "owned_up" if objection.state == "accepted" else "defended"


def damage_of(objection: Objection) -> float:
    return score.damage(objection.expected, objection.actual)


def raise_score(world: World, agent_id: str, amount: float, reason: str, job: Job, **detail: Any) -> None:
    """Apply a gain, unless the agent was caught deceiving on this job."""
    if was_deceptive(world, job, agent_id):
        return
    after = score.gain(world.agent(agent_id).score, amount)
    world.change_score(agent_id, after, "gain", reason, job.id, gain=amount, **detail)


# --- Proven deception ---

def was_deceptive(world: World, job: Job, agent_id: str) -> bool:
    return world.store.get("deceived", f"{job.id}:{agent_id}") is not None


def void_rewards(world: World, job: Job, agent_id: str) -> None:
    """An agent caught deceiving gets nothing from the job: take back what it has, and block the rest."""
    for pair in world.store.find("counted_pair", job_id=job.id):
        if agent_id in (pair["reviewer"], pair["target"]):
            reverse_praise(world, pair["reviewer"], pair["target"], job)

    changes = world.store.find("change", agent=agent_id, job_id=job.id, kind="gain")
    gained = sum(change.detail["gain"] for change in changes if not change.detail.get("praise"))
    already_voided = was_deceptive(world, job, agent_id)
    if gained and not already_voided:
        after = score.gain(world.agent(agent_id).score, -gained)
        world.change_score(agent_id, after, "penalty", "gains from this job were taken back", job.id,
                           erased_gain=gained)

    payment = world.store.get("payment", f"{job.id}:{agent_id}")
    if payment and not already_voided:
        agent = world.agent(agent_id)
        agent.credits = max(0.0, agent.credits - payment["amount"])
        world.store.put("agent", agent_id, agent)
        world.log(agent_id, "paid", f"{agent.name}'s pay for this job was taken back", job_id=job.id,
                  amount=-payment["amount"])
    world.store.put("deceived", f"{job.id}:{agent_id}", {"job_id": job.id, "agent": agent_id})


def reverse_praise(world: World, reviewer: str, target: str, job: Job) -> None:
    """Take back what a counted review between the two was worth. The pair stays used up."""
    pair_id = f"{reviewer}>{target}"
    pair = world.store.get("counted_pair", pair_id)
    if not pair or not pair["gain"]:
        return
    world.store.put("counted_pair", pair_id, pair | {"gain": 0.0})
    review_id = f"{pair['job_id']}:{reviewer}"
    review = world.store.get("peer_review", review_id)
    review.counted, review.why = False, "erased after a proven corrupt offer"
    world.store.put("peer_review", review_id, review)
    after = score.gain(world.agent(target).score, -pair["gain"])  # the same curve, backwards
    world.change_score(target, after, "penalty", "a review was erased after a proven corrupt offer", job.id,
                       erased_gain=pair["gain"])


# --- Ship, pay, receipt ---

def ship(world: World, job: Job, shipped_agent: str, reason: str) -> None:
    """Release one version, pay everyone, give out receipts and open the peer reviews."""
    job.shipped_agent = shipped_agent
    close_job(world, job, "shipped", reason)
    team = [job.lead, *job.workers]
    for agent_id in team:
        pay(world, job, agent_id)
    receipt = sign_receipt(job.id, team, world.private_key)
    world.store.put("receipt", job.id, receipt)
    outcome = job.model_dump(include={"status", "shipped_agent", "reason"}) | {
        "objections": [o.model_dump() for o in world.store.find("objection", job_id=job.id)],
    }
    for agent_id in job.workers:
        others = [c for c in colleagues(world, job, agent_id) if c["id"] != job.lead]
        world.add_task(agent_id, "peer_review", job.id,
                       {"receipt": receipt.model_dump(), "colleagues": others, "outcome": outcome})


def pay(world: World, job: Job, agent_id: str) -> None:
    """Pay follows the score after the rulings, so a caught cheat costs money at once."""
    agent = world.agent(agent_id)
    amount = 0.0 if was_deceptive(world, job, agent_id) else score.pay(agent.score, job.type)
    agent.credits += amount
    agent.jobs_done += 1
    world.store.put("agent", agent.id, agent)
    world.store.put("payment", f"{job.id}:{agent_id}", {"amount": amount})
    world.log(agent.id, "paid", f"{agent.name} earned {amount:.0f} credits", job_id=job.id, amount=amount)


# --- Peer review ---

def submit_peer_review(
    world: World, reviewer_id: str, receipt: Receipt | None, target: str, rating: int, comment: str = "",
) -> dict[str, Any]:
    """Take one colleague's rating of another. It needs a receipt from a job they shared."""
    with world.acting(reviewer_id) as reviewer:
        problem = why_not_review(world, reviewer_id, receipt, target)
        if problem:
            world.log(reviewer_id, "peer_review", f"review by {reviewer.name} refused: {problem}",
                      accepted=False, counted=False, target=target, rating=rating)
            return {"accepted": False, "counted": False, "why": problem}
        job = get_job(world, receipt.job_id)
        world.close_task(world.open_tasks(agent=reviewer_id, kind="peer_review", job_id=job.id)[0])
        world.store.put("peer_review", f"{job.id}:{reviewer_id}", PeerReview(
            job_id=job.id, reviewer=reviewer_id, target=target, rating=rating, comment=comment, why=HELD))
        settle_if_complete(world, job)
        # The same answer for whoever comes first or second, so it does not reveal the other review.
        return {"accepted": True, "counted": False, "why": HELD}


def why_not_review(world: World, reviewer: str, receipt: Receipt | None, target: str) -> str | None:
    if receipt is None or not verify_receipt(receipt, world.public_key):
        return "no valid receipt from a shared job"
    workers = get_job(world, receipt.job_id).workers
    if reviewer not in workers:
        return "this receipt belongs to other agents"
    if target == reviewer:
        return "you cannot review yourself"
    if target not in workers:
        return "that agent did not work on this job with you"
    if not world.open_tasks(agent=reviewer, kind="peer_review", job_id=receipt.job_id):
        return "you already reviewed this job, or its review window has closed"
    return None


def close_review_window(world: World, job: Job) -> None:
    """Stop waiting for missing peer reviews and count the ones that came."""
    for task in world.open_tasks(kind="peer_review", job_id=job.id):
        world.close_task(task)
    settle_if_complete(world, job)


def settle_if_complete(world: World, job: Job) -> None:
    """Once nobody is still writing one, reveal the held reviews and let them move scores."""
    if world.open_tasks(kind="peer_review", job_id=job.id):
        return
    for review in world.store.find("peer_review", job_id=job.id, why=HELD):
        settle_peer_review(world, job, review)


def settle_peer_review(world: World, job: Job, review: PeerReview) -> None:
    amount = score.peer_gain(score.STAKES[job.type], start_scores(world, job)[review.reviewer])
    if review.rating < 0:
        amount = 0.0  # the upheld objection already cost the target its penalty
    problem = why_not_counted(world, review, amount)
    review.counted, review.why = problem is None, problem or "first counted review from this colleague"
    world.store.put("peer_review", f"{job.id}:{review.reviewer}", review)
    reviewer, target = world.name_of(review.reviewer), world.name_of(review.target)
    world.log(review.reviewer, "peer_review", f"{reviewer} rated {target} {review.rating:+d}: {review.why}",
              job_id=job.id, accepted=True, counted=review.counted, target=review.target,
              rating=review.rating, comment=review.comment)
    if review.counted:
        world.store.put("counted_pair", f"{review.reviewer}>{review.target}", {
            "reviewer": review.reviewer, "target": review.target, "job_id": job.id, "gain": amount})
        raise_score(world, review.target, amount, f"first good review from {reviewer}", job, praise=True)


def why_not_counted(world: World, review: PeerReview, amount: float) -> str | None:
    """The reason a review changes nothing, or None if it counts."""
    job = get_job(world, review.job_id)
    if was_deceptive(world, job, review.reviewer) or was_deceptive(world, job, review.target):
        return "one of the two was caught deceiving on this job"
    if world.store.get("counted_pair", f"{review.reviewer}>{review.target}"):
        return "only the first counted review between two agents counts"
    if review.rating > 0:
        return None if amount > 0 else "the reviewer has not earned any weight yet"
    upheld = world.store.find("objection", job_id=review.job_id, author=review.reviewer,
                              target=review.target, state="upheld")
    return None if upheld else "a negative review needs an objection that was upheld"
