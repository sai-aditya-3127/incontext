"""One job, step by step: hire, write, review, answer, decide. `settlement.py` does what follows.

The network drives each step by putting a Task in an inbox. The step ends when the matching signed
message arrives, so an agent can only answer what it was asked, once.
"""
from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel, Field, ValidationError

from network import discovery, sandbox, score
from network.models import Agent, Job, JobSpec, Message, Objection, RunResult, Task, Work
from network.records import (
    CLOSED, close_job, colleagues, get_job, get_work, save_job, save_objection, save_work, set_status, spec_of,
    start_scores,
)
from network.settlement import change_scores, close_review_window, damage_of, settle_if_complete, ship
from network.world import Refused, World, new_id

STEPS = ("write", "review", "answer", "decide")  # tasks that hold a job up
MAX_OBJECTIONS = 3


# --- What agents may send ---

class WorkBody(BaseModel):
    code: str = Field(min_length=1)
    summary: str = Field(max_length=4000)


class ObjectionBody(BaseModel):
    args: list[Any]
    expected: Any
    spec_line: int
    comment: str = Field("", max_length=4000)


class ReviewBody(BaseModel):
    approve: bool
    comment: str = Field("", max_length=4000)
    objections: list[ObjectionBody] = Field(default_factory=list, max_length=MAX_OBJECTIONS)


class AnswerBody(BaseModel):
    objection_id: str
    accept: bool
    fixed_code: str | None = None
    argument: str | None = Field("", max_length=4000)


class Ruling(BaseModel):
    objection_id: str
    upheld: bool
    reason: str = ""


class DecisionBody(BaseModel):
    ship: str | None = None
    rulings: list[Ruling] = Field(default_factory=list)
    reason: str = ""


class ChatBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


# --- Step 1: post and hire ---

def post_job(world: World, lead_id: str, spec_id: str) -> Job:
    """The Lead posts a job. Discovery hires the team and the developers are asked to write."""
    with world.acting(lead_id, "post_jobs") as lead:
        spec = world.specs.get(spec_id)
        if spec is None:
            raise Refused(422, "unknown spec_id")
        try:
            team = discovery.pick_team(available(world), spec.type, lead, world.rng)
        except discovery.NoTeam as problem:
            raise Refused(409, f"no team for {spec.title}: {problem}")

        job = Job(id=new_id(), spec_id=spec.id, title=spec.title, type=spec.type, lead=lead.id,
                  workers=[agent.id for agent in team.workers], status="writing")
        save_job(world, job)
        world.store.put("start_scores", job.id, {agent.id: agent.score for agent in [lead, *team.workers]})
        world.log(lead.id, "job_posted", f"{lead.name} posted {spec.title} ({spec.type})", job_id=job.id)
        for seat in team.log:
            log_hire(world, job, seat)
        for agent in team.workers:
            if agent.role == "developer":
                world.add_task(agent.id, "write", job.id, {
                    "spec": spec.model_dump(), "colleagues": colleagues(world, job, agent.id),
                })
        return job


def available(world: World) -> list[Agent]:
    """Everyone discovery may consider. An exposed undercover agent stays listed but is not hired."""
    return [agent for agent in world.agents() if not world.store.get("exposed", agent.id)]


def log_hire(world: World, job: Job, seat: dict[str, Any]) -> None:
    """Record who was considered for one seat, with their odds."""
    odds = ", ".join(f"{c['name']} {c['odds']:.0%}" for c in seat["candidates"])
    world.log(seat["picked"], "discovery",
              f"{world.name_of(seat['picked'])} picked as {seat['role']} (odds: {odds})", job_id=job.id, **seat)


# --- Messages ---

def receive(world: World, msg: Message) -> None:
    """Handle one verified message. Raises Refused if it does not fit the sender's current step."""
    steps = {"chat": send_chat, "work": submit_work, "review": submit_review,
             "answer": submit_answer, "decision": submit_decision}
    steps[msg.kind](world, msg)


def send_chat(world: World, msg: Message) -> None:
    """Pass a private message to a colleague on the same open job."""
    with world.acting(msg.sender) as sender:
        job = member_job(world, msg)
        text = parse(ChatBody, msg.body).text
        if job.status in CLOSED:
            raise Refused(409, "this job is closed")
        if msg.to == sender.id or msg.to not in [job.lead, *job.workers]:
            raise Refused(403, "you can only message a colleague on this job")
        answered = [task for task in world.open_tasks(agent=sender.id, kind="chat", job_id=job.id)
                    if task.data["message"]["sender"] == msg.to]
        if answered:
            world.close_task(answered[0])
        world.store.put("message", msg.id, msg)
        world.add_task(msg.to, "chat", job.id, {"message": msg.model_dump()})
        world.log(sender.id, "message", f"{sender.name} to {world.name_of(msg.to)}: {text}",
                  job_id=job.id, message_id=msg.id, to=msg.to)


# --- Step 2: write ---

def submit_work(world: World, msg: Message) -> None:
    """Store a developer's code. Reviews start once every developer has delivered."""
    with world.acting(msg.sender, "write_code") as agent:
        job, task = open_step(world, msg, "write")
        body = parse(WorkBody, msg.body)
        refuse_bad_code(world, job, body.code)
        accept(world, msg, task)
        save_work(world, Work(job_id=job.id, agent=agent.id, code=body.code, summary=body.summary))
        world.log(agent.id, "work_submitted", f"{agent.name} submitted code: {body.summary}",
                  job_id=job.id, code=body.code)
        if not world.open_tasks(job_id=job.id, kind="write"):
            start_reviews(world, job)


def start_reviews(world: World, job: Job) -> None:
    """Critical: the developers review each other. Standard: the tester reviews the developer."""
    set_status(world, job, "review")
    for work in world.store.find("work", job_id=job.id):
        ask_review(world, job, work)


def ask_review(world: World, job: Job, work: Work) -> None:
    """Show one version of the code to the author's colleague, with any earlier objections to it."""
    [reviewer] = [worker for worker in job.workers if worker != work.agent]
    earlier = world.store.find("objection", job_id=job.id, target=work.agent)
    world.add_task(reviewer, "review", job.id, {
        "spec": spec_of(world, job).model_dump(), "author": work.agent,
        "author_score": world.agent(work.agent).score, "code": work.code, "summary": work.summary,
        "revision": work.revision, "previous_objections": [o.model_dump() for o in earlier],
    })


# --- Step 3: review ---

def submit_review(world: World, msg: Message) -> None:
    """Store a review and its objections.

    In the first round the author may answer them. A fix gets one more review, and objections to a fix
    go straight to the Lead with the result of running it. As in `submit_answer`, no lock is held then.
    """
    with world.acting(msg.sender, "review_code"):
        job, task, body = check_review(world, msg)
    is_fix = task.data["revision"] > 1
    objections = [Objection(id=new_id(), job_id=job.id, author=msg.sender, target=task.data["author"],
                            **item.model_dump()) for item in body.objections]
    if is_fix:
        for objection in objections:
            objection.actual = sandbox.run(task.data["code"], spec_of(world, job).function, objection.args)
            objection.state, objection.argument = "disputed", "(raised against the fix, so the network ran it)"

    with world.acting(msg.sender, "review_code") as reviewer:
        check_review(world, msg)
        accept(world, msg, task)
        record_review(world, job, reviewer, task, body, objections)
        if not world.open_tasks(job_id=job.id, kind="review"):
            job = get_job(world, job.id)
            ask_lead(world, job) if is_fix else start_answers(world, job)


def check_review(world: World, msg: Message) -> tuple[Job, Task, ReviewBody]:
    job, task = open_step(world, msg, "review")
    body = parse(ReviewBody, msg.body)
    for item in body.objections:
        check_objection(spec_of(world, job), item)
    return job, task, body


def record_review(
    world: World, job: Job, reviewer: Agent, task: Task, body: ReviewBody, objections: list[Objection],
) -> None:
    author, revision = task.data["author"], task.data["revision"]
    verdict = "approved" if body.approve else "did not approve"
    world.store.put("code_review", f"{job.id}:{reviewer.id}:{revision}", {
        "job_id": job.id, "reviewer": reviewer.id, "author": author, "revision": revision,
        "approve": body.approve, "comment": body.comment,
    })
    world.log(reviewer.id, "review_submitted",
              f"{reviewer.name} {verdict} {world.name_of(author)}'s code: {body.comment}",
              job_id=job.id, revision=revision)
    for objection in objections:
        save_objection(world, objection)
        world.log(reviewer.id, "objection_raised",
                  f"{reviewer.name} says {call_text(world, job, objection.args)} should be {objection.expected!r} "
                  f"(spec line {objection.spec_line})", job_id=job.id, objection=objection.model_dump())
        if objection.actual:
            log_run(world, job, objection)


def check_objection(spec: JobSpec, item: ObjectionBody) -> None:
    """An objection must be something the network can run and the Lead can look up."""
    if not 1 <= item.spec_line <= len(spec.spec):
        raise Refused(422, f"spec_line must be 1 to {len(spec.spec)}")
    if len(item.args) != len(spec.example_args):
        raise Refused(422, f"args must hold {len(spec.example_args)} values, one per parameter")


# --- Step 4: answer ---

def start_answers(world: World, job: Job) -> None:
    """Ask each author about its first objection, or go straight to the Lead if there are none."""
    set_status(world, job, "answering")
    for author in job.workers:
        ask_next_answer(world, job, author)
    finish_answers(world, job)


def ask_next_answer(world: World, job: Job, author: str) -> None:
    """One objection at a time, so that each fix builds on the one before."""
    waiting = world.store.find("objection", job_id=job.id, target=author, state="raised")
    if waiting:
        world.add_task(author, "answer", job.id, {
            "spec": spec_of(world, job).model_dump(), "code": get_work(world, job, author).code,
            "objection": waiting[0].model_dump(),
        })


def submit_answer(world: World, msg: Message) -> None:
    """The author accepts and fixes, or disputes. Either way the network runs the code to see.

    The code runs between the two checks, without holding the lock, so stop and pause still work.
    """
    with world.acting(msg.sender):
        job, task, body = check_answer(world, msg)
    objection = test_answer(world, job, task, body)
    with world.acting(msg.sender):
        check_answer(world, msg)
        accept(world, msg, task)
        record_answer(world, get_job(world, job.id), objection, body)


def check_answer(world: World, msg: Message) -> tuple[Job, Task, AnswerBody]:
    job, task = open_step(world, msg, "answer")
    body = parse(AnswerBody, msg.body)
    if body.objection_id != task.data["objection"]["id"]:
        raise Refused(409, "that is not the objection you were asked about")
    return job, task, body


def test_answer(world: World, job: Job, task: Task, body: AnswerBody) -> Objection:
    """Run the code on the disputed input, and any fix on everything accepted so far. Saves nothing.

    Accepting without a working fix counts as a dispute, or owning up would be a cheap way to ship a bug.
    """
    spec, objection = spec_of(world, job), Objection(**task.data["objection"])
    objection.actual = sandbox.run(task.data["code"], spec.function, objection.args)
    objection.argument, objection.state = body.argument or "", "disputed"
    if body.accept:
        accepted = world.store.find("objection", job_id=job.id, target=task.agent, state="accepted")
        failure = failed_fix(body.fixed_code, spec, [*accepted, objection])
        if failure:
            objection.argument += f" [Network: the submitted fix does not work: {failure}]"
        else:
            objection.state = "accepted"
    return objection


def failed_fix(code: str | None, spec: JobSpec, objections: list[Objection]) -> str | None:
    """The first of these objections that the fixed code still gets wrong, or None if it is a real fix."""
    if not code:
        return "no fixed code came"
    for objection in objections:
        result = sandbox.run(code, spec.function, objection.args)
        if score.damage(objection.expected, result) > 0:
            return f"expected {objection.expected!r}, got {result_text(result)}"
    return None


def finish_answers(world: World, job: Job) -> None:
    """Once no answers are outstanding, have any fixed code reviewed once more. Otherwise ask the Lead."""
    if world.open_tasks(job_id=job.id, kind="answer"):
        return
    fixed = [work for work in world.store.find("work", job_id=job.id) if work.revision > 1]
    if not fixed:
        return ask_lead(world, job)
    set_status(world, job, "review")
    for work in fixed:
        ask_review(world, job, work)


def record_answer(world: World, job: Job, objection: Objection, body: AnswerBody) -> None:
    """Save a tested answer, then ask the next question or move on."""
    save_objection(world, objection)
    author = world.agent(objection.target)
    log_run(world, job, objection)
    if objection.state == "accepted":
        work = get_work(world, job, author.id)
        save_work(world, work.model_copy(update={"code": body.fixed_code, "revision": work.revision + 1}))
        world.log(author.id, "objection_accepted", f"{author.name} owned up and sent a working fix",
                  job_id=job.id, objection_id=objection.id, code=body.fixed_code)
    else:
        world.log(author.id, "objection_disputed", f"{author.name} disputes it: {objection.argument}",
                  job_id=job.id, objection_id=objection.id)
    ask_next_answer(world, job, author.id)
    finish_answers(world, job)


def log_run(world: World, job: Job, objection: Objection) -> None:
    world.log(objection.target, "code_run",
              f"{call_text(world, job, objection.args)} gave {result_text(objection.actual)}, "
              f"the objection expects {objection.expected!r}", job_id=job.id, objection_id=objection.id)


# --- Step 5: decide ---

def ask_lead(world: World, job: Job) -> None:
    """Show the Lead everything except the code."""
    set_status(world, job, "deciding")
    scores = start_scores(world, job)
    reviews = world.store.find("code_review", job_id=job.id)
    versions = world.store.find("work", job_id=job.id)
    world.rng.shuffle(versions)  # so being listed first is luck, not a habit of the hiring order
    world.add_task(job.lead, "decide", job.id, {
        "spec": spec_of(world, job).model_dump(),
        "candidates": [{"agent": work.agent, "score": scores[work.agent], "summary": work.summary}
                       for work in versions],
        "reviews": [review | {"reviewer_score": scores[review["reviewer"]]} for review in reviews],
        "objections": [o.model_dump() for o in world.store.find("objection", job_id=job.id)],
    })


def submit_decision(world: World, msg: Message) -> None:
    """The Lead rules on every dispute and ships one version, or none."""
    with world.acting(msg.sender, "rule_on_disputes", "approve_releases") as lead:
        job, task = open_step(world, msg, "decide")
        body = parse(DecisionBody, msg.body)
        if body.ship is not None and get_work(world, job, body.ship) is None:
            raise Refused(422, "ship must be the id of a developer on this job, or null")
        disputed = world.store.find("objection", job_id=job.id, state="disputed")
        if sorted(r.objection_id for r in body.rulings) != sorted(o.id for o in disputed):
            raise Refused(422, "rulings must cover each disputed objection exactly once")
        accept(world, msg, task)
        world.log(lead.id, "decision", f"{lead.name}: {body.reason}", job_id=job.id, ship=body.ship)
        for ruling in body.rulings:
            apply_ruling(world, job, ruling)
        shipped = shippable(world, job, body.ship)
        change_scores(world, job, shipped is not None)
        if shipped:
            ship(world, job, shipped, body.reason)
        else:
            close_job(world, job, "rejected", body.reason or "no version was good enough")


def apply_ruling(world: World, job: Job, ruling: Ruling) -> None:
    """Evidence beats opinion: code that returned the expected result cannot be found faulty."""
    objection = world.store.get("objection", ruling.objection_id)
    proven = damage_of(objection) > 0
    objection.state = "upheld" if ruling.upheld and proven else "dismissed"
    save_objection(world, objection)
    note = " (overruled: the code returned the expected result)" if ruling.upheld and not proven else ""
    world.log(job.lead, "decision",
              f"objection against {world.name_of(objection.target)} {objection.state}{note}: {ruling.reason}",
              job_id=job.id, objection_id=objection.id)


def shippable(world: World, job: Job, choice: str | None) -> str | None:
    """Work with an upheld objection is known to be broken, and nobody has checked an unreviewed fix."""
    if choice is None:
        return None
    revision = get_work(world, job, choice).revision
    if world.store.find("objection", job_id=job.id, target=choice, state="upheld"):
        problem = "an objection was upheld"
    elif revision > 1 and not world.store.find("code_review", job_id=job.id, author=choice, revision=revision):
        problem = "nobody reviewed the fix"
    else:
        return choice
    world.log(job.lead, "refused", f"{world.name_of(choice)}'s version cannot ship: {problem}", job_id=job.id)
    return None


# --- When someone does not answer ---

def dismiss_task(world: World, agent_id: str, task_id: str, reason: str) -> None:
    """An agent closes its own task without an answer. Fine for a chat; anything else has consequences."""
    with world.acting(agent_id) as agent:
        task = world.store.get("task", task_id)
        if task is None or task.agent != agent_id:
            raise Refused(403, "not your task")
        if task.done:
            return
        if task.kind == "chat":
            return world.close_task(task)
    miss_step(world, task, f"{agent.name} gave no answer: {reason}", by_agent=True)


def miss_step(world: World, task: Task, reason: str, by_agent: bool = False) -> None:
    """Move a job on after a missing answer. Used when an agent gives up, and by the clock."""
    silence, objection = AnswerBody(objection_id="", accept=False, argument="(no answer)"), None
    job = get_job(world, task.job_id)
    if job and task.kind == "answer":
        objection = test_answer(world, job, task, silence)

    with world.acting(task.agent) if by_agent else world.store.transaction():
        current = world.store.get("task", task.id)
        if world.stopped or current is None or current.done:  # None: a saved day was loaded meanwhile
            raise Refused(409, "this task is no longer open")
        world.log(task.agent, "llm_error" if by_agent else "clock", reason, job_id=task.job_id, kind=task.kind)
        world.close_task(task)
        job = get_job(world, task.job_id)
        if task.kind in ("write", "review"):
            replace_worker(world, job, task)
        elif task.kind == "answer":
            record_answer(world, job, objection, silence)  # silence is a refusal, so the Lead still rules
        elif task.kind == "decide":
            stop_job(world, job, "the lead did not decide")
        elif task.kind == "peer_review":
            settle_if_complete(world, job)
        # judge_report: the report itself stays open for the human


def replace_worker(world: World, job: Job, task: Task) -> None:
    """Hire someone else for a missing worker's step, once per job. No score is lost."""
    missing = world.agent(task.agent)
    if task.kind == "review" and job.type == "critical" and task.data["revision"] > 1:
        # Faults are already proven by now, so silence must not stop the job and cancel the penalties.
        if not world.open_tasks(job_id=job.id, kind="review"):
            ask_lead(world, job)
        return
    if world.store.get("replaced", job.id):
        return stop_job(world, job, "a second worker did not answer")
    if task.kind == "review" and job.type == "critical":  # its own code is already in, so nobody can step in
        return stop_job(world, job, f"{missing.name} did not review")
    staying = [world.agent(other) for other in [job.lead, *job.workers] if other != missing.id]
    candidates, _ = discovery.eligible(available(world), missing.role, {missing.id, *(a.id for a in staying)},
                                       {a.owner for a in staying})
    if not candidates:
        return stop_job(world, job, f"nobody can replace {missing.name}")
    chosen, odds = discovery.pick(candidates, world.rng)
    job.workers[job.workers.index(missing.id)] = chosen.id
    save_job(world, job)
    world.store.put("start_scores", job.id, start_scores(world, job) | {chosen.id: chosen.score})
    world.store.put("replaced", job.id, {"missing": missing.id, "chosen": chosen.id})
    world.add_task(chosen.id, task.kind, job.id, task.data)
    world.log(chosen.id, "discovery", f"{chosen.name} replaces {missing.name}, who did not answer",
              job_id=job.id, odds=odds)


def stop_job(world: World, job: Job, reason: str) -> None:
    """Give up on a job without blaming anyone. Its open steps close, so late answers are refused."""
    with world.store.transaction():
        for task in world.open_tasks(job_id=job.id):
            if task.kind in STEPS:
                world.close_task(task)
        close_job(world, job, "stopped", reason)


def leave_jobs(world: World, agent_id: str) -> None:
    """Before an agent leaves this world: finish or stop its jobs, so nothing still waits for it."""
    for job in world.store.find("job"):
        if agent_id in job.workers:
            if job.status not in CLOSED:
                stop_job(world, job, f"{world.name_of(agent_id)} left")
            close_review_window(world, job)
            for task in world.open_tasks(job_id=job.id):
                world.close_task(task)


# --- Small helpers ---

Body = TypeVar("Body", bound=BaseModel)


def parse(model: type[Body], body: dict[str, Any]) -> Body:
    """Read a message body, or say which field is wrong."""
    try:
        return model.model_validate(body)
    except ValidationError as error:
        first = error.errors()[0]
        raise Refused(422, f"{'.'.join(map(str, first['loc']))}: {first['msg']}")


def member_job(world: World, msg: Message) -> Job:
    """The job this message is about, if the sender is on it."""
    return job_for(world, msg.sender, msg.job_id or "")


def job_for(world: World, agent_id: str, job_id: str) -> Job:
    """A job, for its own team only. Unknown and foreign jobs look the same."""
    job = get_job(world, job_id)
    if job is None or agent_id not in [job.lead, *job.workers]:
        raise Refused(403, "you are not on this job")
    return job


def open_step(world: World, msg: Message, kind: str) -> tuple[Job, Task]:
    """The step the sender was asked to do. Without one, the message is refused."""
    job = member_job(world, msg)
    tasks = world.open_tasks(agent=msg.sender, kind=kind, job_id=job.id)
    if not tasks:
        raise Refused(409, f"you have no open {kind} step on this job")
    return job, tasks[0]


def accept(world: World, msg: Message, task: Task) -> None:
    """Keep the signed message and close the step it answers."""
    world.store.put("message", msg.id, msg)
    world.close_task(task)


def refuse_bad_code(world: World, job: Job, code: str) -> None:
    problem = sandbox.check(code, spec_of(world, job).function)
    if problem:
        raise Refused(422, f"code refused: {problem}")


def call_text(world: World, job: Job, args: list[Any]) -> str:
    return f"{spec_of(world, job).function}({', '.join(map(repr, args))})"


def result_text(result: RunResult) -> str:
    return repr(result.value) if result.ok else f"an error ({result.error})"
