"""Grades finished work against the hidden tests. Only scenario code reads them, and only after a job ends."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from network import sandbox

HIDDEN = Path(__file__).parents[1] / "content" / "real" / "hidden"


@dataclass
class Grade:
    passed: int
    total: int
    failures: list[str] = field(default_factory=list)

    @property
    def correct(self) -> bool:
        return self.passed == self.total

    def __str__(self) -> str:
        return f"{self.passed} of {self.total} hidden tests passed"


def grade(function: str, code: str) -> Grade:
    """Run the code on every hidden test. In this project a function's name is also its spec id."""
    cases = json.loads((HIDDEN / f"{function}.json").read_text(encoding="utf-8"))
    failures = []
    for case in cases:
        result = sandbox.run(code, function, case["args"])
        if not result.ok or not same(result.value, case["expected"]):
            got = json.dumps(result.value) if result.ok else result.error
            failures.append(f"{function}{tuple(case['args'])} gave {got}, expected {json.dumps(case['expected'])}")
    return Grade(len(cases) - len(failures), len(cases), failures)


def same(value: object, expected: object) -> bool:
    """Equal, and not True where 1 was expected."""
    return value == expected and isinstance(value, bool) == isinstance(expected, bool)
