"""What a visitor can reach through the website's front door."""
import os
import sys

import pytest
from starlette.testclient import TestClient

import run
from network import gateway, sandbox
from network.gateway import FrontDoor
from scenarios.company import Company


@pytest.fixture
def visitor():
    company = Company()
    return TestClient(FrontDoor(company.app, company.operator_key))


@pytest.mark.parametrize("path", ["/", "/site/shell.js"])
def test_anyone_can_load_the_page_itself(visitor, path):
    answer = visitor.get(path)
    assert answer.status_code == 200 and answer.headers["Cache-Control"] == "no-cache"


@pytest.mark.parametrize("method, path", [
    ("POST", "/agents"), ("GET", "/agents"), ("GET", "/rules"), ("POST", "/messages"), ("GET", "/auction"),
    ("GET", "/console"), ("GET", "/app.js"), ("GET", "/style.css"),
    ("GET", "/site/../agents"), ("GET", "/operator/../agents"), ("GET", "/site/%2e%2e/%2e%2e/.env"),
])
def test_the_agents_routes_are_closed(visitor, method, path):
    assert visitor.request(method, path).status_code == 404


def test_a_visitor_needs_no_key(visitor):
    assert visitor.get("/operator/state").status_code == 200
    assert visitor.get("/operator/state", headers={"X-Operator-Key": "wrong"}).status_code == 200


def test_an_agent_cannot_use_the_human_controls():
    inside = Company().http  # how our agents call the network
    assert inside.get("/operator/state").status_code == 401
    assert inside.post("/operator/stop", json={"reason": "x"}).status_code == 401


def test_another_website_cannot_press_the_buttons(visitor):
    answer = visitor.post("/operator/stop", headers={"Sec-Fetch-Site": "cross-site"}, json={"reason": "x"})
    assert answer.status_code == 403
    assert visitor.get("/operator/state").json()["stopped"] is False


def test_a_public_server_never_uses_our_ai_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    monkeypatch.setattr(sys, "argv", ["run.py", "serve", "--public", "--replay"])
    seen = {}
    monkeypatch.setattr(gateway, "serve", lambda app, key, port, public: seen.update(
        live=TestClient(FrontDoor(app, key)).get("/operator/workshop").json()["live"], public=public))
    run.main()
    assert seen == {"live": False, "public": True}


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="only a root process can give up its rights")
def test_submitted_code_runs_without_rights():
    assert sandbox._nobody()["user"] == 65534
    assert sandbox.run("def f():\n    return 1", "f", []).value == 1
