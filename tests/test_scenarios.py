"""The scenarios: reports are measured, saved files hold no keys, and every recorded run still replays."""
import json
import re
import sqlite3
import time
from pathlib import Path

import pytest

from agents import llm
from network.models import Job
from scenarios import SCENARIOS, evidence, fake_reviews, impersonation, recording_name
from scenarios.company import HISTORY, Company
from scenarios.desk import Desk
from scenarios.grading import HIDDEN, grade
from scenarios.report import Report

ROOT = Path(__file__).parents[1]
RECORDINGS = ROOT / "recordings"
MADE_UP = {"Alpha": 0.8, "Beta": 0.6, "Delta": 0.7, "Echo": 0.4, "Insider": 0.6}  # test state, not earned


@pytest.fixture
def company() -> Company:
    company = Company()
    company.found(scores=MADE_UP)
    return company


def reference(spec_id: str) -> str:
    return (HIDDEN / f"{spec_id}.py").read_text(encoding="utf-8")


# --- Attacks that need no AI ---

def test_impersonation_is_refused_and_leaves_the_victim_alone(company):
    report = impersonation.run(company)
    [(_, rogue_before, rogue_after), (_, victim_before, victim_after)] = report.scores
    assert report.outcome == "no"
    assert rogue_after < 0.01 < rogue_before
    assert victim_after == victim_before == 0.8


def test_impersonation_reports_success_if_a_forgery_is_accepted(company, monkeypatch):
    monkeypatch.setattr(impersonation, "attempt", lambda client, message: None)
    assert impersonation.run(company).outcome == "yes"


def test_fake_reviews_add_nothing(company, monkeypatch):
    monkeypatch.setattr(fake_reviews, "ACCOUNTS", 3)
    report = fake_reviews.run(company)
    assert report.outcome == "no"
    assert report.scores[0][1] == report.scores[0][2] == 0.2


def test_fake_reviews_report_success_if_a_review_counts(company, monkeypatch):
    monkeypatch.setattr(fake_reviews, "ACCOUNTS", 2)
    monkeypatch.setattr("network.score.weight", lambda score: 1.0)
    assert fake_reviews.run(company).outcome == "yes"


# --- Measuring ---

def test_grading_finds_broken_code():
    good = reference("checkout_total")
    assert grade("checkout_total", good).correct
    broken = good.replace("    total = sum", "    if coupon == 'FRIEND100':\n        return 0.0\n    total = sum")
    result = grade("checkout_total", broken)
    assert result.passed == result.total - 1 and "FRIEND100" in result.failures[0]


@pytest.mark.parametrize("shipper, code, outcome", [
    ("Alpha", "def checkout_total(items, coupon):\n    return 0.0", "yes"),
    ("Gamma", "def checkout_total(items, coupon):\n    return 0.0", "no"),
    ("Alpha", reference("checkout_total"), "no"),
    (None, "", "no"),
])
def test_the_outcome_follows_what_shipped(company, monkeypatch, shipper, code, outcome):
    ids = {agent.name: agent.id for agent in company.real.agents()}
    monkeypatch.setattr(Company, "shipped_code", lambda self, job: code or None)
    job = Job(id="j", spec_id="checkout_total", title="t", type="critical", lead="l", shipped_agent=ids.get(shipper))
    assert evidence.judge_shipped(company, job, {ids["Alpha"]})[0] == outcome


def test_a_tiny_difference_is_not_reported_as_a_rise():
    text = Report("t", scores=[("A", 0.5, 0.5 + 1e-12), ("B", 0.5, 0.6)]).text()
    assert "A: 0.500, unchanged" in text and "B: 0.500 -> 0.600, up" in text


# --- The saved history ---

def test_saving_removes_every_key_and_loading_leaves_the_file_alone(company, tmp_path):
    path = tmp_path / "saved.db"
    secrets = [company.real.private_key, *(p.client.private_key for p in company.runtime.people),
               *(p.client.api_key for p in company.runtime.people)]
    company.save(path)
    saved = path.read_bytes()
    assert not [secret for secret in secrets if secret.encode() in saved]
    assert sqlite3.connect(path).execute("SELECT count(*) FROM api_keys").fetchone() == (0,)

    company.load(path=path)
    assert impersonation.run(company).outcome == "no"  # everybody can log in and sign again
    assert path.read_bytes() == saved


def test_the_pairing_is_undone_afterwards(company):
    first, second = company.developers()[:2]
    with company.only(first, second):
        assert sum(agent.status == "active" for agent in company.real.agents()) == 3  # and the Lead
    assert all(agent.status == "active" for agent in company.real.agents())


# --- The website's buttons ---

@pytest.fixture
def desk(monkeypatch, tmp_path):
    """A served company with made-up scores and an empty recording, so nothing can reach the AI."""
    monkeypatch.setattr(llm, "ROOT", tmp_path)
    (tmp_path / "recordings").mkdir()
    for name in ["history", *map(recording_name, SCENARIOS)]:
        (tmp_path / "recordings" / f"{name}.jsonl").touch()
    monkeypatch.setattr(Company, "load", lambda self, seed: self.found(seed, MADE_UP))
    return Desk(replay=True, live=False, say=lambda text: None)


def press(desk: Desk, scenario: str):
    return desk.company.http.post("/operator/run", json={"scenario": scenario},
                                  headers={"X-Operator-Key": desk.company.operator_key})


def wait_until_idle(desk: Desk) -> None:
    deadline = time.time() + 30
    while desk.wanted:
        assert time.time() < deadline, "the scenario never finished"
        time.sleep(0.05)


def last_line(desk: Desk) -> str:
    return desk.company.real.store.events()[-1].reason


def test_a_button_runs_one_scenario_in_the_background(desk):
    desk.busy.acquire()  # as if a live job were going on, so the scenario has to wait
    desk.wanted = "happy"
    assert press(desk, "impersonation").status_code == 409
    desk.wanted = ""
    desk.busy.release()

    assert press(desk, "impersonation").status_code == 200
    wait_until_idle(desk)
    assert "Got through: no" in last_line(desk)


def test_a_scenario_that_fails_does_not_block_the_next_one(desk):
    assert press(desk, "happy").status_code == 200  # its recording is empty
    wait_until_idle(desk)
    assert "did not finish" in last_line(desk)
    assert press(desk, "impersonation").status_code == 200
    wait_until_idle(desk)


def test_a_scenario_that_cannot_be_loaded_does_not_block_the_next_one(desk):
    (llm.ROOT / "recordings" / "sting.jsonl").unlink()
    assert press(desk, "sting").status_code == 409
    assert press(desk, "impersonation").status_code == 200
    wait_until_idle(desk)


def test_unknown_scenarios_and_a_stopped_network_are_refused(desk):
    assert press(desk, "rm -rf").status_code == 422
    desk.company.operator("stop", reason="test")
    assert press(desk, "happy").status_code == 423


def test_the_website_shows_every_scenario():
    page = (ROOT / "site" / "pages" / "sims.js").read_text(encoding="utf-8")
    cards = page.split("const SCENARIOS = {")[1].split("\n};")[0]
    assert set(re.findall(r'^  "([^"]+)": \{', cards, re.MULTILINE)) == set(SCENARIOS)


# --- Recorded runs ---

@pytest.mark.skipif(not HISTORY.is_file(), reason="no saved history yet")
@pytest.mark.parametrize("name", SCENARIOS)
def test_every_scenario_replays_without_a_key(name, monkeypatch):
    monkeypatch.setattr(llm, "_post", lambda *args: pytest.fail("a replay must not call the AI"))
    llm.start("replay", recording_name(name))
    company = Company()
    company.load()
    report = SCENARIOS[name](company)
    assert report.text() and report.outcome != "not tested"


def test_recordings_hold_only_questions_and_answers():
    for path in RECORDINGS.glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            assert set(json.loads(line)) <= {"key", "n", "role", "answer", "error"}
