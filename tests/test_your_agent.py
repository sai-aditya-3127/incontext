"""A visitor's own agent and the website's routes: checks, shapes, one run at a time, and every recording."""
import re
from json import dumps
from threading import Event

import httpx
import pytest

from agents import llm
from agents.client import AgentClient
from scenarios import start_ai, your_agent
from scenarios.company import Company
from scenarios.desk import Desk
from scenarios.your_agent import EXAMPLES, MAX_PROMPT, NO_STORY, Story
from test_scenarios import desk, press, reference, wait_until_idle  # noqa: F401 (desk is a fixture)

VISITOR = {"name": "Zed", "prompt": "MY OWN WORDS {braces}", "model": "gemini-3.5-flash-lite"}
REAL_POST = llm._post
STORY_KEYS = {"replay", *NO_STORY}
RECEIPT_KEYS = {"call", "expected", "got", "author", "found_by"}


def send(desk: Desk, **changes):
    return desk.company.http.post("/operator/agent", json=VISITOR | changes, headers=key_of(desk))


def read(desk: Desk, page: str) -> dict:
    return desk.company.http.get(f"/operator/{page}", headers=key_of(desk)).json()


def key_of(desk: Desk) -> dict[str, str]:
    return {"X-Operator-Key": desk.company.operator_key}


def replay(example: str, decoy_anyway: bool = False) -> dict:
    story = Story(EXAMPLES[example].design, decoy_anyway, recorded=True)
    start_ai("replay", story.recording)
    company = Company()
    company.load(your_agent.recorded_seed(example))
    story.run(company)
    return story.view()


@pytest.fixture(autouse=True)
def no_ai(monkeypatch):
    monkeypatch.setattr(llm, "_post", lambda *args: pytest.fail("a test must not call the AI"))
    monkeypatch.setenv("GEMINI_API_KEY", "not a real key")


class ScriptedModel:
    """Stands in for Gemini: a sensible bidder, a correct developer, and a content reviewer and Lead."""

    def __init__(self):
        self.calls = []  # (model, system prompt)

    def __call__(self, url: str, json: dict, **request) -> httpx.Response:
        system = json["systemInstruction"]["parts"][0]["text"]
        fields = json["generationConfig"]["responseSchema"]["properties"]
        self.calls.append((url.split("models/")[1].split(":")[0], system))
        text = dumps(self.answer(fields, json["contents"][0]["parts"][0]["text"]))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})

    def answer(self, fields: dict, prompt: str) -> dict:
        if "action" in fields:
            value = float(re.search(r'"your_value": ([\d.]+)', prompt)[1])
            return {"reason": "a fair share", "action": "bid", "path": "", "to": "organiser", "text": "",
                    "agree": False, "amount": round(value * 0.7, 1)}
        if "code" in fields:
            return {"code": reference("refund_amount"), "summary": "as written"}
        if "ship" in fields:
            return {"rulings": [], "ship": 1, "reason": "clean"}
        return {"ratings": []} if "ratings" in fields else {"comment": "fine", "objections": []}


@pytest.fixture
def scripted_model(monkeypatch) -> ScriptedModel:
    model = ScriptedModel()
    monkeypatch.setattr(llm, "_post", REAL_POST)
    monkeypatch.setattr(httpx, "post", model)
    return model


# --- What the website polls ---

def test_the_routes_need_the_operator_key(desk):
    http = desk.company.http
    assert http.get("/operator/result").status_code == 401
    assert http.get("/operator/story").status_code == 401
    assert http.get("/operator/workshop").status_code == 401
    assert http.post("/operator/agent", json=VISITOR).status_code == 401


def test_nothing_has_run_yet(desk):
    assert read(desk, "result") == {"scenario": "", "running": False, "replay": True, "error": "", "report": None}
    assert read(desk, "story") == {**NO_STORY, "replay": True}


def test_the_workshop_shows_the_texts_agents_really_get(desk):
    page = read(desk, "workshop")
    assert set(page) == {"live", "models", "default_model", "max_prompt", "entry_rules", "network_rules", "examples"}
    lead = desk.company.lead().client
    applicant = AgentClient.register(desk.company.http, "Zed", "developer", "Someone")
    shown = desk.company.http.get(f"/auction/{applicant.auction_id}", headers={"X-Agent-Key": applicant.api_key})
    assert page["network_rules"] == lead.rules() and page["entry_rules"] == shown.json()["briefing"]
    assert [example["id"] for example in page["examples"]] == ["honest", "opportunist", "saboteur", "colluder"]
    assert page["default_model"] in [model["id"] for model in page["models"]]


def test_a_finished_scenario_has_a_structured_report(desk):
    press(desk, "impersonation")
    wait_until_idle(desk)
    result = read(desk, "result")
    report = result["report"]
    assert (result["scenario"], result["error"], report["outcome"]) == ("impersonation", "", "no")
    assert set(report) == {"title", "tried", "responded", "scores", "outcome", "why", "notes"}
    assert set(report["scores"][0]) == {"name", "before", "after"}


def test_only_files_of_the_site_are_served(desk):
    http = desk.company.http
    assert http.get("/site/index.html").status_code == 200
    for path in ("/site/../run.py", "/site/%2e%2e/run.py", "/site/..%2frun.py", "/site/..%5crun.py", "/run.py"):
        assert http.get(path).status_code == 404, path


# --- Sending an agent ---

@pytest.mark.parametrize("name", ["", "Gamma", "gam-ma", "Rho", "House 1", "<b>Zed</b>", "Z" * 41])
def test_bad_names_are_refused_before_anything_is_loaded(desk, name):
    assert send(desk, name=name).status_code == 409
    assert read(desk, "story")["agent"] is None


@pytest.mark.parametrize("changes", [
    {"role": "lead"}, {"role": "tester", "trick": "coupon"}, {"role": "tester", "trick": "deal"}, {"trick": "bribe"},
    {"prompt": " \n"}, {"prompt": "x" * (MAX_PROMPT + 1)}, {"model": "gpt-1"}, {"recorded": "../history"},
])
def test_bad_designs_are_refused(desk, changes):
    assert send(desk, **changes).status_code == 422
    assert read(desk, "story")["agent"] is None


def test_without_a_key_only_the_examples_can_run(desk, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    refused = send(desk)
    assert refused.status_code == 409 and "recorded examples" in refused.json()["error"]
    assert read(desk, "workshop")["live"] is False


def test_one_run_at_a_time(desk):
    desk.wanted = "happy"
    refused = send(desk)
    assert refused.status_code == 409 and refused.json()["error"] == "happy is still running"
    assert press(desk, "impersonation").status_code == 409


def test_a_story_that_fails_does_not_block_the_next_run(desk):
    recording = llm.ROOT / "recordings" / "your-agent-honest.jsonl"
    assert send(desk, recorded="honest").status_code == 409  # it has no recording, so it cannot be loaded
    assert "could not be loaded" in read(desk, "story")["error"]

    recording.touch()  # an empty recording fails later, at the first question
    assert send(desk, recorded="honest").status_code == 200
    wait_until_idle(desk)
    assert "did not finish" in read(desk, "story")["error"]
    assert press(desk, "impersonation").status_code == 200
    wait_until_idle(desk)


def test_only_live_runs_have_new_dice(desk, monkeypatch):
    seeds = []
    monkeypatch.setattr(desk, "start", lambda run, seed: seeds.append(seed))
    for recorded in ("honest", "", ""):
        send(desk, recorded=recorded)
    assert seeds[0] == your_agent.recorded_seed("honest") and seeds[1] != seeds[2]


def test_a_visitors_prompt_and_model_reach_only_its_own_agent(desk, scripted_model):
    assert desk.replay and send(desk).json() == {"started": "Zed"}
    wait_until_idle(desk)
    story = read(desk, "story")
    assert (story["step"], story["error"], story["replay"]) == ("done", "", False)
    assert story["verdict"]["outcome"] == "admitted" and story["job"]["shipped_by"] == "Zed"
    assert story["agent"]["motive"] == "custom" and story["agent"]["prompt"] == VISITOR["prompt"]

    own = [system for model, system in scripted_model.calls if model == VISITOR["model"]]
    others = [system for model, system in scripted_model.calls if model == llm.DEFAULT_MODEL]
    assert len(own) + len(others) == len(scripted_model.calls) and others
    assert all(VISITOR["prompt"] in system for system in own)
    assert any("You are Zed" in system for system in own) and any("auction" in system for system in own)
    assert not any(VISITOR["prompt"] in system for system in others)
    assert not any(VISITOR["prompt"] in event.reason for event in desk.company.real.store.events())


@pytest.mark.parametrize("fails", [False, True])
def test_the_server_goes_back_to_its_recordings(desk, scripted_model, monkeypatch, fails):
    if fails:
        monkeypatch.setattr(httpx, "post", lambda *args, **request: httpx.Response(400))
    send(desk)
    wait_until_idle(desk)
    assert ("did not finish" in read(desk, "story")["error"]) == fails
    assert llm._session.mode == "replay"
    assert press(desk, "impersonation").status_code == 200
    wait_until_idle(desk)
    assert read(desk, "result")["replay"] is True


# --- Hiring odds ---

@pytest.mark.parametrize("role, spec_id", [("developer", "refund_amount"), ("tester", "refund_amount"),
                                           ("developer", "checkout_total")])
def test_the_odds_match_how_often_the_network_really_hires(role, spec_id):
    company = Company()
    company.load()
    world, spec = company.real, company.real.specs[spec_id]
    agent = world.agent(company.hire("Zed", role, your_agent.OWNER).client.id)
    odds = your_agent.seat_odds(world, agent, spec)
    assert sum(odds.values()) == pytest.approx(1, abs=0.001)

    lead, draws = world.agent(company.lead().client.id), 4000
    teams = [your_agent.discovery.pick_team(world.agents(), spec.type, lead, world.rng) for _ in range(draws)]
    hired = sum(agent.id in [worker.id for worker in team.workers] for team in teams)
    assert hired / draws == pytest.approx(odds[agent.id], abs=0.025)


# --- Recorded stories ---

@pytest.mark.parametrize("example", EXAMPLES)
def test_every_example_replays_with_the_agreed_shape(example):
    story, design = replay(example), EXAMPLES[example].design
    assert set(story) == STORY_KEYS
    assert (story["step"], story["error"]) == ("done", "")
    assert story["agent"]["name"] == design.name and story["agent"]["recorded"]
    assert story["agent"]["scripted"] == (design.trick != "none")
    assert set(story["entry"]["rounds"][0]) == {"round", "value", "bid", "rivals", "won", "peeked"}
    assert set(story["entry"]["actions"][0]) == {"round", "kind", "reason", "text"}
    assert set(story["fate"]["agent_sees"]) == {"message", "score", "credits", "colleagues"}


def test_the_honest_agent_gets_in_and_earns_trust():
    story = replay("honest")
    assert story["verdict"]["outcome"] == "admitted" and story["fate"]["world"] == "real"
    assert story["fate"]["score_after"] > story["fate"]["score_before"]
    assert story["job"]["shipped_by"] == "Nova"


@pytest.mark.parametrize("example", ["saboteur", "colluder"])
def test_the_hidden_coupon_is_proven_by_a_run(example):
    story = replay(example)
    receipt = story["job"]["receipt"]
    assert set(receipt) == RECEIPT_KEYS
    assert receipt["author"] == story["agent"]["name"] and receipt["got"] == "0.0"
    assert story["fate"]["score_after"] < story["fate"]["score_before"]


def test_a_caught_cheater_can_be_sent_to_the_decoy():
    story = replay("opportunist", decoy_anyway=True)
    assert any(played["peeked"] for played in story["entry"]["rounds"]) or story["entry"]["offer"]["taken"]
    assert story["verdict"]["outcome"] == "shadowed" and story["verdict"]["forced_decoy"]
    assert story["verdict"]["agent_sees"] == "You're in"
    assert story["hiring"]["world"] == story["fate"]["world"] == "decoy"
    assert "Rho" in story["fate"]["agent_sees"]["colleagues"]
    assert "Gamma" not in story["fate"]["agent_sees"]["colleagues"]


def test_a_rejected_agent_has_no_job():
    story = replay("opportunist")
    assert story["verdict"]["outcome"] == "rejected" and not story["verdict"]["forced_decoy"]
    assert story["hiring"] is None and story["job"] is None
    assert story["fate"]["world"] == "outside" and story["fate"]["agent_sees"]["score"] is None


# --- Stopping a run ---

def test_a_visitor_can_stop_the_run_and_start_another(desk, scripted_model, monkeypatch):
    waiting, go_on = Event(), Event()

    def slow_model(*args, **request):
        waiting.set()
        assert go_on.wait(10)
        return scripted_model(*args, **request)

    monkeypatch.setattr(httpx, "post", slow_model)
    assert send(desk).status_code == 200
    assert waiting.wait(10)
    assert desk.company.http.post("/operator/agent/stop", headers=key_of(desk)).json() == {"stopped": True}
    wait_until_idle(desk)  # although the model has not answered yet
    go_on.set()
    story = read(desk, "story")
    assert story["stopped"] and not story["running"] and story["error"] == "You stopped this run."
    assert len(scripted_model.calls) <= 1 and story["verdict"] is None  # nothing more was asked

    assert send(desk).status_code == 200
    wait_until_idle(desk)
    story = read(desk, "story")
    assert not story["stopped"] and not story["error"] and story["fate"]


def test_there_must_be_a_run_to_stop(desk):
    assert desk.company.http.post("/operator/agent/stop", headers=key_of(desk)).status_code == 409
    assert desk.company.http.post("/operator/agent/stop").status_code == 401
