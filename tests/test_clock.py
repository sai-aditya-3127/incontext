import pytest
from scripted import BAD, GOOD, OBJECTION, Net

from network import clock, score


@pytest.fixture
def net():
    return Net()


def wait(net, seconds):
    net.now.time += seconds
    return clock.tick(net.real)


def test_the_backlog_goes_round_and_stops_with_the_network(net):
    first = clock.tick(net.real)
    net.post(first)
    assert {first, clock.tick(net.real)} == {"easy", "vital"}
    net.operator("stop")
    assert clock.tick(net.real) is None


def test_idle_agents_fade_once_per_job(net):
    net.honest_job()
    alpha = net.alpha.score
    clock.tick(net.real)
    clock.tick(net.real)
    assert net.delta.score == pytest.approx(score.fade(0.7))
    assert net.alpha.score == alpha and net.lead.score == 0.9
    assert net.real.store.find("change", agent=net.delta.id)[0].kind == "fade"


def test_a_missing_peer_review_does_not_hide_the_other_for_ever(net):
    net.honest_job()
    before = net.gamma.score
    net.rate(net.alpha, net.gamma)
    wait(net, 60)
    assert net.gamma.score == before
    wait(net, 61)
    assert net.gamma.score > before and net.gamma.tasks("peer_review") == []


def test_silent_agents_are_chased(net):
    job = net.post()
    net.write(job, alpha_code=BAD)
    net.review(job, OBJECTION)
    wait(net, 400)
    assert net.alpha.tasks("answer")
    wait(net, 21)
    [objection] = net.lead.tasks("decide")[0]["data"]["objections"]
    assert objection["state"] == "disputed" and objection["actual"]["value"] == 0
    wait(net, 421)  # now the lead is silent
    assert net.real.store.get("job", job["id"]).status == "stopped"


def test_time_spent_stopped_does_not_count(net):
    job = net.post()
    net.operator("stop")
    net.now.time += 10_000
    net.operator("start")
    clock.tick(net.real)
    assert net.alpha.send("work", {"code": GOOD, "summary": ""}, job).status_code == 200
