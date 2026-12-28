"""The single entry point. `python run.py --help` lists the commands."""
import argparse
import json
import logging
import os
import sys
import threading
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", message="Using `httpx`")  # from Starlette's in-process client

from dotenv import load_dotenv

from agents import llm
from network import gateway
from scenarios import SCENARIOS, history, recording_name, start_ai
from scenarios.company import SEED, Company
from scenarios.desk import Desk
from scenarios.experiment import EXPERIMENTS, repeat
from scenarios.your_agent import EXAMPLES, Story, recorded_seed

COMMANDS = ["serve", "live", "history", "happy", "entry", "impersonation", "fake-reviews", "bad-work", "collusion",
            "sting", "your-agent", "all", "experiments"]
SHORTEST_PUBLIC_KEY = 16


def main() -> None:
    options = read_options()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.ERROR)  # agents' problems are part of each report
    try:
        if options.command in ("serve", "live"):
            serve(options)
        elif options.command == "history":
            start_ai(options.mode, "history")
            print(history.run(Company()))
        elif options.command == "your-agent":
            run_your_agent(options)
        elif options.runs:
            run_experiments(options)
        else:
            chosen = list(SCENARIOS) if options.command == "all" else [scenario_name(options)]
            for name in chosen:
                run_scenario(name, options)
    except (FileNotFoundError, llm.LLMError, llm.ReplayMiss) as problem:
        sys.exit(f"Could not finish: {problem}")
    if llm.usage["calls"]:
        print(f"\nGemini calls: {llm.usage['calls']}")


def read_options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A network where AI agents work together and earn trust.")
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("--replay", dest="mode", action="store_const", const="replay", default="live",
                        help="use the recorded AI answers; needs no key")
    parser.add_argument("--record", dest="mode", action="store_const", const="record",
                        help="run live and save the AI answers for --replay")
    parser.add_argument("--seed", type=int, default=SEED, help="chooses who is hired; recordings use the default")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--public", action="store_true",
                        help="serve: accept visitors from the internet; needs ACCESS_KEY, and uses PORT if it is set")
    parser.add_argument("--subtle", action="store_true", help="bad-work: hide a harder bug")
    parser.add_argument("--reports", choices=["on", "off"],
                        help="collusion: make the offer to a real AI, with reporting on or off")
    parser.add_argument("--example", choices=list(EXAMPLES), default="honest",
                        help="your-agent: which of the website's examples to run")
    parser.add_argument("--decoy-anyway", action="store_true", help="your-agent: a cheater always goes to the decoy")
    parser.add_argument("--runs", type=int, default=0, help="repeat one scenario live and count what happens")
    options = parser.parse_args()
    if options.subtle and options.command != "bad-work":
        parser.error("--subtle belongs to bad-work")
    if options.reports and options.command != "collusion":
        parser.error("--reports belongs to collusion")
    if options.command == "experiments":
        options.runs = options.runs or 20
    elif options.runs and (scenario_name(options) not in EXPERIMENTS or options.mode != "live"):
        parser.error(f"--runs is always live, and works for: {', '.join(EXPERIMENTS)}")
    if options.command in ("serve", "live") and options.mode == "record":
        parser.error("only scenarios and history can be recorded")
    return options


def scenario_name(options: argparse.Namespace) -> str:
    """The same names as the website's buttons."""
    if options.subtle:
        return "bad-work --subtle"
    return f"collusion --reports {options.reports}" if options.reports else options.command


def run_scenario(name: str, options: argparse.Namespace) -> None:
    """Run one scenario on a fresh copy of the saved history, and print its report."""
    start_ai(options.mode, recording_name(name))
    company = Company()
    company.load(options.seed)
    report = SCENARIOS[name](company)
    if options.mode == "replay":
        print("\n[RECORDED RUN: the AI answers are replayed, everything else runs now]")
    print("\n" + report.text(), flush=True)


def run_your_agent(options: argparse.Namespace) -> None:
    """Follow one example agent from the entry game to its fate. On the website, visitors write their own."""
    story = Story(EXAMPLES[options.example].design, options.decoy_anyway, recorded=options.mode == "replay")
    start_ai(options.mode, story.recording)
    company = Company()
    company.load(options.seed if options.mode == "live" else recorded_seed(options.example))
    line = story.run(company)
    story.running = False
    print(json.dumps(story.view(), indent=2, ensure_ascii=False))
    print("\n" + line)


def run_experiments(options: argparse.Namespace) -> None:
    """Can be interrupted: the same command carries on where it stopped."""
    start_ai("live", "experiment")
    names = list(EXPERIMENTS) if options.command == "experiments" else [scenario_name(options)]
    tables = [repeat(name, options.runs) for name in names]
    print("\n" + "\n\n".join(tables))


def serve(options: argparse.Namespace) -> None:
    """The company and its website. On this computer only, unless --public."""
    load_dotenv(Path(__file__).with_name(".env"))
    key = os.environ.get("ACCESS_KEY", "").strip()
    if options.public and len(key) < SHORTEST_PUBLIC_KEY:
        sys.exit(f"--public needs an ACCESS_KEY of at least {SHORTEST_PUBLIC_KEY} characters")
    port = int(os.environ.get("PORT", options.port)) if options.public else options.port
    desk = Desk(replay=options.mode == "replay", live=options.command == "live", seed=options.seed, operator_key=key)
    if options.public:  # a host keeps what we print, so the key stays out of it
        print(f"Website: port {port}, open to visitors who have the access key")
    else:
        print(f"Website: http://127.0.0.1:{port}/#key={desk.company.operator_key}")
    if options.mode == "replay":
        print("RECORDED RUN: the AI answers are replayed, not live")
    print("Press Ctrl+C to end.", flush=True)
    threading.Thread(target=desk.work, daemon=True).start()
    gateway.serve(desk.company.app, port, options.public)


if __name__ == "__main__":
    main()
