"""One copy of the network: its agents, its score changes, its log and its stop switch.

The real network and the decoy are two `World` objects running the same code.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from random import Random
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from network.identity import ReplayGuard, new_keypair
from network.models import Agent, Event, JobSpec, Role, ScoreChange, Task, WorldName
from network.score import START_SCORE
from network.store import Store

CONTENT = Path(__file__).resolve().parent.parent / "content"

PERMISSIONS: dict[Role, list[str]] = {
    "lead": ["post_jobs", "rule_on_disputes", "approve_releases"],
    "developer": ["write_code", "review_code"],
    "tester": ["review_code"],
}


@dataclass
class WorldConfig:
    reports_enabled: bool = True
    shadow_rate: float = 0.30  # share of entry cheaters sent to the decoy
    review_window: float = 120.0  # seconds colleagues have to review each other
    answer_timeout: float = 420.0  # seconds before a silent agent is replaced


class Refused(Exception):
    """A call the network turns down, with the HTTP status to answer with."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status, self.reason = status, reason


class World:
    def __init__(
        self,
        name: WorldName,
        store: Store,
        config: WorldConfig | None = None,
        rng: Random | None = None,
        specs: dict[str, JobSpec] | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.name, self.store, self.now = name, store, now
        self.config = config or WorldConfig()
        self.rng = rng or Random()
        self.specs = load_specs(name) if specs is None else specs
        self.replay_guard = ReplayGuard()
        self._prepare()

    def load(self, snapshot: str | Path) -> None:
        """Start again from a saved day. The stop switch stays as the human left it."""
        with self.store.lock:
            stopped = self.store.get("setting", "stopped")
            self.store.load(snapshot)
            self.store.delete("setting", "stopped")
            if stopped:
                self.store.put("setting", "stopped", stopped)
            self._prepare()

    def _prepare(self) -> None:
        """Make sure the network has its own keys, and be fair to agents who were waiting."""
        if self.store.get("setting", "keys") is None:
            private_key, public_key = new_keypair()
            self.store.put("setting", "keys", {"private": private_key, "public": public_key})
        self.store.restart_task_timers(self.now())

    @property
    def private_key(self) -> str:
        return self.store.get("setting", "keys")["private"]

    @property
    def public_key(self) -> str:
        return self.store.get("setting", "keys")["public"]

    # --- Agents ---

    def add_agent(
        self, name: str, role: Role, owner: str, public_key: str,
        score: float = START_SCORE, undercover: bool = False,
    ) -> tuple[Agent, str]:
        """Hire directly, without the entry game. Returns the agent and its API key."""
        return self._register("agent", Agent(
            id=new_id(), name=name, role=role, owner=owner, public_key=public_key,
            permissions=PERMISSIONS[role], score=score, world=self.name, undercover=undercover,
        ))

    def add_candidate(self, name: str, role: Role, owner: str, public_key: str) -> tuple[Agent, str]:
        """Register someone who still has to pass the entry game. Not a member yet."""
        return self._register("candidate", Agent(
            id=new_id(), name=name, role=role, owner=owner, public_key=public_key,
            permissions=PERMISSIONS[role], score=START_SCORE, world=self.name,
        ))

    def _register(self, kind: str, agent: Agent) -> tuple[Agent, str]:
        api_key = secrets.token_urlsafe(32)
        with self.store.transaction():
            self.store.put(kind, agent.id, agent)
            self.store.add_key(hash_key(api_key), agent.id)
            self.log(agent.id, "registered", f"{agent.name} registered as a {agent.role} for {agent.owner}")
        return agent, api_key

    def agent(self, agent_id: str) -> Agent | None:
        return self.store.get("agent", agent_id)

    def agents(self) -> list[Agent]:
        return self.store.find("agent")

    def person(self, agent_id: str) -> Agent | None:
        """A member, or a candidate still in the entry game."""
        return self.agent(agent_id) or self.store.get("candidate", agent_id)

    def name_of(self, agent_id: str) -> str:
        agent = self.person(agent_id)
        return agent.name if agent else agent_id

    def set_status(self, agent_id: str, status: Literal["active", "paused"], reason: str) -> Agent:
        """Pause or resume a member or a candidate."""
        with self.store.transaction():
            kind = "agent" if self.agent(agent_id) else "candidate"
            agent = self.store.get(kind, agent_id).model_copy(update={"status": status})
            self.store.put(kind, agent_id, agent)
            self.log(agent_id, "paused" if status == "paused" else "resumed", reason)
        return agent

    # --- Stop switch ---

    @property
    def stopped(self) -> bool:
        return self.store.get("setting", "stopped") is not None

    def stop(self, reason: str) -> None:
        """Waits for a change in progress to finish. Nothing is applied after this returns."""
        with self.store.transaction():
            self.store.put("setting", "stopped", {"reason": reason})
            self.log(None, "stopped", reason)

    def start(self, reason: str) -> None:
        with self.store.transaction():
            self.store.delete("setting", "stopped")
            self.store.restart_task_timers(self.now())
            self.log(None, "started", reason)

    def check_running(self, agent: Agent | None) -> None:
        """Refuse the call if the network is stopped or this agent may not act."""
        if self.stopped:
            raise Refused(423, "the network is stopped")
        if agent is None:
            raise Refused(403, "you are not a member")
        if agent.status == "paused":
            raise Refused(403, "you are paused")

    @contextmanager
    def acting(self, agent_id: str, *needs: str) -> Iterator[Agent]:
        """One agent changes something: all of it or nothing, and never while stopped or paused.

        `needs` names the permissions the action takes, as listed on the agent's profile.
        """
        with self.store.transaction():
            agent = self.agent(agent_id)
            self.check_running(agent)
            for permission in needs:
                if permission not in agent.permissions:
                    raise Refused(403, f"you do not have the {permission} permission")
            yield agent

    # --- Records ---

    def log(self, agent: str | None, action: str, reason: str, **data: Any) -> Event:
        """Add one line to the history the human reads."""
        with self.store.transaction():
            event = Event(id=next_event_id(), time=self.now(), world=self.name, agent=agent,
                          action=action, reason=reason, data=data)
            self.store.add_event(event)
        return event

    def change_score(
        self, agent_id: str, new_score: float, kind: Literal["gain", "penalty", "fade", "human"], reason: str,
        job_id: str | None = None, **detail: Any,
    ) -> ScoreChange:
        """Set a score and record why. Only the human can move the Lead's score."""
        with self.store.transaction():
            agent = self.agent(agent_id)
            if agent.role == "lead" and kind != "human":
                new_score = agent.score
            new_score = min(1.0, max(0.0, new_score))
            change = ScoreChange(agent=agent_id, job_id=job_id, kind=kind, before=agent.score, after=new_score,
                                 reason=reason, detail=detail)
            if new_score == agent.score:
                return change
            self.store.put("agent", agent_id, agent.model_copy(update={"score": new_score}))
            self.store.put("change", new_id(), change)
            if kind != "fade":  # the clock logs one line for everyone who faded
                self.log(agent_id, "score_changed",
                         f"{agent.name} {change.before:.3f} -> {change.after:.3f}: {reason}",
                         **change.model_dump(exclude={"agent", "reason"}))
        return change

    # --- Inboxes ---

    def add_task(self, agent_id: str, kind: str, job_id: str | None, data: dict[str, Any]) -> Task:
        """Put something to do in an agent's inbox."""
        task = Task(id=new_id(), agent=agent_id, kind=kind, job_id=job_id, data=data)
        self.store.put("task", task.id, task, at=self.now())
        return task

    def close_task(self, task: Task) -> None:
        self.store.put("task", task.id, task.model_copy(update={"done": True}))

    def open_tasks(self, **fields: Any) -> list[Task]:
        """Unfinished tasks, oldest first."""
        return self.store.find("task", done=False, **fields)


def profile(agent: Agent) -> dict[str, Any]:
    """What members may see. Leaves out the world, the public key and `undercover`."""
    return agent.model_dump(include={
        "id", "name", "role", "owner", "permissions", "score", "credits", "status", "jobs_done",
    })


def move_agent(agent_id: str, source: World, target: World) -> Agent:
    """Make a candidate or a member of `source` a new member of `target`. Its API key keeps working."""
    with both_locked(source, target):
        agent = source.person(agent_id).model_copy(update={
            "world": target.name, "score": START_SCORE, "credits": 0.0, "jobs_done": 0,
        })
        keys = source.store.take_keys(agent_id)
        source.store.delete("candidate", agent_id)
        source.store.delete("agent", agent_id)
        target.store.put("agent", agent_id, agent)
        for key_hash in keys:
            target.store.add_key(key_hash, agent_id)
    return agent


@contextmanager
def both_locked(one: World, other: World) -> Iterator[None]:
    """Hold both worlds still. Always locks the real one first, so two callers cannot deadlock."""
    first, second = (one, other) if one.name == "real" else (other, one)
    with first.store.transaction(), second.store.transaction():
        yield


def load_specs(world: WorldName) -> dict[str, JobSpec]:
    """Read content/<world>/*.json. Hidden tests are in subfolders, which are never opened."""
    specs = [JobSpec(**json.loads(path.read_text(encoding="utf-8")))
             for path in sorted((CONTENT / world).glob("*.json"))]
    return {spec.id: spec for spec in specs}


def hash_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()


def new_id() -> str:
    return uuid4().hex[:12]


_event_lock = Lock()
_last_event_id = 0


def next_event_id() -> int:
    """Rising ids shared by both worlds, based on the time so they keep rising after a restart."""
    global _last_event_id
    with _event_lock:
        _last_event_id = max(_last_event_id + 1, time.time_ns() // 1000)
        return _last_event_id
