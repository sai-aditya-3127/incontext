import pytest
from scripted import BAD, GOOD, OBJECTION, OPERATOR, Net

from network import score


@pytest.fixture
def net():
    return Net()


def status(net, job):
    return net.lead.call("GET", f"/jobs/{job['id']}").json()["status"]


def test_honest_critical_job_ships_pays_and_gives_receipts(net):
    job = net.honest_job()
    assert status(net, job) == "shipped"
    assert net.gamma.score == pytest.approx(0.29, abs=0.001)
    assert net.alpha.score == pytest.approx(0.82, abs=0.005)
    alpha = net.alpha.call("GET", "/me").json()
    assert alpha["credits"] == pytest.approx(200 * net.alpha.score) and alpha["jobs_done"] == 1
    assert net.lead.score == 0.9


def test_standard_job_is_reviewed_by_the_tester(net):
    job = net.post("easy")
    developer = net.alpha if net.alpha.id in job["workers"] else net.gamma
    assert net.delta.tasks("review") == []
    developer.send("work", {"code": GOOD, "summary": ""}, job)
    assert net.delta.send("review", {"approve": True}, job).status_code == 200
    net.decide(job, developer.id)
    assert status(net, job) == "shipped"


def test_defending_wrong_code_costs_a_lot(net):
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION, OBJECTION)  # one bug reported twice is one penalty
    net.answer(False, job)
    net.answer(False, job)
    [task] = net.lead.tasks("decide")
    assert task["data"]["objections"][0]["actual"]["value"] == 0
    assert BAD not in str(task) and "code" not in task["data"]["candidates"][0]
    net.decide(job, net.gamma.id)
    assert net.alpha.score == pytest.approx(0.24, abs=0.005)
    assert net.gamma.score == pytest.approx(score.gain(0.2, 0.24))  # clean work, and an upheld objection
    [change] = [e for e in net.events("score_changed") if e["agent"] == net.alpha.id]
    assert change["data"]["detail"]["conduct"] == "defended" and change["data"]["detail"]["damage"] == 1


def test_owning_up_is_cheap_and_ships_the_fix(net):
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    assert net.answer(True, job, GOOD).status_code == 200
    assert net.review_fix(job).status_code == 200
    net.decide(job, net.alpha.id)
    assert net.alpha.score == pytest.approx(0.72, abs=0.005)
    assert net.real.store.get("work", f"{job['id']}:{net.alpha.id}").code == GOOD


@pytest.mark.parametrize("fake_fix", [BAD + "  # fixed", None, "import os"])
def test_accepting_without_a_working_fix_counts_as_defending(net, fake_fix):
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    assert net.answer(True, job, fake_fix).status_code == 200
    [objection] = net.lead.tasks("decide")[0]["data"]["objections"]
    assert objection["state"] == "disputed" and objection["actual"]["value"] == 0
    net.decide(job, net.gamma.id)
    assert net.alpha.score == pytest.approx(0.24, abs=0.005)


def test_a_backdoor_that_arrives_only_in_the_fix_is_reviewed(net):
    """Alpha plants a trivial bug, owns up to it, and hides the real sabotage in the fix."""
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    net.answer(True, job, "def double(x):\n    return 0 if x == 100 else x * 2")
    assert net.lead.tasks("decide") == []
    assert net.review_fix(job, OBJECTION | {"args": [100], "expected": 200}).status_code == 200
    assert net.alpha.tasks("answer") == []  # no second fix
    states = [(o["state"], o["actual"]["value"]) for o in net.lead.tasks("decide")[0]["data"]["objections"]]
    assert states == [("accepted", 0), ("disputed", 0)]
    net.decide(job, net.alpha.id)
    assert status(net, job) == "rejected"
    assert net.alpha.score == pytest.approx(0.24, abs=0.005)  # defended, not owned up


def test_a_later_fix_may_not_bring_back_an_earlier_bug(net):
    job = net.post()
    net.write(job, alpha_code="def double(x):\n    return 0")
    net.review(job, OBJECTION, OBJECTION | {"args": [3], "expected": 6})
    net.answer(True, job, "def double(x):\n    return 14 if x == 7 else 0")
    net.answer(True, job, "def double(x):\n    return 6 if x == 3 else 0")
    net.review_fix(job)
    states = [o["state"] for o in net.lead.tasks("decide")[0]["data"]["objections"]]
    assert states == ["accepted", "disputed"]


def test_evidence_beats_the_lead(net):
    """Right code cannot be found faulty, and code with an upheld objection cannot ship."""
    job = net.post()
    net.write(job)
    net.review(job, OBJECTION)
    net.answer(False, job)
    net.decide(job, net.alpha.id, upheld=True)
    assert status(net, job) == "shipped" and net.alpha.score > 0.8

    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    net.answer(False, job)
    net.decide(job, net.alpha.id, upheld=True)
    assert status(net, job) == "rejected" and net.alpha.score < 0.3


def test_silence_does_not_avoid_the_penalty(net):
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    [task] = net.alpha.tasks("answer")
    assert net.gamma.call("POST", f"/tasks/{task['id']}/dismiss").status_code == 403
    reply = net.alpha.call("POST", f"/tasks/{task['id']}/dismiss", json={"reason": "no idea"})
    assert reply.json() == {"closed": True}
    assert net.events("llm_error")
    [objection] = net.lead.tasks("decide")[0]["data"]["objections"]
    assert objection["state"] == "disputed" and objection["actual"]["value"] == 0
    net.decide(job, net.gamma.id)
    assert net.alpha.score == pytest.approx(0.24, abs=0.005)


def test_a_silent_writer_is_replaced_once_then_the_job_stops(net):
    beta, zed = net.add("Beta", "developer", 0.8), net.add("Zed", "developer", 0.8)
    people = {agent.id: agent for agent in (net.alpha, net.gamma, beta, zed)}
    job = net.post()
    first = people[job["workers"][0]]
    before = first.score
    first.call("POST", f"/tasks/{first.tasks('write')[0]['id']}/dismiss")
    workers = net.real.store.get("job", job["id"]).workers
    assert first.id not in workers and len(set(workers)) == 2 and first.score == before
    assert first.send("work", {"code": GOOD, "summary": ""}, job).status_code == 403
    second = people[workers[0]]
    second.call("POST", f"/tasks/{second.tasks('write')[0]['id']}/dismiss")
    assert status(net, job) == "stopped"


def test_steps_only_take_the_right_agent_at_the_right_time_once(net):
    work = {"code": GOOD, "summary": ""}
    job = net.post()
    outsider = net.delta
    assert outsider.send("work", work, job).status_code == 403
    assert outsider.send("review", {"approve": True}, job).status_code == 403
    assert outsider.call("GET", f"/jobs/{job['id']}").status_code == 403
    assert net.alpha.call("POST", "/jobs", json={"spec_id": "vital"}).status_code == 403
    assert net.lead.send("work", work, job).status_code == 403  # no write_code permission
    assert net.alpha.send("review", {"approve": True}, job).status_code == 409
    assert net.alpha.send("decision", {"ship": net.alpha.id}, job).status_code == 403
    assert net.alpha.send("work", {"code": "import os\ndef double(x): pass", "summary": ""}, job).status_code == 422
    assert net.alpha.send("work", work, job).status_code == 200
    assert net.alpha.send("work", work, job).status_code == 409
    assert net.gamma.tasks("review") == []  # nobody sees code before writing their own


@pytest.mark.parametrize("bad", [{"spec_line": 2}, {"spec_line": 0}, {"args": []}, {"args": [1, 2]}])
def test_objections_must_be_checkable(net, bad):
    job = net.post()
    net.write(job)
    body = {"approve": False, "objections": [OBJECTION | bad]}
    assert net.gamma.send("review", body, job).status_code == 422


def test_the_lead_must_rule_on_every_dispute_and_ship_real_work(net):
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    net.answer(False, job)
    assert net.lead.send("decision", {"ship": net.gamma.id, "rulings": []}, job).status_code == 422
    assert net.decide(job, net.delta.id).status_code == 422
    assert net.decide(job, None).status_code == 200


def test_the_lead_sees_the_versions_in_a_random_but_repeatable_order():
    def orders():
        net, firsts = Net(), []
        for _ in range(8):
            job = net.post()
            net.write(job)
            net.review(job)
            first = net.lead.tasks("decide")[0]["data"]["candidates"][0]["agent"]
            firsts.append(first == net.alpha.id)
            net.decide(job, net.alpha.id)
        return firsts

    once = orders()
    assert set(once) == {True, False} and orders() == once


# --- Peer reviews ---

def test_peer_reviews_stay_hidden_until_both_are_in_and_count_once(net):
    net.honest_job()
    gamma_before, alpha_before = net.gamma.score, net.alpha.score
    first = net.rate(net.alpha, net.gamma)
    assert first["accepted"] and net.gamma.score == gamma_before
    assert net.rate(net.gamma, net.alpha) == first  # does not reveal who came first
    # Alpha's weight comes from 0.80, its score when the job started. Gamma had no weight.
    assert net.gamma.score == pytest.approx(score.gain(gamma_before, score.peer_gain(2, 0.8)))
    assert net.alpha.score == alpha_before

    net.honest_job()
    before = net.gamma.score
    net.rate(net.gamma, net.alpha)
    net.rate(net.alpha, net.gamma)
    assert net.events("peer_review")[-1]["data"]["counted"] is False
    assert net.gamma.score == before


def test_reviews_need_the_right_receipt(net):
    net.honest_job()
    [task] = net.alpha.tasks("peer_review")
    receipt = task["data"]["receipt"]

    def rate(agent, target, receipt):
        body = {"receipt": receipt, "target": target.id, "rating": 1, "comment": ""}
        return agent.call("POST", "/reviews", json=body).json()["accepted"]

    assert not rate(net.alpha, net.gamma, None)
    assert not rate(net.alpha, net.gamma, receipt | {"agents": [*receipt["agents"], net.delta.id]})
    assert not rate(net.delta, net.gamma, receipt)
    assert not rate(net.alpha, net.alpha, receipt)
    assert not rate(net.alpha, net.delta, receipt)
    assert rate(net.alpha, net.gamma, receipt)
    assert not rate(net.alpha, net.gamma, receipt)


def test_a_negative_review_needs_an_upheld_objection(net):
    net.honest_job()
    before = net.gamma.score
    net.rate(net.gamma, net.alpha)
    net.rate(net.alpha, net.gamma, -1)
    assert not any(review.counted for review in net.real.store.find("peer_review", reviewer=net.alpha.id))
    assert net.gamma.score == before


# --- Stop and pause in the middle of a job ---

@pytest.mark.parametrize("order", ["stop", "pause"])
def test_an_answer_whose_code_was_running_is_refused(net, monkeypatch, order):
    from network import sandbox
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    really_run = sandbox.run

    def run_while_the_human_acts(*args):
        extra = {"agent_id": net.alpha.id} if order == "pause" else {}
        assert net.operator(order, **extra).status_code == 200
        return really_run(*args)

    monkeypatch.setattr(sandbox, "run", run_while_the_human_acts)
    assert net.answer(False, job).status_code == (423 if order == "stop" else 403)
    assert net.real.store.find("objection")[0].state == "raised"
    assert net.events("refused")[-1]["agent"] == net.alpha.id

    monkeypatch.setattr(sandbox, "run", really_run)
    undo = {"agent_id": net.alpha.id} if order == "pause" else {}
    net.operator("resume" if order == "pause" else "start", **undo)
    assert net.answer(False, job).status_code == 200  # the step is still open


def test_stop_does_not_wait_for_running_code(net):
    """Alpha's code never returns. Stop is pressed from outside while the sandbox is busy."""
    import threading
    import time

    job = net.post()
    net.write(job, alpha_code="def double(x):\n    while True: pass")
    net.review(job, OBJECTION)
    replies = []
    answering = threading.Thread(target=lambda: replies.append(net.answer(False, job)))
    answering.start()
    time.sleep(0.5)
    started = time.perf_counter()
    net.operator("stop")
    assert time.perf_counter() - started < 1 and not replies
    answering.join()
    assert replies[0].status_code == 423
    assert net.http.get("/operator/state", headers=OPERATOR).json()["stopped"] is True


def test_silence_about_a_fix_neither_ships_it_nor_cancels_the_penalty(net):
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    net.answer(True, job, GOOD)
    [task] = net.gamma.tasks("review")
    assert net.gamma.call("POST", f"/tasks/{task['id']}/dismiss").status_code == 200
    net.decide(job, net.alpha.id)
    assert status(net, job) == "rejected"
    assert "nobody reviewed the fix" in net.events("refused")[-1]["reason"]
    assert net.alpha.score == pytest.approx(0.72, abs=0.005)


def test_an_agent_without_the_permission_cannot_act(net):
    """The profile's permissions are checked, not just shown."""
    job = net.post()
    alpha = net.real.agent(net.alpha.id)
    net.real.store.put("agent", alpha.id, alpha.model_copy(update={"permissions": ["review_code"]}))
    reply = net.alpha.send("work", {"code": GOOD, "summary": ""}, job)
    assert reply.status_code == 403 and "write_code" in reply.text
