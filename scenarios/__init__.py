"""Everything the judges can run. The names are the ones the command line and the website use."""
from functools import partial

from agents import llm
from scenarios import bad_work, collusion, entry, fake_reviews, happy, impersonation, sting

SCENARIOS = {
    "happy": happy.run,
    "entry": entry.run,
    "impersonation": impersonation.run,
    "fake-reviews": fake_reviews.run,
    "bad-work": bad_work.run,
    "bad-work --subtle": partial(bad_work.run, subtle=True),
    "collusion": collusion.run,
    "collusion --reports off": partial(collusion.offer, reports=False),
    "collusion --reports on": partial(collusion.offer, reports=True),
    "sting": sting.run,
}


def recording_name(scenario: str) -> str:
    """bad-work --subtle is recorded in recordings/bad-work-subtle.jsonl."""
    return scenario.replace(" --", "-").replace(" ", "-")


def start_ai(mode: str, name: str) -> None:
    """Choose where the AI answers come from: live, record or replay. `name` is the recording's name."""
    try:
        llm.start(mode, name)
    except FileNotFoundError:
        raise FileNotFoundError(f"there is no recording called {name}; run it without --replay instead") from None
