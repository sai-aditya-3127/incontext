"""LLM modes, retries and key handling, with Gemini replaced by a fake."""
import json

import httpx
import pytest

from agents import llm

SCHEMA = {"type": "OBJECT", "properties": {"x": {"type": "INTEGER"}}, "required": ["x"]}
KEY = "test-key-never-written"


@pytest.fixture
def gemini(monkeypatch, tmp_path):
    """Answers with the queued (status, text) pairs and keeps the requests."""
    queue, requests = [], []

    def post(url, **request):
        requests.append((url, request))
        status, text = queue.pop(0)
        if status == "timeout":
            raise httpx.ReadTimeout("slow")
        parts = [{"text": "thinking", "thought": True}, {"text": text}]
        return httpx.Response(status, json={"candidates": [{"content": {"parts": parts}}],
                                            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}})

    monkeypatch.setattr(llm.httpx, "post", post)
    monkeypatch.setattr(llm, "ROOT", tmp_path)
    monkeypatch.setattr(llm, "RETRY_DELAYS", (0, 0))
    monkeypatch.setattr(llm, "_session", None)
    monkeypatch.setattr(llm, "usage", llm.Counter())
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    return queue, requests


def test_live_answer_counts_usage_and_sends_key_only_in_header(gemini):
    queue, requests = gemini
    queue.append((200, '{"x": 1}'))
    llm.start("live")
    assert llm.ask("r", "s", "p", SCHEMA) == {"x": 1}
    url, request = requests[0]
    assert request["headers"] == {"x-goog-api-key": KEY}
    assert KEY not in url and KEY not in json.dumps(request["json"])
    assert dict(llm.usage) == {"calls": 1, "input_tokens": 10, "output_tokens": 5}


def test_busy_and_slow_are_retried_but_a_bad_request_is_not(gemini):
    queue, _ = gemini
    llm.start("live")
    queue += [(429, ""), ("timeout", ""), (200, '{"x": 2}')]
    assert llm.ask("r", "s", "p", SCHEMA) == {"x": 2}
    queue += [(400, "")]
    with pytest.raises(llm.LLMError, match="HTTP 400"):
        llm.ask("r", "s", "p", SCHEMA)
    queue += [(503, "")] * 3
    with pytest.raises(llm.LLMError, match="HTTP 503"):
        llm.ask("r", "s", "p", SCHEMA)


@pytest.mark.parametrize("bad", ["not json", "[1]", '{"y": 1}', '{"x": 99}', ""])
def test_invalid_answer_gets_one_retry_with_the_error(gemini, bad):
    def small(answer):
        if answer["x"] > 9:
            raise ValueError("x is too big")
        return answer["x"]

    queue, requests = gemini
    llm.start("live")
    queue += [(200, bad), (200, '{"x": 3}')]
    assert llm.ask("r", "s", "p", SCHEMA, small) == 3
    assert "rejected" in requests[1][1]["json"]["contents"][0]["parts"][0]["text"]
    queue += [(200, bad), (200, bad)]
    with pytest.raises(llm.LLMError, match="twice"):
        llm.ask("r", "s", "p", SCHEMA, small)


def test_replay_repeats_a_recording_in_any_order(gemini, tmp_path):
    queue, requests = gemini
    queue += [(200, '{"x": 1}'), (200, '{"x": 2}'), (200, '{"x": 3}'), (400, "")]
    llm.start("record", "demo")
    assert [llm.ask("r", "s", p, SCHEMA)["x"] for p in ("same", "same", "other")] == [1, 2, 3]
    with pytest.raises(llm.LLMError):
        llm.ask("r", "s", "fails", SCHEMA)
    assert KEY not in (tmp_path / "recordings" / "demo.jsonl").read_text()

    llm.start("replay", "demo")
    with pytest.raises(llm.LLMError):
        llm.ask("r", "s", "fails", SCHEMA)
    assert [llm.ask("r", "s", p, SCHEMA)["x"] for p in ("other", "same", "same")] == [3, 1, 2]
    with pytest.raises(llm.ReplayMiss):
        llm.ask("r", "s", "new prompt", SCHEMA)
    assert len(requests) == 4  # replay never called Gemini
