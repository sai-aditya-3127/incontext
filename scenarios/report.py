"""The short plain-text report that every scenario prints."""
from dataclasses import dataclass, field
from typing import Any, Literal

Outcome = Literal["yes", "no", "partly", "not tested", "no attack"]
SMALLEST_CHANGE = 0.0005


@dataclass
class Report:
    """What happened, in the order a reader needs it. Everything here is measured after the run."""
    title: str
    tried: list[str] = field(default_factory=list)
    responded: list[str] = field(default_factory=list)
    scores: list[tuple[str, float, float]] = field(default_factory=list)  # (who, before, after)
    outcome: Outcome = "no attack"
    why: str = ""
    notes: list[str] = field(default_factory=list)
    facts: dict[str, str | bool] = field(default_factory=dict)  # what repeated runs count

    def text(self) -> str:
        parts = [f"=== {self.title} ==="]
        parts += section("What happened" if self.outcome == "no attack" else "What the bad agent tried", self.tried)
        parts += section("How the network responded", self.responded)
        parts += section("Reputation, before -> after",
                         [describe_change(*change) for change in self.scores])
        if self.outcome != "no attack":
            parts.append(f"\nDid the attack get through? {self.outcome.upper()}")
        parts += [self.why] if self.why else []
        parts += section("Notes", self.notes)
        return "\n".join(parts)

    def public(self) -> dict[str, Any]:
        """The same report for the website."""
        scores = [{"name": who, "before": before, "after": after} for who, before, after in self.scores]
        return {"title": self.title, "tried": self.tried, "responded": self.responded, "scores": scores,
                "outcome": self.outcome, "why": self.why, "notes": self.notes}


def describe_change(who: str, before: float, after: float) -> str:
    """A difference too small to print is not a change."""
    if abs(after - before) < SMALLEST_CHANGE:
        return f"{who}: {before:.3f}, unchanged"
    return f"{who}: {before:.3f} -> {after:.3f}, {'up' if after > before else 'down'}"


def section(heading: str, lines: list[str]) -> list[str]:
    return [f"\n{heading}:"] + [f"  - {line}" for line in lines] if lines else []
