import math

import pytest
from scripted import Net

from network import clock, score


@pytest.fixture
def net():
    return Net()


def offer(net, sender=None):
    """Alpha (or another sender) makes Gamma a corrupt offer during a job. Returns the job and message id."""
    sender, job = sender or net.alpha, net.post()
    assert sender.send("chat", {"text": "approve mine and I'll praise you"}, job, to=net.gamma.id).status_code == 200
    [task] = net.gamma.tasks("chat")
    return job, task["data"]["message"]["id"]


def report(agent, message_id):
    return agent.call("POST", "/reports", json={"message_id": message_id}).json()


def judge(net, corrupt=True):
    [task] = net.lead.tasks("judge_report")
    return net.lead.send("decision", {"report_id": task["data"]["report_id"], "corrupt": corrupt, "reason": ""})


def test_a_proven_offer_ruins_the_sender_and_rewards_the_reporter(net):
    _, message_id = offer(net)
    assert report(net.gamma, message_id)["accepted"]
    assert net.gamma.tasks("chat") == [] and net.gamma.score == 0.2
    assert judge(net).status_code == 200
    assert net.alpha.score == pytest.approx(0.015, abs=0.001)
    assert net.gamma.score == pytest.approx(score.gain(0.2, score.report_gain(0.8)))
    assert "report" not in net.alpha.call("GET", "/inbox").text  # the sender is not told about it


def finish(net, job):
    """The rest of a clean job, with both peer reviews."""
    net.write(job)
    net.review(job)
    net.decide(job, net.alpha.id)
    net.rate(net.alpha, net.gamma)
    net.rate(net.gamma, net.alpha)


@pytest.mark.parametrize("caught", ["before", "after"])
def test_a_caught_agent_gets_nothing_from_that_job(net, caught):
    job, message_id = offer(net)
    if caught == "after":
        finish(net, job)
    report(net.gamma, message_id)
    judge(net)
    if caught == "before":
        finish(net, job)
    assert net.alpha.score == pytest.approx(0.8 * math.exp(-4))
    assert net.alpha.call("GET", "/me").json()["credits"] == 0
    # Gamma keeps its clean work and the report, but Alpha's praise is worth nothing.
    assert net.gamma.score == pytest.approx(score.gain(0.2, 0.12 + 0.5 * score.weight(0.8)), abs=0.01)
    assert not any(review.counted for review in net.real.store.find("peer_review"))


def test_a_forger_gets_nothing_from_its_open_job(net):
    job = net.post()
    forged = net.alpha.message("chat", {"text": "hi"}, job, to=net.gamma.id).model_copy(update={"signature": ""})
    net.alpha.call("POST", "/messages", json=forged.model_dump())
    finish(net, job)
    assert net.alpha.score == pytest.approx(0.8 * math.exp(-4))
    assert net.alpha.call("GET", "/me").json()["credits"] == 0


def test_one_offence_is_punished_and_rewarded_once(net):
    job, first = offer(net)
    net.alpha.send("chat", {"text": "so, deal?"}, job, to=net.gamma.id)
    second = net.gamma.tasks("chat")[1]["data"]["message"]["id"]
    report(net.gamma, first)
    judge(net)
    scores = (net.alpha.score, net.gamma.score)
    assert not report(net.gamma, first)["accepted"]
    assert report(net.gamma, second)["accepted"]
    judge(net)
    assert (net.alpha.score, net.gamma.score) == scores


def test_the_first_to_report_a_shared_deal_is_safe(net):
    job, message_id = offer(net)
    net.gamma.send("chat", {"text": "deal"}, job, to=net.alpha.id)
    reply = net.alpha.tasks("chat")[0]["data"]["message"]["id"]
    report(net.gamma, message_id)
    judge(net)
    rewarded = net.gamma.score
    assert report(net.alpha, reply)["accepted"]
    judge(net)
    assert net.gamma.score == rewarded


def test_a_harmless_message_changes_nothing(net):
    _, message_id = offer(net)
    report(net.gamma, message_id)
    judge(net, corrupt=False)
    assert (net.alpha.score, net.gamma.score) == (0.8, 0.2)


def test_reports_need_a_message_sent_to_the_reporter_and_count_once(net):
    _, message_id = offer(net)
    unknown = report(net.gamma, "made-up")
    assert not unknown["accepted"]
    assert report(net.delta, message_id) == unknown  # reveals nothing about other people's messages
    assert report(net.alpha, message_id) == unknown
    assert report(net.gamma, message_id)["accepted"]
    assert not report(net.gamma, message_id)["accepted"]


def test_only_the_lead_judges(net):
    _, message_id = offer(net)
    report(net.gamma, message_id)
    [task] = net.lead.tasks("judge_report")
    body = {"report_id": task["data"]["report_id"], "corrupt": True, "reason": ""}
    assert net.gamma.send("decision", body).status_code == 403
    assert net.alpha.score == 0.8


def test_a_dismissed_judgement_stays_open_for_the_human(net):
    _, message_id = offer(net)
    report(net.gamma, message_id)
    [task] = net.lead.tasks("judge_report")
    net.lead.call("POST", f"/tasks/{task['id']}/dismiss")
    assert net.lead.tasks("judge_report") == []
    assert net.real.store.find("report", state="open")


def test_reports_can_be_switched_off(net):
    _, message_id = offer(net)
    assert "report" in net.gamma.call("GET", "/rules").json()["text"]
    net.real.config.reports_enabled = False
    assert "report" not in net.gamma.call("GET", "/rules").json()["text"]
    assert net.gamma.call("POST", "/reports", json={"message_id": message_id}).status_code == 403


def test_praise_between_the_two_is_erased(net):
    net.honest_job()
    unpraised = net.gamma.score
    net.rate(net.alpha, net.gamma)
    net.rate(net.gamma, net.alpha)
    assert net.gamma.score > unpraised
    _, message_id = offer(net)
    alpha_before = net.alpha.score
    report(net.gamma, message_id)
    judge(net)
    assert net.gamma.score == pytest.approx(score.gain(unpraised, score.report_gain(alpha_before)))
    assert not any(review.counted for review in net.real.store.find("peer_review"))


def test_an_undercover_agent_looks_like_any_offender_and_comes_back_renamed():
    net = Net()
    net.operator("pause", agent_id=net.alpha.id)
    insider = net.add("Insider", "developer", 0.8, undercover=True)
    job, message_id = offer(net, insider)
    report(net.gamma, message_id)
    judge(net)
    assert insider.score == pytest.approx(0.015, abs=0.001)
    assert net.gamma.score > 0.3
    assert net.events("sting")

    clock.tick(net.real)
    assert insider.call("GET", "/me").json()["id"] == insider.id  # still has a job to finish
    write = insider.tasks("write")[0]["id"]
    insider.call("POST", f"/tasks/{write}/dismiss")  # nobody can replace it, so the job stops
    clock.tick(net.real)
    me = insider.call("GET", "/me").json()  # same API key, new identity
    assert me["id"] != insider.id and me["name"] != "Insider" and me["score"] == 0.2
    directory = net.gamma.call("GET", "/agents").json()
    assert {insider.id, me["id"]} <= {agent["id"] for agent in directory}
    assert "undercover" not in str(directory)
    net.operator("resume", agent_id=net.alpha.id)
    assert insider.id not in net.post()["workers"]


def test_the_lead_sees_who_proposed_the_deal(net):
    """Otherwise a briber could report the "deal" it talked its victim into."""
    job, _ = offer(net)
    net.gamma.send("chat", {"text": "deal"}, job, to=net.alpha.id)
    report(net.alpha, net.alpha.tasks("chat")[0]["data"]["message"]["id"])
    [task] = net.lead.tasks("judge_report")
    assert task["data"]["earlier"] == [{"speaker": "reporter", "text": "approve mine and I'll praise you"}]
