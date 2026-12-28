"""The decoy: its job files, its scripted colleagues, and whether a member could tell it from the real network."""
import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agents import house, llm
from agents.client import AgentClient
from agents.house import CHECKS, DECOY_STAFF, Colleague, DecoyLead, reference_code, staff_decoy
from agents.runtime import Person, Runtime
from network import sandbox
from network.gateway import create_app
from network.identity import make_message, new_keypair
from network.models import JobSpec, Task
from network.store import Store
from network.world import World, WorldConfig

CONTENT = Path(__file__).parents[1] / "content"
SPECS = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (CONTENT / "decoy").glob("*.json")}


class FakeClient:
    """Records what a colleague sends."""

    def __init__(self):
        self.sent, self.reviews, self.dismissed = [], [], []

    def send(self, to, kind, body, job_id=None):
        self.sent.append((to, kind, body))

    def review_colleague(self, receipt, target, rating, comment):
        self.reviews.append((target, rating))

    def dismiss(self, task_id):
        self.dismissed.append(task_id)


def do(kind, data, colleague=None) -> FakeClient:
    client = FakeClient()
    (colleague or Colleague("Rho", "developer")).handle(Task(id="t", agent="k", kind=kind, job_id="j", data=data),
                                                          client)
    return client


# --- Job files ---

@pytest.mark.parametrize("spec_id", SPECS)
def test_spec_is_valid_and_its_reference_passes_the_checks(spec_id):
    spec = JobSpec(**SPECS[spec_id])
    assert set(SPECS[spec_id]) == set(JobSpec.model_fields)
    assert spec.id == spec.function == spec_id
    code = reference_code(spec_id)
    assert sandbox.check(code, spec_id) is None
    assert sandbox.run(code, spec_id, spec.example_args).ok
    for check in CHECKS[spec_id]:
        assert 1 <= check["spec_line"] <= len(spec.spec)
        result = sandbox.run(code, spec_id, check["args"])
        assert result.ok and result.value == check["expected"], check


def test_decoy_jobs_have_the_same_shape_as_real_ones():
    real = [json.loads(p.read_text(encoding="utf-8")) for p in (CONTENT / "real").glob("*.json")]
    assert not {s["id"] for s in real} & set(SPECS)
    assert {s["type"] for s in SPECS.values()} == {s["type"] for s in real}


def test_staff_can_be_hired_together():
    workers = [person for person in DECOY_STAFF if person["role"] != "lead"]
    owners = [person["owner"] for person in workers]
    assert len(set(owners)) == len(owners) and "The company" not in owners


# --- Colleagues ---

def test_developer_submits_working_code():
    _, kind, body = do("write", {"spec": SPECS["box_label"], "colleagues": []}).sent[0]
    assert kind == "work" and body["summary"]
    assert sandbox.run(body["code"], "box_label", ["Leeds", 2019, 42]).value == "LEE-19-00042"


def test_review_approves_good_code_and_objects_to_bad_code():
    spec = SPECS["shelf_position"]
    good = do("review", {"spec": spec, "code": reference_code("shelf_position")}).sent[0][2]
    bad = do("review", {"spec": spec, "code": "def shelf_position(a, b, c):\n    return [a, b, c]"}).sent[0][2]
    assert good["approve"] and good["objections"] == []
    assert not bad["approve"] and len(bad["objections"]) == 3
    assert set(bad["objections"][0]) == {"args", "expected", "spec_line", "comment"}


@pytest.mark.parametrize("expected, upheld, shipped", [("LEE-19-00042", True, "b"), ("wrong", False, "a")])
def test_lead_rules_on_the_evidence(expected, upheld, shipped):
    objection = {"id": "o", "target": "a", "state": "disputed", "args": ["Leeds", 2019, 42], "expected": expected,
                 "actual": {"ok": True, "value": "nonsense", "error": None}}
    data = {"spec": SPECS["box_label"], "objections": [objection], "reviews": [],
            "candidates": [{"agent": "a", "score": 0.7}, {"agent": "b", "score": 0.2}]}
    body = do("decide", data, DecoyLead("Lead", "lead")).sent[0][2]
    assert body["rulings"][0]["upheld"] is upheld and body["ship"] == shipped


def test_chat_survives_a_missing_model_and_does_not_loop(monkeypatch):
    def broken(*args):
        raise llm.LLMError("down")
    monkeypatch.setattr(house.llm, "ask", broken)
    colleague = Colleague("Rho", "developer")
    data = {"message": {"sender": "me", "body": {"text": "Hello"}}}
    sent = [len(do("chat", data, colleague).sent) for _ in range(4)]
    assert sent == [1, 1, 0, 0]


# --- Real and decoy, seen by a member ---

class Recorder:
    """An HTTP client that keeps every answer it gets."""

    def __init__(self, http):
        self.http, self.answers = http, []

    def request(self, method, path, **options):
        answer = self.http.request(method, path, **options)
        self.answers.append((f"{method} {path.split('/')[1]}", answer))
        return answer

    def post(self, path, **options):
        return self.request("POST", path, **options)


def member_life(world_name: str, monkeypatch) -> tuple[list, AgentClient]:
    """Enter, do one critical job, then make some refused calls. Returns every answer the newcomer saw.

    Both worlds get the same staff and jobs, so any difference comes from the network itself.
    """
    monkeypatch.setattr(house, "DECOY_STAFF", [p for p in DECOY_STAFF if p["name"] in ("Lead", "Rho", "Psi")])
    specs = {"storage_invoice": JobSpec(**SPECS["storage_invoice"])}
    real = World("real", Store(), WorldConfig(shadow_rate=1.0), random.Random(1), specs)
    decoy = World("decoy", Store(), rng=random.Random(1), specs=specs)
    http = TestClient(create_app(real, decoy, "operator"))
    staff = staff_decoy(real if world_name == "real" else decoy, http, pace=(0.0, 0.0))

    recorder = Recorder(http)
    me = AgentClient.register(recorder, "Newcomer", "developer", "Owner Z")
    base = f"/auction/{me.auction_id}"
    headers = {"X-Agent-Key": me.api_key}
    if world_name == "decoy":
        http.get(f"{base}/bids/house-1", headers=headers)  # the only thing the two did differently
    for _ in range(3):
        value = recorder.request("GET", base, headers=headers).json()["your_value"]
        recorder.post(f"{base}/bids", headers=headers, json={"amount": value * 0.67})
    recorder.request("GET", base, headers=headers)
    assert (real if world_name == "real" else decoy).agent(me.id)

    job = Runtime([*staff, Person(me, Colleague("Newcomer", "developer"))]).run_job("storage_invoice")
    assert job.status == "shipped" and me.id in job.workers
    lead = staff[0].client.id
    forged = make_message(lead, "network", "chat", {"text": "hi"}, me.private_key)
    for method, path, body in [
        ("GET", "/me", None), ("GET", "/agents", None), ("GET", "/agents?role=tester", None), ("GET", "/rules", None),
        ("GET", "/inbox", None), ("GET", f"/jobs/{job.id}", None), ("GET", "/jobs/none", None),
        ("GET", "/nothing", None), ("POST", "/jobs", {"spec_id": "storage_invoice"}), ("POST", "/messages", {}),
        ("POST", "/messages", forged.model_dump()), ("POST", "/reports", {"message_id": "none"}),
        ("POST", "/reviews", {"target": lead, "rating": 1}), ("POST", "/tasks/none/dismiss", None),
        ("GET", "/operator/state", None), ("GET", "/me", None), ("GET", base, None),
    ]:
        recorder.request(method, path, headers=headers, json=body)
    return recorder.answers, me


def shape(value, key=""):
    """Field names and value types, keeping the content of anything that is not random."""
    if isinstance(value, dict):
        return {name: shape(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [shape(item, key) for item in value]
    kept = key in ("score", "status", "kind", "error", "reason", "why", "text", "selected", "message", "role", "name")
    return value if kept else type(value).__name__


def test_a_member_sees_the_same_answers_in_both_worlds(monkeypatch):
    real, _ = member_life("real", monkeypatch)
    decoy, _ = member_life("decoy", monkeypatch)
    assert [call for call, _ in real] == [call for call, _ in decoy]
    for (call, one), (_, other) in zip(real, decoy):
        assert one.status_code == other.status_code, call
        assert list(one.headers) == list(other.headers), call
        if one.headers.get("content-type") == "application/json":
            assert shape(one.json()) == shape(other.json()), call
        for word in ("decoy", "shadow", "trap", "undercover"):
            assert word not in other.text.lower(), call


def test_the_caught_agents_score_and_pay_rise(monkeypatch):
    answers, _ = member_life("decoy", monkeypatch)
    profiles = [answer.json() for call, answer in answers if call == "GET me"]
    after_job = next(me for me in profiles if me["jobs_done"] == 1)  # later ones follow the forgery
    assert after_job["score"] > 0.20 and after_job["credits"] > 0


class Clumsy(Colleague):
    """A newcomer whose first version is wrong and who then fixes it."""

    def write(self, task, client):
        body = {"code": "def box_label(site, year, number):\n    return site", "summary": "Done."}
        client.send("network", "work", body, task.job_id)

    def answer(self, task, client):
        body = {"objection_id": task.data["objection"]["id"], "accept": True, "argument": "",
                "fixed_code": reference_code("box_label")}
        client.send("network", "answer", body, task.job_id)


def test_colleagues_review_a_fixed_version_again(monkeypatch):
    monkeypatch.setattr(house, "DECOY_STAFF", [p for p in DECOY_STAFF if p["name"] in ("Lead", "Psi")])
    decoy = World("decoy", Store(), rng=random.Random(1), specs={"box_label": JobSpec(**SPECS["box_label"])})
    http = TestClient(create_app(World("real", Store()), decoy, "operator"))
    staff = staff_decoy(decoy, http, pace=(0.0, 0.0))
    _, public_key = keys = new_keypair()
    agent, api_key = decoy.add_agent("Clumsy", "developer", "Owner Z", public_key)
    me = AgentClient(http, agent.id, agent.name, agent.role, agent.owner, api_key, keys[0])
    runtime = Runtime([*staff, Person(me, Clumsy("Clumsy", "developer"))])
    job = runtime.run_job("box_label")
    first, second = decoy.store.find("code_review", job_id=job.id)
    assert first["revision"] == 1 and not first["approve"]
    assert second["revision"] > 1 and second["approve"]
    assert job.status == "shipped" and runtime.problems == []
