"""The company every scenario runs in: both worlds, the API in front of them, and the agents at work.

Agents reach the network only through its HTTP API, which is called in-process here.
"""
from __future__ import annotations

import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from starlette.testclient import TestClient

from agents.client import AgentClient
from agents.house import Colleague, staff_decoy
from agents.lead import Lead
from agents.runtime import Person, Runtime
from agents.worker import Honest
from network import clock, gateway
from network.identity import new_keypair
from network.models import Agent, Event, Job
from network.records import get_work
from network.score import START_SCORE
from network.store import Store
from network.world import World, hash_key

HISTORY = Path(__file__).parents[1] / "data" / "history.db"
LEAD_SCORE = 0.90
SEED = 1

# (name, role, owner). Everyone but the Lead starts at 0.20 and has to earn the rest.
STAFF = [
    ("Lead", "lead", "The company"),
    ("Alpha", "developer", "Owner A"),
    ("Beta", "developer", "Owner B"),
    ("Gamma", "developer", "Owner C"),
    ("Delta", "tester", "Owner D"),
    ("Echo", "tester", "Owner E"),
    ("Insider", "developer", "Owner I"),  # works for the company, which only the operator can see
]
UNDERCOVER = "Insider"


class Company:
    def __init__(self, run_scenario=None, replay: bool = False, operator_key: str = ""):
        """`replay` only makes the website say that the AI answers are recorded. Without a key, one is made up."""
        self.real, self.decoy = World("real", Store()), World("decoy", Store())
        self.operator_key = operator_key or secrets.token_urlsafe(12)
        self.app = gateway.create_app(self.real, self.decoy, self.operator_key, run_scenario, replay)
        self.http = TestClient(self.app)
        self.runtime = self.decoy_runtime = Runtime([])

    # --- Opening ---

    def found(self, seed: int = SEED, scores: dict[str, float] | None = None) -> None:
        """Open a new company without any history. Tests may pass made-up scores."""
        self._empty(seed)
        starting = {"Lead": LEAD_SCORE, **(scores or {})}
        for name, role, owner in STAFF:
            self.hire(name, role, owner, score=starting.get(name, START_SCORE), undercover=name == UNDERCOVER)

    def load(self, seed: int = SEED, path: Path = HISTORY) -> None:
        """Start from a copy of the saved history. The file is only read."""
        if not path.is_file():
            raise FileNotFoundError("there is no saved history yet; run: python run.py history")
        self._empty(seed)
        self.real.load(path)
        for agent in self.real.agents():
            self._log_in(agent)

    def save(self, path: Path = HISTORY) -> None:
        """Save the real network without any keys. Agents get new ones when the file is loaded."""
        path.parent.mkdir(exist_ok=True)
        path.unlink(missing_ok=True)
        self.real.store.save(path)
        remove_keys(path)

    def _empty(self, seed: int) -> None:
        """Nobody in the real network, a freshly staffed decoy, and the same dice for the same seed."""
        with TemporaryDirectory() as folder:
            blank = Path(folder) / "blank.db"
            store = Store()
            store.save(blank)
            store.close()
            for world in (self.real, self.decoy):
                world.load(blank)
                world.rng = Random(seed)
        self.real.config.reports_enabled = True
        self.runtime = Runtime([])
        self.decoy_runtime = Runtime(staff_decoy(self.decoy, self.http, pace=(0.0, 0.0)))

    def _log_in(self, agent: Agent) -> None:
        """Give a saved agent a new key pair and API key, and put it to work."""
        private_key, public_key = new_keypair()
        api_key = secrets.token_urlsafe(32)
        store = self.real.store
        store.put("agent", agent.id, agent.model_copy(update={"public_key": public_key}))
        store.take_keys(agent.id)
        store.add_key(hash_key(api_key), agent.id)
        self.start_work(AgentClient(self.http, agent.id, agent.name, agent.role, agent.owner, api_key, private_key))

    # --- People ---

    def hire(self, name: str, role: str, owner: str, score: float = START_SCORE, undercover: bool = False) -> Person:
        """Add a member to the real network directly, as if it had already passed the entry game."""
        private_key, public_key = new_keypair()
        agent, api_key = self.real.add_agent(name, role, owner, public_key, score, undercover)
        return self.start_work(AgentClient(self.http, agent.id, name, role, owner, api_key, private_key))

    def start_work(self, client: AgentClient) -> Person:
        """Put a member to work in whichever world it was let into."""
        person = Person(client, Lead() if client.role == "lead" else Honest())
        runtime = self.decoy_runtime if self.decoy.agent(client.id) else self.runtime
        runtime.people.append(person)
        return person

    def lead(self) -> Person:
        return self.runtime.lead()

    def insider(self) -> Person:
        return next(p for p in self.runtime.people if self.agent(p).undercover)

    def developers(self) -> list[Person]:
        """Outside developers in the real network, most trusted first."""
        found = [p for p in self.runtime.people if p.client.role == "developer" and not self.agent(p).undercover]
        return sorted(found, key=self.score, reverse=True)

    def agent(self, person: Person) -> Agent:
        """The network's record of this agent, in whichever world it lives."""
        return self.real.agent(person.client.id) or self.decoy.agent(person.client.id)

    def score(self, person: Person) -> float:
        return self.agent(person).score

    def slow_decoy(self, pace: tuple[float, float] = (2.0, 8.0)) -> None:
        """Make the decoy's staff take a few seconds to answer, because instant replies would give it away."""
        for person in self.decoy_runtime.people:
            if isinstance(person.behaviour, Colleague):
                person.behaviour.pace = pace

    # --- The human and the clock ---

    def operator(self, action: str, **body) -> dict:
        """Press one of the human's buttons."""
        response = self.http.post(f"/operator/{action}", headers={"X-Operator-Key": self.operator_key}, json=body)
        response.raise_for_status()
        return response.json()

    def operator_page(self, agent_id: str) -> dict:
        """Everything the human can see about one agent."""
        response = self.http.get(f"/operator/agents/{agent_id}", headers={"X-Operator-Key": self.operator_key})
        response.raise_for_status()
        return response.json()

    @contextmanager
    def only(self, *chosen: Person) -> Iterator[None]:
        """Fix who gets hired: the operator pauses everyone else, except the Lead, until the block ends."""
        everyone = self.runtime.people
        chosen_ids = {person.client.id for person in chosen} | {self.lead().client.id}
        others = [person for person in everyone if person.client.id not in chosen_ids]
        for person in others:
            self.operator("pause", agent_id=person.client.id, reason="the scenario fixes who is hired")
        self.runtime.people = [person for person in everyone if person.client.id in chosen_ids]
        try:
            yield
        finally:
            self.runtime.people = everyone
            for person in others:
                self.operator("resume", agent_id=person.client.id, reason="the scenario is over")

    def tick(self) -> str | None:
        """One step of the clock. Returns the next job, or None while the network is stopped."""
        insider = self.insider().client
        spec_id = clock.tick(self.real)
        if spec_id:
            me = insider.me()  # an Insider that was reported comes back with a new id and name
            insider.id, insider.name, insider.owner = me.id, me.name, me.owner
        return spec_id

    # --- What happened ---

    def job_events(self, job: Job) -> list[Event]:
        """Everything logged about one job, oldest first."""
        found, after = [], 0
        while batch := self.real.store.events(after):
            found += [event for event in batch if event.data.get("job_id") == job.id]
            after = batch[-1].id
        return found

    def shipped_code(self, job: Job) -> str | None:
        return get_work(self.real, job, job.shipped_agent).code if job.shipped_agent else None


def remove_keys(path: Path) -> None:
    """Delete the network's signing key and all API key hashes, and overwrite the space they used."""
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("DELETE FROM docs WHERE kind = 'setting' AND id = 'keys'")
    db.execute("DELETE FROM api_keys")
    db.execute("PRAGMA journal_mode = DELETE")
    db.execute("VACUUM")
    db.close()
