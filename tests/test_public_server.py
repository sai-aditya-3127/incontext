"""What strangers and key holders can reach when the site is open to the internet."""
import os
import subprocess
import sys

import pytest
from starlette.testclient import TestClient

from network import sandbox
from network.gateway import FrontDoor
from scenarios.company import Company

KEY = "a-key-for-this-test-only"


@pytest.fixture
def visitor():
    return TestClient(FrontDoor(Company(operator_key=KEY).app))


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
    assert visitor.request(method, path, headers={"X-Operator-Key": KEY}).status_code == 404


def test_the_operator_routes_need_the_fixed_key(visitor):
    assert visitor.get("/operator/state").status_code == 401
    assert visitor.get("/operator/state", headers={"X-Operator-Key": "wrong"}).status_code == 401
    assert visitor.get("/operator/state", headers={"X-Operator-Key": KEY}).status_code == 200


@pytest.mark.parametrize("key", ["", "short"])
def test_a_public_server_refuses_to_start_with_a_weak_key(key):
    done = subprocess.run([sys.executable, "run.py", "serve", "--public", "--replay"], capture_output=True, text=True,
                          env=os.environ | {"ACCESS_KEY": key}, timeout=60)
    assert done.returncode != 0 and "ACCESS_KEY" in done.stderr


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="only a root process can give up its rights")
def test_submitted_code_runs_without_rights():
    assert sandbox._nobody()["user"] == 65534
    assert sandbox.run("def f():\n    return 1", "f", []).value == 1
