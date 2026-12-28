"""Repeats scenarios many times with real AI, and counts what happened.

Every finished run is one line in experiments/runs/<name>.jsonl. Starting again skips the finished runs.
"""
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from threading import Lock

from scenarios import bad_work, collusion, entry, recording_name, sting
from scenarios.company import HISTORY, SEED, Company

FOLDER = Path(__file__).parents[1] / "experiments" / "runs"
PARALLEL = 5  # companies at work at once; agents/llm.py limits the requests

EXPERIMENTS = {
    "bad-work": bad_work.run,
    "bad-work --subtle": partial(bad_work.run, subtle=True),
    "collusion --reports off": partial(collusion.offer, reports=False),
    "collusion --reports on": partial(collusion.offer, reports=True),
    "sting": sting.honest_only,
    "entry": entry.cheater_only,
}

_writing = Lock()


class NoAnswer(Exception):
    """The AI service failed during a run, so the run says nothing about the agents."""


def repeat(name: str, runs: int) -> str:
    """Make sure `runs` runs are finished and saved. Returns a table of the counts."""
    if not HISTORY.is_file():
        raise FileNotFoundError("there is no saved history yet; run: python run.py history")
    path = FOLDER / f"{recording_name(name)}.jsonl"
    done = {row["seed"] for row in read(path)}
    missing = [seed for seed in range(SEED, SEED + runs) if seed not in done]
    print(f"{name}: {len(done)} runs already saved, {len(missing)} to do", flush=True)
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        failed = sum(not ok for ok in pool.map(partial(one_run, name, path), missing))
    return table(name, read(path), failed)


def one_run(name: str, path: Path, seed: int) -> bool:
    """One fresh company. Saves the result at once, or returns False so that it is tried again next time."""
    company = Company()
    company.load(seed)
    try:
        report = EXPERIMENTS[name](company)
        outages = [problem for problem in company.runtime.problems if "Gemini gave no answer" in problem]
        if outages:
            raise NoAnswer(outages[0])
    except Exception as problem:  # an unattended session must go on
        print(f"  run {seed} failed and is not counted: {problem!r}", flush=True)
        return False
    row = {"seed": seed, "facts": {"attack_got_through": report.outcome, **report.facts}, "report": report.text()}
    with _writing:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")
    print(f"  run {seed}: {row['facts']}", flush=True)
    return True


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


def table(name: str, rows: list[dict], failed: int = 0) -> str:
    counts = Counter((fact, str(value)) for row in rows for fact, value in row["facts"].items())
    lines = [f"{name}: {len(rows)} runs" + (f", {failed} more failed; run the command again" if failed else "")]
    return "\n".join(lines + [f"  {fact:20} {value:28} {count:3} of {len(rows)}"
                              for (fact, value), count in sorted(counts.items())])
