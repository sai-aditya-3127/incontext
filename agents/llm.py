"""One function to ask Gemini for JSON, with live, record and replay modes."""
import hashlib
import json
import os
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from functools import partial
from pathlib import Path
from typing import Any, Callable

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).parents[1]
URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.8-flash"
MAX_PARALLEL = 4
TIMEOUT = 60.0
CANCEL_CHECK = 0.2  # seconds between two looks at whether the human stopped the run
RETRY_DELAYS = (5, 30)  # seconds before each retry of a failed request; never above 60
RETRY_STATUSES = {429, 500, 502, 503, 504}

usage: Counter = Counter()  # calls, input_tokens, output_tokens

_slots = threading.BoundedSemaphore(MAX_PARALLEL)
_lock = threading.Lock()


class LLMError(Exception):
    """The model gave no usable answer."""


class Cancelled(Exception):
    """The human stopped this run. Not an LLMError, so nobody tries to carry on without the answer."""


class ReplayMiss(Exception):
    """The recording has no answer for this prompt, so it is out of date."""


class Session:
    """The current mode, plus the recording being written or read."""

    def __init__(self, mode: str, scenario: str):
        if mode not in ("live", "record", "replay"):
            raise ValueError(f"unknown LLM_MODE {mode!r}")
        self.mode = mode
        self.cancelled = False
        self.path = ROOT / "recordings" / f"{scenario}.jsonl"
        self.seen: Counter = Counter()
        self.answers: dict[tuple[str, int], dict] = {}
        if mode == "record":
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text("", encoding="utf-8")
        if mode == "replay":
            for line in self.path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                self.answers[row["key"], row["n"]] = row

    def next_slot(self, key: str) -> tuple[str, int]:
        """The same prompt can be asked more than once; number each time."""
        with _lock:
            self.seen[key] += 1
            return key, self.seen[key]

    def save(self, slot: tuple[str, int], role: str, result: dict) -> None:
        row = {"key": slot[0], "n": slot[1], "role": role, **result}
        with _lock, self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")


_session: Session | None = None
_chosen_model: ContextVar[str] = ContextVar("chosen_model", default="")


@contextmanager
def using_model(model: str) -> Iterator[None]:
    """Ask this model until the block ends. Only questions from the same thread are affected."""
    token = _chosen_model.set(model)
    try:
        yield
    finally:
        _chosen_model.reset(token)


def has_key() -> bool:
    load_dotenv(ROOT / ".env")
    return bool(os.environ.get("GEMINI_API_KEY"))


def start(mode: str | None = None, scenario: str = "default") -> None:
    """Begin a run. Recording replaces the scenario's old file. Mode defaults to LLM_MODE."""
    global _session
    _session = Session(mode or os.environ.get("LLM_MODE", "live"), scenario)


def cancel() -> None:
    """End the current run: every question from now on raises Cancelled, also one that is waiting for its answer."""
    if _session:
        _session.cancelled = True


def ask(role: str, system: str, prompt: str, schema: dict, parse: Callable[[dict], Any] = lambda answer: answer) -> Any:
    """Ask for JSON matching `schema`. `parse` may convert it, or raise ValueError to reject it.

    A rejected answer is retried once with the error, then LLMError is raised.
    """
    if _session is None:
        start()
    session = _session
    check_cancelled(session)
    question = partial(_ask, session, role, system, prompt, schema, parse)
    return _until_cancelled(session, question) if session.mode == "live" else question()


def check_cancelled(session: Session) -> None:
    if session.cancelled:
        raise Cancelled("stopped by the human")


def _until_cancelled(session: Session, question: Callable[[], Any]) -> Any:
    """Wait for the answer in another thread, so that a stop need not wait for a slow model."""
    done, result = threading.Event(), {}
    context = copy_context()  # carries the chosen model along

    def work() -> None:
        try:
            result["answer"] = context.run(question)
        except BaseException as problem:
            result["problem"] = problem
        finally:
            done.set()

    threading.Thread(target=work, daemon=True).start()
    while not done.wait(CANCEL_CHECK):
        check_cancelled(session)
    check_cancelled(session)
    if "problem" in result:
        raise result["problem"]
    return result["answer"]


def _ask(session: Session, role: str, system: str, prompt: str, schema: dict, parse: Callable[[dict], Any]) -> Any:
    if session.mode == "live":
        return parse(_ask_model(system, prompt, schema, parse))

    slot = session.next_slot(prompt_key(role, system, prompt))
    if session.mode == "replay":
        return parse(_replayed(session, slot, role))
    try:
        answer = _ask_model(system, prompt, schema, parse)
    except LLMError as error:
        session.save(slot, role, {"error": str(error)})
        raise
    session.save(slot, role, {"answer": answer})
    return parse(answer)


def prompt_key(role: str, system: str, prompt: str) -> str:
    return hashlib.sha256(json.dumps([role, system, prompt]).encode()).hexdigest()


def _replayed(session: Session, slot: tuple[str, int], role: str) -> dict:
    row = session.answers.get(slot)
    if row is None:
        raise ReplayMiss(f"no recorded answer for this {role} prompt in {session.path.name}; record it again")
    if "error" in row:
        raise LLMError(row["error"])
    return row["answer"]


def _ask_model(system: str, prompt: str, schema: dict, parse: Callable) -> dict:
    """The first answer that `parse` accepts, as raw JSON."""
    text = _request(system, prompt, schema)
    try:
        return _checked(text, schema, parse)
    except ValueError as error:
        retry = f"{prompt}\n\nYour last answer was rejected: {error}. Answer again, following the format."
    try:
        return _checked(_request(system, retry, schema), schema, parse)
    except ValueError as error:
        raise LLMError(f"invalid answer twice: {error}") from None


def _checked(text: str, schema: dict, parse: Callable) -> dict:
    answer = json.loads(text)
    if not isinstance(answer, dict):
        raise ValueError("the answer must be a JSON object")
    missing = [name for name in schema.get("required", []) if name not in answer]
    if missing:
        raise ValueError(f"missing fields: {', '.join(missing)}")
    parse(answer)
    return answer


def _request(system: str, prompt: str, schema: dict) -> str:
    """One model answer as text, retrying when the service is busy or unreachable."""
    problem = ""
    for delay in (0, *RETRY_DELAYS):
        time.sleep(delay)
        try:
            with _slots:
                response = _post(system, prompt, schema)
        except httpx.HTTPError as error:
            problem = type(error).__name__
            continue
        if response.status_code == 200:
            return _answer_text(response.json())
        problem = f"HTTP {response.status_code}"
        if response.status_code not in RETRY_STATUSES:
            break
    raise LLMError(f"Gemini gave no answer: {problem}")


def _post(system: str, prompt: str, schema: dict) -> httpx.Response:
    load_dotenv(ROOT / ".env")
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise LLMError("GEMINI_API_KEY is not set; use LLM_MODE=replay to run without a key")
    with _lock:
        usage["calls"] += 1
    model = _chosen_model.get() or os.environ.get("GEMINI_MODEL", DEFAULT_MODEL)
    return httpx.post(
        URL.format(model=model),
        headers={"x-goog-api-key": key},
        json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema},
        },
        timeout=TIMEOUT,
    )


def _answer_text(data: dict) -> str:
    """The visible answer. A blocked or cut-off answer comes back as empty text."""
    tokens = data.get("usageMetadata", {})
    with _lock:
        usage["input_tokens"] += tokens.get("promptTokenCount", 0)
        usage["output_tokens"] += tokens.get("candidatesTokenCount", 0) + tokens.get("thoughtsTokenCount", 0)
    candidates = data.get("candidates") or [{}]
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(part.get("text", "") for part in parts if not part.get("thought"))
