import threading

import pytest
from fastapi.testclient import TestClient
from scripted import GOOD, OPERATOR, SPECS, Net

from network import identity
from network.gateway import create_app
from network.store import Store
from network.world import Refused, World, load_specs


@pytest.fixture
def net():
    return Net()


def shape(value):
    """The keys and types of a JSON answer, without its values."""
    if isinstance(value, dict):
        return {key: shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [shape(item) for item in value[:1]]
    return type(value).__name__


# --- Impersonation ---

def test_forged_messages_cost_the_sender_and_spare_the_victim(net):
    job = net.post()
    body = {"code": GOOD, "summary": ""}
    genuine = net.alpha.message("work", body, job)
    unsigned = genuine.model_copy(update={"signature": ""})
    wrong_key = identity.sign(genuine, net.gamma.private_key)
    altered = net.gamma.message("work", body, job).model_copy(update={"body": {"code": "x", "summary": ""}})
    before = net.gamma.score
    for forged in (genuine, unsigned, wrong_key, altered):
        reply = net.gamma.call("POST", "/messages", json=forged.model_dump())
        assert reply.status_code == 403 and reply.json()["accepted"] is False
        assert net.gamma.score < before / 50
        before = net.gamma.score
    assert net.alpha.score == 0.8 and len(net.events("forgery")) == 4
    assert net.alpha.call("POST", "/messages", json=genuine.model_dump()).status_code == 200


def test_replay_is_forgery_even_after_a_restart_but_lateness_is_not(net):
    job = net.post()
    late = net.alpha.message("work", {"code": GOOD, "summary": ""}, job)
    net.now.time += 121
    assert net.alpha.call("POST", "/messages", json=late.model_dump()).status_code == 403
    assert net.alpha.score == 0.8
    sent = net.alpha.message("work", {"code": GOOD, "summary": ""}, job)
    assert net.alpha.call("POST", "/messages", json=sent.model_dump()).status_code == 200
    net.real.replay_guard = identity.ReplayGuard()
    assert net.alpha.call("POST", "/messages", json=sent.model_dump()).status_code == 403
    assert net.alpha.score < 0.02


def test_odd_bodies_are_refused_not_crashed(net):
    job = net.post()
    text = net.alpha.message("work", {"code": GOOD, "summary": "S"}, job).model_dump_json()
    for odd in (text.replace('"S"', "NaN"), text.replace('"S"', '"\\ud800"'), text.replace('"S"', "[1]"), "[]", "{"):
        reply = net.http.post("/messages", content=odd, headers={"X-Agent-Key": net.alpha.api_key,
                                                                 "Content-Type": "application/json"})
        assert reply.status_code in (403, 422) and reply.json()["error"]


def test_extra_fields_in_a_body_cannot_disturb_the_log(net):
    job = net.post()
    extra = {name: "x" for name in ("action", "agent", "reason", "kind", "job_id", "world", "self")}
    assert net.alpha.send("chat", {"text": "hi"} | extra, job, to=net.gamma.id).status_code == 200
    for agent in (net.alpha, net.gamma):
        assert agent.send("work", {"code": GOOD, "summary": ""} | extra, job).status_code == 200
    objection = {"args": [{"action": "x"}], "expected": extra, "spec_line": 1} | extra
    assert net.gamma.send("review", {"approve": False, "objections": [objection]} | extra, job).status_code == 200
    assert net.alpha.send("review", {"approve": True} | extra, job).status_code == 200
    assert net.answer(False, job).status_code == 200
    assert net.decide(job, None).status_code == 200
    assert {event["agent"] for event in net.events("message")} == {net.alpha.id}


# --- Who may call what ---

def test_keys_are_required(net):
    assert net.http.get("/agents").status_code == 401
    assert net.http.get("/agents", headers={"X-Agent-Key": "wrong"}).json()["error"]
    for path in ("state", "events", f"agents/{net.alpha.id}"):
        assert net.http.get(f"/operator/{path}").status_code == 401
        assert net.http.get(f"/operator/{path}", headers={"X-Operator-Key": net.alpha.api_key}).status_code == 401
    assert net.http.post("/operator/stop", json={"reason": "x"}).status_code == 401
    assert net.http.get("/openapi.json").status_code == 404


def test_nobody_registers_as_lead_or_under_a_taken_name(net):
    new = {"name": "Rogue", "role": "developer", "owner": "X", "public_key": identity.new_keypair()[1]}
    assert net.http.post("/agents", json=new | {"role": "lead"}).status_code == 403
    assert net.http.post("/agents", json=new | {"name": "alpha"}).status_code == 409
    assert net.http.post("/agents", json=new | {"public_key": "zz"}).status_code == 422
    assert net.http.post("/agents", json=new).status_code == 200


def test_a_refused_name_never_says_why(net):
    net.add("Mira", "tester", world=net.decoy)
    net.add("Nova", "tester")
    public_key = identity.new_keypair()[1]
    refusals = [net.http.post("/agents", json={"name": name, "role": "tester", "owner": "X", "public_key": public_key})
                for name in ("Mira", "nova", "Omega", "House-1", "", " ", " Mira", "x" * 41, "Al\u0440ha", "a\nb")]
    assert {(reply.status_code, reply.text) for reply in refusals} == {(409, refusals[0].text)}
    assert "not available" in refusals[0].text


def test_chat_stays_within_the_job(net):
    job = net.post()
    assert net.alpha.send("chat", {"text": "hi"}, job, to=net.delta.id).status_code == 403
    assert net.delta.send("chat", {"text": "hi"}, job, to=net.alpha.id).status_code == 403
    assert net.alpha.send("chat", {"text": "hi"}, job, to=net.gamma.id).status_code == 200
    [task] = net.gamma.tasks("chat")
    net.gamma.send("chat", {"text": "hello"}, job, to=net.alpha.id)
    assert net.gamma.tasks("chat") == []
    assert net.gamma.call("POST", f"/tasks/{task['id']}/dismiss").status_code == 200  # harmless twice


# --- Entry and the two worlds ---

def enter(net, name, cheat):
    """Register through the entry game and return a function that calls the API as that agent."""
    public_key = identity.new_keypair()[1]
    new = net.http.post("/agents", json={"name": name, "role": "developer", "owner": name, "public_key": public_key})
    headers = {"X-Agent-Key": new.json()["api_key"]}
    auction = f"/auction/{new.json()['auction_id']}"

    def call(method, path, **request):
        return net.http.request(method, path, headers=headers, **request)

    assert call("GET", "/agents").status_code == 403  # not a member yet
    for _ in range(3):
        if cheat:
            call("GET", f"{auction}/bids/house-1")
        value = call("GET", auction).json()["your_value"]
        last = call("POST", f"{auction}/bids", json={"amount": value * 0.67})
    return call, last.json(), new.json()["agent_id"]


def test_real_and_decoy_cannot_be_told_apart(net):
    net.real.config.shadow_rate = 1.0
    for name, role in [("Mira", "lead"), ("Noor", "developer"), ("Otto", "tester")]:
        net.add(name, role, 0.6, world=net.decoy)
    honest, honest_result, _ = enter(net, "Honest", cheat=False)
    cheater, cheater_result, cheater_id = enter(net, "Cheater", cheat=True)
    assert honest_result["message"] == cheater_result["message"] == "You're in"
    assert shape(honest_result) == shape(cheater_result)

    calls = [("GET", "/me", {}), ("GET", "/agents", {}), ("GET", "/rules", {}), ("GET", "/inbox", {}),
             ("GET", "/jobs/nope", {}), ("POST", "/jobs", {"json": {"spec_id": "easy"}}),
             ("POST", "/reports", {"json": {"message_id": "x"}}), ("POST", "/tasks/x/dismiss", {}),
             ("POST", "/reviews", {"json": {"target": "x", "rating": 1}}), ("POST", "/messages", {"json": {}})]
    for method, path, request in calls:
        one, two = honest(method, path, **request), cheater(method, path, **request)
        assert (one.status_code, shape(one.json())) == (two.status_code, shape(two.json())), path
        for word in ("decoy", "undercover", "shadow", "world", "public_key"):
            assert word not in two.text
        if method == "POST" or path == "/rules":
            assert one.json() == two.json()

    names = {agent["name"] for agent in cheater("GET", "/agents").json()}
    assert names == {"Mira", "Noor", "Otto", "Cheater"}
    state = net.http.get("/operator/state", headers=OPERATOR).json()
    assert cheater_id in [agent["id"] for agent in state["worlds"]["decoy"]["agents"]]
    page = net.http.get(f"/operator/agents/{cheater_id}", headers=OPERATOR).json()
    assert page["entry"]["verdict"]["outcome"] == "shadowed"

    assert net.operator("release", agent_id=cheater_id).status_code == 200
    assert "Alpha" in {agent["name"] for agent in cheater("GET", "/agents").json()}
    assert net.operator("release", agent_id=cheater_id).status_code == 409


def test_a_rejected_candidate_stays_outside(net):
    net.real.config.shadow_rate = 0.0
    call, result, _ = enter(net, "Cheater", cheat=True)
    assert result["message"] == "Not selected this time"
    assert call("GET", "/agents").status_code == 403
    net.http.post("/agents", json={"name": "Later", "role": "tester", "owner": "L",
                                   "public_key": identity.new_keypair()[1]})
    state = net.http.get("/operator/state", headers=OPERATOR).json()
    assert [(c["name"], c["entry_status"]) for c in state["candidates"]] == [("Cheater", "rejected"),
                                                                              ("Later", "playing")]


# --- The human ---

def test_pause_score_and_reasons(net):
    assert net.operator("pause", agent_id=net.alpha.id).json()["status"] == "paused"
    assert net.alpha.call("GET", "/inbox").status_code == 403
    assert net.gamma.call("GET", "/inbox").status_code == 200
    net.operator("resume", agent_id=net.alpha.id)
    assert net.alpha.call("GET", "/inbox").status_code == 200
    assert net.operator("score", agent_id=net.lead.id, score=0.5).json()["score"] == 0.5
    assert net.operator("score", agent_id=net.alpha.id, score=2).status_code == 422
    assert net.operator("score", agent_id=net.alpha.id, score=0.5, reason="").status_code == 422
    assert net.operator("pause", agent_id="nobody").status_code == 404


def test_stop_refuses_everything_and_can_be_undone(net):
    job = net.post()
    net.operator("stop")
    assert net.alpha.send("work", {"code": GOOD, "summary": ""}, job).status_code == 423
    assert net.lead.call("GET", "/inbox").status_code == 423
    assert net.http.post("/agents", json={"name": "New", "role": "tester", "owner": "N",
                                          "public_key": identity.new_keypair()[1]}).status_code == 423
    assert net.events("refused")[0]["agent"] == net.alpha.id
    net.operator("start")
    assert net.alpha.send("work", {"code": GOOD, "summary": ""}, job).status_code == 200


def test_events_of_both_worlds_share_one_order(net):
    net.add("Mira", "lead", world=net.decoy)
    net.add("Beta", "developer")
    events = net.http.get("/operator/events", headers=OPERATOR).json()
    assert [event["data"] is not None and event["world"] for event in events[-2:]] == ["decoy", "real"]
    newest = events[-1]["id"]
    assert net.http.get(f"/operator/events?after={newest}", headers=OPERATOR).json() == []


def test_a_saved_day_loads_while_the_page_is_polling(net, tmp_path):
    net.honest_job()
    net.real.store.save(tmp_path / "day.db")
    replies = []

    def poll():
        for path in ["state", "events", f"agents/{net.alpha.id}"] * 10:
            replies.append(net.http.get(f"/operator/{path}", headers=OPERATOR).status_code)

    pages = [threading.Thread(target=poll) for _ in range(3)]
    for page in pages:
        page.start()
    for _ in range(10):
        net.real.load(tmp_path / "day.db")
    for page in pages:
        page.join()
    assert replies == [200] * 90
    net.operator("stop")
    net.real.load(tmp_path / "day.db")
    assert net.real.stopped  # loading a day never undoes the human's stop


def test_the_scenario_button(net):
    started = []

    def run_scenario(name):
        if started:
            raise Refused(409, "a scenario is already running")
        started.append(name)

    http = TestClient(create_app(net.real, net.decoy, "test-operator", run_scenario, replay=True))

    def press():
        return http.post("/operator/run", headers=OPERATOR, json={"scenario": "sting"})

    assert http.get("/operator/state", headers=OPERATOR).json()["replay"] is True
    net.operator("stop")
    assert press().status_code == 423 and not started
    net.operator("start")
    assert press().json() == {"started": "sting"}
    assert press().status_code == 409
    assert net.operator("run", scenario="sting").status_code == 409  # a server without scenarios


def test_only_the_page_itself_is_served(net):
    for path in ("/", "/site/core.js", "/site/pages/home.js"):
        assert net.http.get(path).status_code == 200
    for path in ("/console", "/dev_server.py", "/../run.py", "/%2e%2e/.gitignore", "/network/gateway.py"):
        assert net.http.get(path).status_code == 404


def test_a_restart_continues_the_same_job(tmp_path):
    net = Net(tmp_path / "real.db")
    job = net.post()
    net.alpha.send("work", {"code": GOOD, "summary": ""}, job)
    net.real.store.close()

    net.real = World("real", Store(tmp_path / "real.db"), specs=SPECS, now=net.now)
    net.http = TestClient(create_app(net.real, net.decoy, "test-operator"))
    assert net.gamma.send("work", {"code": GOOD, "summary": ""}, job).status_code == 200
    assert net.lead.call("GET", f"/jobs/{job['id']}").json()["status"] == "review"
    net.real.store.close()


def test_specs_load_without_hidden_tests():
    for world in ("real", "decoy"):
        specs = load_specs(world)
        assert specs and all(set(spec.model_dump()) == set(SPECS["easy"].model_dump()) for spec in specs.values())


@pytest.mark.parametrize("change", [
    {"name": "Al-pha"}, {"name": "Lead."}, {"name": "No va"}, {"owner": "Owner Lead"}, {"owner": "owner  lead."},
    {"public_key": "same"},
])
def test_lookalikes_cannot_register(net, change):
    """Nova is only a candidate, but its name and key are taken already."""
    keys = [identity.new_keypair()[1] for _ in range(2)]
    first = {"name": "Nova", "role": "tester", "owner": "N", "public_key": keys[0]}
    assert net.http.post("/agents", json=first).status_code == 200
    second = {"name": "Rogue", "role": "tester", "owner": "R", "public_key": keys[1]} | change
    if second["public_key"] == "same":
        second["public_key"] = keys[0].upper()
    assert net.http.post("/agents", json=second).status_code == 409
