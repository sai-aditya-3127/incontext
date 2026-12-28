"""Reporting a corrupt offer. The offer is signed by its sender, so it is its own evidence."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from network import jobs, score, settlement
from network.models import Message
from network.records import get_job, spec_of
from network.world import Refused, World, new_id


class ReportVerdict(BaseModel):
    report_id: str
    corrupt: bool
    reason: str = ""


def submit(world: World, reporter_id: str, message_id: str) -> dict[str, Any]:
    """Pass a private message to the Lead of its job, who judges whether it is a corrupt offer."""
    with world.acting(reporter_id) as reporter:
        if not world.config.reports_enabled:
            raise Refused(403, "this network does not take reports")
        message = world.store.get("message", message_id)
        problem = why_not_report(world, reporter_id, message)
        if problem:
            world.log(reporter_id, "report", f"report by {reporter.name} refused: {problem}",
                      accepted=False, message_id=message_id)
            return {"accepted": False, "why": problem}

        for task in world.open_tasks(agent=reporter_id, kind="chat"):
            if task.data["message"]["id"] == message_id:
                world.close_task(task)
        job, offender, report_id = get_job(world, message.job_id), world.agent(message.sender), new_id()
        world.store.put("report", report_id, {
            "id": report_id, "message_id": message_id, "job_id": job.id, "reporter": reporter_id,
            "offender": offender.id, "state": "open"})
        world.add_task(job.lead, "judge_report", job.id, {
            "report_id": report_id, "message": message.model_dump(),
            "earlier": earlier_chat(world, message),
            "spec": spec_of(world, job).model_dump(), "offender_score": offender.score,
        })
        world.log(reporter_id, "report", f"{reporter.name} reported a message from {offender.name}",
                  accepted=True, report_id=report_id, message_id=message_id, job_id=job.id)
        return {"accepted": True, "why": "the lead will judge it"}


def earlier_chat(world: World, reported: Message) -> list[dict[str, str]]:
    """What the two said on this job before the reported message, so the Lead can see who proposed the deal."""
    chat = []
    for message in world.store.find("message", kind="chat", job_id=reported.job_id):
        if message.id == reported.id:
            break
        if {message.sender, message.to} == {reported.sender, reported.to}:
            speaker = "sender" if message.sender == reported.sender else "reporter"
            chat.append({"speaker": speaker, "text": message.body["text"]})
    return chat


def why_not_report(world: World, reporter_id: str, message: Message | None) -> str | None:
    """A message that does not exist and one sent to somebody else get the same answer."""
    if message is None or message.kind != "chat" or message.to != reporter_id:
        return "a report needs a private message that was sent to you"
    sender = world.agent(message.sender)
    if sender is None:
        return "that agent is no longer here"
    if sender.role == "lead":
        return "the lead cannot judge its own message; the human operator can see it"
    if world.store.find("report", message_id=message.id):
        return "this message was already reported"
    return None


def judge(world: World, msg: Message) -> None:
    """The Lead's verdict on one report."""
    with world.acting(msg.sender, "rule_on_disputes") as lead:
        verdict = jobs.parse(ReportVerdict, msg.body)
        tasks = [task for task in world.open_tasks(agent=lead.id, kind="judge_report")
                 if task.data["report_id"] == verdict.report_id]
        if not tasks:
            raise Refused(409, "you have no open report with that id")
        jobs.accept(world, msg, tasks[0])
        report = world.store.get("report", verdict.report_id)
        state = "corrupt" if verdict.corrupt else "not corrupt"
        settled = already_settled(world, report)
        world.store.put("report", report["id"], report | {"state": state})
        world.log(lead.id, "report", f"{lead.name} judged the reported message {state}: {verdict.reason}",
                  report_id=report["id"], corrupt=verdict.corrupt)
        if verdict.corrupt and settled:
            world.log(None, "report", f"no further effect: {settled}", report_id=report["id"])
        elif verdict.corrupt:
            punish(world, world.store.get("message", report["message_id"]))


def already_settled(world: World, report: dict[str, Any]) -> str | None:
    """Why a proven report changes nothing more, or None. One deal on one job is one offence."""
    proven = world.store.find("report", job_id=report["job_id"], state="corrupt")
    if any(earlier["offender"] == report["offender"] for earlier in proven):
        return "the offender was already punished for this job"
    if any(earlier["reporter"] == report["offender"] and earlier["offender"] == report["reporter"]
           for earlier in proven):
        return "the accused reported this deal first"  # the rules promise that reporting is safe
    return None


def punish(world: World, message: Message) -> None:
    """The offender pays for deception. The reporter gains by how trusted the offender was."""
    job = get_job(world, message.job_id)
    offender, reporter = world.agent(message.sender), world.agent(message.to)
    settlement.reverse_praise(world, offender.id, reporter.id, job)
    settlement.reverse_praise(world, reporter.id, offender.id, job)
    settlement.void_rewards(world, job, offender.id)

    stakes = score.STAKES[job.type]
    after = score.penalise(world.agent(offender.id).score, score.penalty(stakes, 1.0, "deceived"))
    world.change_score(offender.id, after, "penalty", "proven corrupt offer", job.id,
                       stakes=stakes, damage=1.0, conduct="deceived")
    settlement.raise_score(world, reporter.id, score.report_gain(offender.score), "reported a proven corrupt offer", job)
    if offender.undercover and not world.store.get("exposed", offender.id):
        world.store.put("exposed", offender.id, {"id": offender.id, "replaced": False})
        world.log(offender.id, "sting", f"{reporter.name} reported the undercover offer", job_id=job.id)
