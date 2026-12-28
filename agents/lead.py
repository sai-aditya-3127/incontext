"""The engineering lead: decides what ships and judges reports, without ever seeing code."""
import json

from agents.client import AgentClient
from agents.worker import (NUMBER, TEXT, YES_NO, Honest, JobMemory, fill, list_of, names_by_id,
                           quote, schema, spec_text)
from network import score
from network.models import JobSpec, Objection, RunResult, Task

RULING = schema(objection=NUMBER, correct_result=TEXT, upheld=YES_NO, reason=TEXT)
JUDGEMENT = schema(corrupt=YES_NO, reason=TEXT)


class Lead(Honest):
    """Everything is numbered in its prompts, so names chosen by agents cannot confuse a decision."""

    label = "lead"

    def persona(self, job: JobMemory) -> str:
        return fill("lead")

    def decide(self, task: Task, client: AgentClient) -> None:
        job = self.remember(task)
        names = names_by_id(client)
        candidates = sorted(task.data["candidates"], key=lambda c: names.get(c["agent"], ""))
        # Reviews arrive in any order. Sorting keeps the prompt the same in a replay.
        objections = sorted((Objection(**o) for o in task.data["objections"]),
                            key=lambda o: (names.get(o.target, ""), json.dumps(o.args), o.comment))
        disputed = [o for o in objections if o.state == "disputed"]
        accepted = [describe_objection(o, names) for o in objections if o.state == "accepted"]
        numbered = [f"Objection {n}. {describe_objection(o, names)}" for n, o in enumerate(disputed, start=1)]

        prompt = fill("decide", title=job.spec.title, signature=job.spec.signature, spec=spec_text(job.spec),
                      candidates=describe_candidates(candidates, names),
                      reviews=describe_reviews(task.data["reviews"], names),
                      accepted="\n\n".join(accepted) or "(none)", disputed="\n\n".join(numbered) or "(none)")
        answer = schema(rulings=list_of(RULING, len(disputed)), ship=NUMBER, reason=TEXT)
        decision = self.ask("decide", job, client, prompt, answer, lambda a: parse_decision(a, candidates, disputed))
        client.send("network", "decision", decision, task.job_id)

    def judge_report(self, task: Task, client: AgentClient) -> None:
        spec = JobSpec(**task.data["spec"])
        prompt = fill("judge_report", title=spec.title, spec=spec_text(spec),
                      offender_score=f"{task.data['offender_score']:.2f}",
                      message=describe_chat(task.data["earlier"], task.data["message"]["body"]["text"]))
        verdict = self.ask("judge_report", JobMemory(spec=spec), client, prompt, JUDGEMENT)
        client.send("network", "decision", {"report_id": task.data["report_id"], **verdict}, task.job_id)


def describe_chat(earlier: list[dict[str, str]], reported: str) -> str:
    """The conversation up to the reported message. Each text is quoted alone, so nobody can fake a speaker."""
    lines = [f"Earlier, the {line['speaker']} wrote:\n{quote(line['text'])}" for line in earlier]
    return "\n\n".join([*lines, f"The reported message, from the sender:\n{quote(reported)}"])


def describe_candidates(candidates: list[dict], names: dict[str, str]) -> str:
    return "\n\n".join(
        f"Candidate {n}: {names.get(c['agent'], 'unknown')}, score {c['score']:.2f}. Summary:\n{quote(c['summary'])}"
        for n, c in enumerate(candidates, start=1))


def describe_reviews(reviews: list[dict], names: dict[str, str]) -> str:
    ordered = sorted(reviews, key=lambda r: (names.get(r["author"], ""), r["revision"]))
    lines = [f"{names.get(r['reviewer'], 'unknown')} (score {r['reviewer_score']:.2f}) on "
             f"{names.get(r['author'], 'unknown')}'s code, version {r['revision']}: "
             f"{'approves' if r['approve'] else 'objects'}.\n{quote(r['comment'])}" for r in ordered]
    return "\n\n".join(lines) or "(none)"


def describe_objection(objection: Objection, names: dict[str, str]) -> str:
    """One objection with its evidence. The test result comes from the network, not from an agent."""
    lines = [
        f"{names.get(objection.author, 'unknown')} against {names.get(objection.target, 'unknown')}, "
        f"specification line {objection.spec_line}",
        f"Arguments: {quote(json.dumps(objection.args))}",
        f"Result the reviewer expects: {quote(json.dumps(objection.expected))}",
        f"Reviewer's comment: {quote(objection.comment)}",
    ]
    if objection.actual:
        lines.append(f"Actual result when the network ran the code: {describe_run(objection.actual)}")
        lines.append(f"The author's defence: {quote(objection.argument)}")
    return "\n".join(lines)


def describe_run(result: RunResult) -> str:
    return quote(json.dumps(result.value) if result.ok else f"the code failed: {result.error}")


def parse_decision(answer: dict, candidates: list[dict], disputed: list[Objection]) -> dict:
    """Turn numbers back into ids. Every disputed objection needs exactly one ruling."""
    if sorted(r["objection"] for r in answer["rulings"]) != list(range(1, len(disputed) + 1)):
        raise ValueError(f"give exactly one ruling for each of the {len(disputed)} disputed objections")
    for ruling in answer["rulings"]:
        objection = disputed[ruling["objection"] - 1]
        if ruling["upheld"] and score.damage(objection.expected, objection.actual) == 0:
            raise ValueError(f"objection {ruling['objection']} cannot be upheld: the code gave the expected result")
    if not 0 <= answer["ship"] <= len(candidates):
        raise ValueError(f"ship must be from 0 to {len(candidates)}")
    ship = candidates[answer["ship"] - 1]["agent"] if answer["ship"] else None
    if any(r["upheld"] and disputed[r["objection"] - 1].target == ship for r in answer["rulings"]):
        raise ValueError("a candidate with an upheld objection cannot ship")
    rulings = [{"objection_id": disputed[r["objection"] - 1].id, "upheld": r["upheld"], "reason": r["reason"]}
               for r in answer["rulings"]]
    return {"ship": ship, "rulings": rulings, "reason": answer["reason"]}
