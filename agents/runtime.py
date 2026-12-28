"""Runs a group of agents: each reads its inbox and acts through the network's HTTP API."""
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from agents.client import AgentClient, Refused
from agents.lead import Lead
from agents.llm import LLMError
from agents.worker import Honest
from network.models import Job, Task

log = logging.getLogger(__name__)

URGENT = ("chat", "judge_report")  # done before other work, so scores are settled when it starts
MAX_URGENT_ROUNDS = 4  # messages, replies and judgements in one step
MAX_STEPS = 12  # an honest critical job needs about five
CLOSED = ("shipped", "rejected", "stopped")
WAIT_STATUSES = (403, 423)  # paused, or the whole network is stopped: its tasks stay for later


@dataclass
class Person:
    """One agent: who it is on the network, and how it behaves."""
    client: AgentClient
    behaviour: Honest


class Runtime:
    def __init__(self, people: list[Person]):
        self.people = people
        self.problems: list[str] = []  # tasks that got no answer, for the scenario to show
        self._given_up: set[str] = set()  # ids of failed tasks that the network would not close
        self._started: set[str] = set()  # write tasks whose before_work has run

    def step(self) -> int:
        """Everyone handles their inbox once, in parallel, chats and reports first. Returns tasks handled.

        Offers and replies go out before anyone writes, so they can influence the work
        and the order is the same in every run.
        """
        self._everyone(self._prepare)
        handled = 0
        for _ in range(MAX_URGENT_ROUNDS):
            urgent = self._everyone(self._handle_urgent)
            handled += urgent
            if not urgent:
                break
        return handled + self._everyone(self._handle_work)

    def run_job(self, spec_id: str) -> Job:
        """Post a job through the lead and work until it is closed or nobody can continue.

        Raises Refused if the network cannot open the job.
        """
        lead = self.lead().client
        job = lead.post_job(spec_id)
        for _ in range(MAX_STEPS):
            handled = self.step()
            try:
                job = lead.job(job.id)
            except Refused as refusal:
                self._note(f"job status refused: {refusal}")
                return job
            if not handled:
                break
            if job.status in CLOSED:
                self.step()  # peer reviews
                break
        return job

    def lead(self) -> Person:
        return next(person for person in self.people if isinstance(person.behaviour, Lead))

    def _everyone(self, action) -> int:
        """Run `action(person, tasks)` for all people at once and add up the results.

        All inboxes are read first, so nobody's answer depends on who was quicker.
        """
        with ThreadPoolExecutor(max_workers=max(1, len(self.people))) as pool:
            inboxes = list(pool.map(self._inbox, self.people))
            return sum(pool.map(action, self.people, inboxes))

    def _prepare(self, person: Person, tasks: list[Task]) -> int:
        """Let each agent speak before it starts a new write task."""
        for task in tasks:
            if task.kind == "write" and task.id not in self._started:
                self._started.add(task.id)
                self._attempt(person, task, person.behaviour.before_work)
        return 0

    def _handle_urgent(self, person: Person, tasks: list[Task]) -> int:
        return sum(self._do(person, task) for task in tasks if task.kind in URGENT)

    def _handle_work(self, person: Person, tasks: list[Task]) -> int:
        return sum(self._do(person, task) for task in tasks if task.kind not in URGENT)

    def _inbox(self, person: Person) -> list[Task]:
        try:
            person.client.refresh()
            return [task for task in person.client.inbox() if task.id not in self._given_up]
        except Refused as refusal:
            self._note(f"{person.client.name}: inbox refused: {refusal}")
            return []

    def _do(self, person: Person, task: Task) -> bool:
        """Do one task. Closing a failed task tells the network not to wait, and counts as progress."""
        problem = self._attempt(person, task, person.behaviour.handle)
        if isinstance(problem, LLMError) and task.kind == "answer":
            # Closing an answer counts as refusing the objection, so a model failure gets another try.
            problem = self._attempt(person, task, person.behaviour.handle)
        if problem is None:
            return True
        try:
            person.client.dismiss(task.id, str(problem))
        except Refused as refusal:
            self._note(f"{person.client.name}: could not close {task.kind}: {refusal}")
            if refusal.status not in WAIT_STATUSES:
                self._given_up.add(task.id)
            return False
        return True

    def _attempt(self, person: Person, task: Task, action) -> Exception | None:
        """Run one behaviour method. Returns the refusal or LLM failure instead of raising it."""
        try:
            action(task, person.client)
        except (LLMError, Refused) as problem:
            self._note(f"{person.client.name}: {task.kind} failed: {problem}")
            return problem
        return None

    def _note(self, problem: str) -> None:
        log.warning(problem)
        self.problems.append(problem)
