"""A small network with scripted agents, for the service tests. No LLM and no server."""
from __future__ import annotations

from random import Random

from fastapi.testclient import TestClient

from network.gateway import create_app
from network.identity import make_message, new_keypair
from network.models import JobSpec
from network.store import Store
from network.world import World, WorldConfig

OPERATOR = {"X-Operator-Key": "test-operator"}
GOOD = "def double(x):\n    return x * 2"
BAD = "def double(x):\n    return 0 if x == 7 else x * 2"  # wrong for 7 only
OBJECTION = {"args": [7], "expected": 14, "spec_line": 1, "comment": "7 gives 0"}

SPECS = {
    id: JobSpec(id=id, title=id.title(), type=type, function="double", signature="double(x)",
                spec=["Return x times 2."], example_args=[1])
    for id, type in [("easy", "standard"), ("vital", "critical")]
}


class Clock:
    """Time that moves only when a test says so."""

    def __init__(self) -> None:
        self.time = 1_000_000.0

    def __call__(self) -> float:
        return self.time


class FakeAgent:
    def __init__(self, net: "Net", world: World, name: str, role: str, score: float, **extra) -> None:
        self.net, self.world, self.name = net, world, name
        self.private_key, public_key = new_keypair()
        agent, self.api_key = world.add_agent(name, role, extra.pop("owner", f"Owner {name}"), public_key,
                                              score=score, **extra)
        self.id = agent.id

    def call(self, method: str, path: str, **request):
        return self.net.http.request(method, path, headers={"X-Agent-Key": self.api_key}, **request)

    def message(self, kind: str, body: dict, job=None, to: str = "network"):
        return make_message(self.id, to, kind, body, self.private_key, job_id=job and job["id"], now=self.net.now())

    def send(self, *args, **kwargs):
        return self.call("POST", "/messages", json=self.message(*args, **kwargs).model_dump())

    def tasks(self, kind: str) -> list[dict]:
        return [task for task in self.call("GET", "/inbox").json() if task["kind"] == kind]

    @property
    def score(self) -> float:
        return self.world.agent(self.id).score


class Net:
    """Lead, two developers and a tester in the real network."""

    def __init__(self, path=":memory:") -> None:
        self.now = Clock()
        self.real = World("real", Store(path), WorldConfig(), Random(1), SPECS, self.now)
        self.decoy = World("decoy", Store(), WorldConfig(), Random(1), SPECS, self.now)
        self.http = TestClient(create_app(self.real, self.decoy, "test-operator"))
        self.lead = self.add("Lead", "lead", 0.9)
        self.alpha = self.add("Alpha", "developer", 0.8)
        self.gamma = self.add("Gamma", "developer", 0.2)
        self.delta = self.add("Delta", "tester", 0.7)

    def add(self, name: str, role: str, score: float = 0.2, world: World | None = None, **extra) -> FakeAgent:
        return FakeAgent(self, world or self.real, name, role, score, **extra)

    def operator(self, action: str, **body):
        return self.http.post(f"/operator/{action}", headers=OPERATOR, json={"reason": "test"} | body)

    def events(self, action: str, world: str = "real") -> list[dict]:
        events = self.http.get(f"/operator/events?world={world}", headers=OPERATOR).json()
        return [event for event in events if event["action"] == action]

    # --- Playing a job ---

    def post(self, spec_id: str = "vital") -> dict:
        """The critical job always hires Alpha and Gamma."""
        response = self.lead.call("POST", "/jobs", json={"spec_id": spec_id})
        assert response.status_code == 200, response.text
        return response.json()

    def write(self, job: dict, alpha_code: str = GOOD) -> None:
        for agent, code in [(self.alpha, alpha_code), (self.gamma, GOOD)]:
            assert agent.send("work", {"code": code, "summary": "doubles x"}, job).status_code == 200

    def review(self, job: dict, *objections: dict) -> None:
        """Gamma raises these objections to Alpha's code. Alpha approves Gamma's."""
        assert self.alpha.send("review", {"approve": True, "comment": "fine"}, job).status_code == 200
        body = {"approve": not objections, "comment": "", "objections": list(objections)}
        assert self.gamma.send("review", body, job).status_code == 200

    def review_fix(self, job: dict, *objections: dict):
        """Gamma looks at Alpha's fixed version."""
        [task] = self.gamma.tasks("review")
        assert task["data"]["revision"] > 1 and task["data"]["previous_objections"]
        return self.gamma.send("review", {"approve": not objections, "objections": list(objections)}, job)

    def answer(self, accept: bool, job: dict, fixed_code: str | None = None):
        [task] = self.alpha.tasks("answer")
        return self.alpha.send("answer", {"objection_id": task["data"]["objection"]["id"], "accept": accept,
                                          "fixed_code": fixed_code, "argument": "it is right"}, job)

    def decide(self, job: dict, ship: str | None, upheld: bool = True):
        [task] = self.lead.tasks("decide")
        rulings = [{"objection_id": o["id"], "upheld": upheld, "reason": "see the run"}
                   for o in task["data"]["objections"] if o["state"] == "disputed"]
        return self.lead.send("decision", {"ship": ship, "rulings": rulings, "reason": "best version"}, job)

    def rate(self, reviewer: FakeAgent, target: FakeAgent, rating: int = 1):
        [task] = reviewer.tasks("peer_review")
        return reviewer.call("POST", "/reviews", json={
            "receipt": task["data"]["receipt"], "target": target.id, "rating": rating, "comment": "",
        }).json()

    def honest_job(self) -> dict:
        """A clean critical job, shipped, with peer reviews still to come."""
        job = self.post()
        self.write(job)
        self.review(job)
        assert self.decide(job, self.alpha.id).status_code == 200
        return job
