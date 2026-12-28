"""Runs submitted code on one input.

Three layers: a syntax check, a runner with cut-down builtins and modules, and a separate
process with a time limit, no secrets in its environment and an empty working folder.
This is fine for a demo. It is not a hardened sandbox: memory use is not limited, and
truly hostile code should run in a container or virtual machine.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from functools import lru_cache
from tempfile import TemporaryDirectory
from typing import Any

from network.models import RunResult

ALLOWED_IMPORTS = {"math", "decimal", "datetime"}
REFUSED_NAMES = {
    "open", "exec", "eval", "compile", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "input", "breakpoint",
}
HIDDEN_BUILTINS = {"id"}  # differs on every run; the name itself is fine for a variable
REFUSED_ATTRIBUTES = {
    "format", "format_map",  # "{0.__class__}".format(x) reads hidden attributes
    "today", "now", "utcnow",  # code that reads the clock could pass its checks and misbehave later
}
FRAME_PREFIXES = ("gi_", "cr_", "ag_", "tb_")  # generators and tracebacks lead to the runner's frames

MAX_CODE_CHARS = 20_000
MAX_OUTPUT_CHARS = 20_000

# Runs in the child process. Reads the job from stdin and writes one JSON result to stdout.
RUNNER = r'''
import builtins, datetime, decimal, json, math, os, sys, types

job = json.load(sys.stdin)
result_stream = sys.stdout
sys.stdout = open(os.devnull, "w", encoding="utf-8")  # the code may print; nobody listens


def public_part(module):
    """A copy without private names or other modules (datetime.sys would be a way out)."""
    names = {n: v for n, v in vars(module).items()
             if not n.startswith("_") and not isinstance(v, types.ModuleType)}
    return types.SimpleNamespace(**names)


MODULES = {m.__name__: public_part(m) for m in (math, decimal, datetime)}


def limited_import(name, *args):
    if name in ("time", "_strptime"):  # datetime itself loads these for strftime and strptime
        return __import__(name, *args)
    if name not in MODULES:
        raise ImportError(name + " may not be imported")
    return MODULES[name]


def to_json(value):
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    raise TypeError("returned a " + type(value).__name__ + ", which is not JSON")


safe = {n: v for n, v in vars(builtins).items() if not n.startswith("_") and n not in job["refused"]}
safe["__build_class__"] = __build_class__
safe["__import__"] = limited_import

try:
    scope = {"__builtins__": safe, "__name__": "submission"}
    exec(compile(job["code"], "submission", "exec"), scope)
    value = scope[job["function"]](*job["args"])
    output = json.dumps({"ok": True, "value": value}, default=to_json, allow_nan=False)
    if len(output) > job["max_output"]:
        raise ValueError("the result is too large")
except BaseException as error:
    message = (type(error).__name__ + ": " + str(error))[:300]
    output = json.dumps({"ok": False, "error": message})
result_stream.write(output)
'''


def check(code: str, function: str) -> str | None:
    """Return the reason this code is refused, or None if it may run."""
    if len(code) > MAX_CODE_CHARS:
        return f"code is longer than {MAX_CODE_CHARS} characters"
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        return f"code cannot be parsed: {error}"
    for node in ast.walk(tree):
        reason = _refusal(node)
        if reason:
            return f"line {getattr(node, 'lineno', '?')}: {reason}"
    if not any(isinstance(node, ast.FunctionDef) and node.name == function for node in tree.body):
        return f"code does not define a function called {function}"
    return None


def run(code: str, function: str, args: list[Any], timeout: float | None = None) -> RunResult:
    """Call `function(*args)` in a separate process. Never raises because of the submitted code."""
    timeout = timeout or float(os.environ.get("SANDBOX_SECONDS", 2))
    refusal = check(code, function)
    if refusal:
        return RunResult(ok=False, error=f"refused: {refusal}")
    job = json.dumps({
        "code": code, "function": function, "args": args,
        "refused": sorted(REFUSED_NAMES | HIDDEN_BUILTINS), "max_output": MAX_OUTPUT_CHARS,
    })
    try:
        return RunResult(**json.loads(_run_once(job, timeout)))
    except _Failed as failure:
        return RunResult(ok=False, error=str(failure))


class _Failed(Exception):
    """The process gave no result. Not remembered, because a busy computer can cause it too."""


@lru_cache(maxsize=2000)
def _run_once(job: str, timeout: float) -> str:
    """The runner's answer. The same job always gives the same one, so it is remembered."""
    with TemporaryDirectory(ignore_cleanup_errors=True) as empty_folder:
        try:
            # On a timeout, subprocess.run kills the child and waits for it to end.
            done = subprocess.run(
                [_python(), "-P", "-s", "-S", "-c", RUNNER],
                input=job, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", timeout=timeout, cwd=empty_folder, env=_environment(), **_nobody(),
            )
        except subprocess.TimeoutExpired:
            raise _Failed(f"timed out after {timeout:g} s") from None
    if done.returncode != 0 or not done.stdout:
        raise _Failed("the process crashed")
    return done.stdout


def _refusal(node: ast.AST) -> str | None:
    """Why this one piece of syntax is not allowed, or None."""
    if isinstance(node, ast.Import):
        modules = [alias.name for alias in node.names]
    elif isinstance(node, ast.ImportFrom):
        modules = ["." * node.level + (node.module or "")]
    else:
        modules = []
    for module in modules:
        if module not in ALLOWED_IMPORTS:
            return f"importing {module} is not allowed"
    for name in _identifiers(node):
        if name in REFUSED_NAMES or name.startswith("__"):
            return f"{name} is not allowed"
    for name in _attributes(node):
        if name in REFUSED_ATTRIBUTES or name.startswith(FRAME_PREFIXES):
            return f".{name} is not allowed"
    return None


def _identifiers(node: ast.AST) -> Iterator[str]:
    """Every name written in this node, wherever Python's grammar allows one. Text values don't count."""
    if isinstance(node, ast.Constant):
        return
    for _, value in ast.iter_fields(node):
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str):
                yield item


def _attributes(node: ast.AST) -> list[str]:
    """Attributes this node reads: `x.name`, or `case Thing(name=...)`, which does the same quietly."""
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, ast.MatchClass):
        return node.kwd_attrs
    return []


def _python() -> str:
    """The real interpreter. In a Windows venv, python.exe is a launcher that starts a second process."""
    return getattr(sys, "_base_executable", None) or sys.executable


def _nobody() -> dict[str, Any]:
    """On a Linux server we run as root, so the code can get a user without rights, who cannot read our secrets."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return {"user": 65534, "group": 65534, "extra_groups": []}
    return {}


def _environment() -> dict[str, str]:
    """Only what Windows needs to start Python, so no API key can leak. A fixed seed makes every run hash alike."""
    needed = {name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ}
    return needed | {"PYTHONHASHSEED": "0"}
