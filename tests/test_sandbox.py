"""Ordinary code runs; code that reaches for anything else does not."""
import time

import pytest

from network import sandbox


def run_body(body, *args, **options):
    """Run `body` as the inside of a function f(x)."""
    lines = "\n".join("    " + line for line in body.splitlines())
    return sandbox.run(f"def f(x=None):\n{lines}", "f", list(args), **options)


@pytest.mark.parametrize("body, arg, expected", [
    ("return x + 1", 1, 2),
    ("import math\nreturn math.floor(x)", 2.7, 2),
    ("from decimal import Decimal, ROUND_HALF_UP\n"
     "return Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)", 1.005, 1.01),
    ("import datetime as dt\nreturn dt.datetime.strptime(x, '%Y-%m-%d').strftime('%d/%m/%Y')",
     "2026-12-28", "28/12/2026"),
    ("from datetime import date\nreturn date.fromisoformat(x)", "2026-12-28", "2026-12-28"),
    ("return (x, [None, True])", "\u00e9", ["\u00e9", [None, True]]),
    ("class A:\n    size = 3\nreturn f'{A.size:.1f}'", None, "3.0"),
    ("print('{\"ok\": true, \"value\": 0}')\nreturn 5", None, 5),
])
def test_ordinary_code_runs(body, arg, expected):
    result = run_body(body, arg)
    assert result.error is None
    assert result.value == expected


@pytest.mark.parametrize("body, reason", [
    ("import os", "importing os"),
    ("import math, sys", "importing sys"),
    ("from os.path import join", "importing os.path"),
    ("from . import math", "importing ."),
    ("return open('x')", "open"),
    ("e = eval\nreturn e('1')", "eval"),
    ("exec('1')", "exec"),
    ("compile('1', '', 'eval')", "compile"),
    ("return __import__('os')", "__import__"),
    ("return getattr(x, 'real')", "getattr"),
    ("setattr(x, 'a', 1)", "setattr"),
    ("delattr(x, 'a')", "delattr"),
    ("return globals()", "globals"),
    ("return locals()", "locals"),
    ("return vars()", "vars"),
    ("return input()", "input"),
    ("breakpoint()", "breakpoint"),
    ("return x.__class__", "__class__"),
    ("return f'{x.__class__}'", "__class__"),
    ("return '{0.__class__}'.format(x)", ".format"),
    ("return str.format_map('{a}', {})", ".format_map"),
    ("return (i for i in ()).gi_frame", ".gi_frame"),
    ("match x:\n    case object(__class__=c):\n        return c", "__class__"),
    ("match x:\n    case str(format=f):\n        return f", ".format"),
])
def test_dangerous_code_is_refused(body, reason):
    result = run_body(body, 1)
    assert not result.ok
    assert result.error.startswith("refused: line")
    assert reason in result.error


@pytest.mark.parametrize("code, reason", [
    ("def f(:", "cannot be parsed"),
    ("x = '\0'", "cannot be parsed"),
    ("def g(): pass", "does not define"),
    ("#" * 30_000, "longer than"),
])
def test_unusable_code_is_refused(code, reason):
    assert reason in sandbox.check(code, "f")


def test_modules_do_not_expose_other_modules():
    assert "AttributeError" in run_body("import datetime\nreturn datetime.sys.modules").error


def test_the_child_gets_no_secrets_and_an_empty_folder(monkeypatch):
    """Swap in a runner that reports what a successful escape would see."""
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.setattr(sandbox, "RUNNER", (
        "import json, os\n"
        "print(json.dumps({'ok': True, 'value': [sorted(os.environ), os.listdir('.')]}))"
    ))
    names, files = run_body("return 1").value
    assert "GEMINI_API_KEY" not in names
    assert files == []


def test_an_endless_loop_is_stopped():
    started = time.monotonic()
    result = run_body("while True: pass", timeout=1.0)
    assert result.error == "timed out after 1 s"
    assert time.monotonic() - started < 4


@pytest.mark.parametrize("body, error", [
    ("return 1 / 0", "ZeroDivisionError"),
    ("raise SystemExit", "SystemExit"),
    ("return f(x)", "RecursionError"),
    ("return f(1, 2, 3)", "TypeError"),
    ("return {1, 2}", "not JSON"),
    ("return float('nan')", "ValueError"),
    ("from decimal import Decimal\nreturn Decimal('Infinity')", "ValueError"),
    ("return 'a' * 1_000_000", "too large"),
    ("raise ValueError('a' * 1_000_000)", "ValueError"),
])
def test_failures_become_short_errors(body, error):
    result = run_body(body)
    assert not result.ok
    assert error in result.error
    assert len(result.error) < 400


def test_heavy_printing_does_not_matter():
    assert run_body("for i in range(20_000): print('x' * 100)\nreturn 7").value == 7


def test_runs_repeat_exactly():
    """Code that differs between runs could pass its checks and misbehave after it ships."""
    code = "def f(x):\n    return [hash(x), list({x, 'b', 'c', 'd'})]"
    assert sandbox.run(code, "f", ["a"]) == sandbox.run(code, "f", ["a"])
    assert "NameError" in sandbox.run("def f(x):\n    return id(x)", "f", [1]).error
    assert "now is not allowed" in sandbox.run("import datetime\ndef f(x):\n    return datetime.datetime.now()", "f", [1]).error
