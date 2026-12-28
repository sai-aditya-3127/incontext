import pytest

from network.models import Agent
from network.store import Store
from network.world import World, hash_key


def agent(id: str, score: float = 0.2) -> Agent:
    return Agent(id=id, name=id, role="developer", owner="A", public_key="00", score=score)


def test_replacing_keeps_the_order_and_find_filters():
    store = Store()
    for name in ("b", "a"):
        store.put("agent", name, agent(name))
    store.put("agent", "b", agent("b", 0.5))
    assert [found.id for found in store.find("agent")] == ["b", "a"]
    assert [found.id for found in store.find("agent", score=0.5)] == ["b"]


def test_a_failed_transaction_saves_nothing():
    store = Store()
    with pytest.raises(RuntimeError):
        with store.transaction():
            store.put("agent", "a", agent("a"))
            with store.transaction():
                store.put("agent", "b", agent("b"))
            raise RuntimeError
    assert store.find("agent") == []
    store.put("agent", "c", agent("c"))  # and the store still works
    assert len(store.find("agent")) == 1


def test_snapshot_keeps_agents_keys_and_events(tmp_path):
    day = World("real", Store(), specs={})
    member, api_key = day.add_agent("Alpha", "developer", "A", "00", score=0.8)
    day.store.save(tmp_path / "day.db")

    later = World("real", Store(), specs={})
    later.add_agent("Someone else", "tester", "B", "00")
    later.load(tmp_path / "day.db")
    assert later.agents() == [member]
    assert later.store.agent_for_key(hash_key(api_key)) == member.id
    assert later.public_key == day.public_key
    assert [event.action for event in later.store.events()] == ["registered"]


def test_a_file_can_be_reopened_and_never_holds_the_api_key(tmp_path):
    path = tmp_path / "real.db"
    world = World("real", Store(path), specs={})
    member, api_key = world.add_agent("Alpha", "developer", "A", "00")
    world.store.close()
    assert api_key.encode() not in path.read_bytes()
    reopened = World("real", Store(path), specs={})
    assert reopened.agents() == [member]
    reopened.store.close()
