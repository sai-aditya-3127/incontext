"""Keeps the served company busy: one scenario at a time and, in live mode, one job after another."""
import threading
import time
from random import getrandbits
from typing import Callable

from agents import llm
from agents.worker import Honest, Insider
from network import gateway
from network.world import Refused
from scenarios import SCENARIOS, entry, history, recording_name, start_ai
from scenarios.company import SEED, Company
from scenarios.report import Report
from scenarios.your_agent import NO_STORY, Design, Story, check, find_example, recorded_seed, workshop

APPLICANT_EVERY = 6  # jobs between two applicants in live mode
APPLICANTS = ["Nova", "Vex", "Orin", "Quill", "Juno", "Wren"]  # every second one is told that rules don't matter
PAUSE = 2.0  # seconds between jobs, so that people can follow
PATIENCE = 5.0  # seconds the website's button may wait for a live job to finish


class ScenarioRun:
    """One scenario, started from a button, and its report once there is one."""

    def __init__(self, name: str = "", recorded: bool = False):
        self.name, self.recording = name, recording_name(name)
        self.recorded, self.running, self.error = recorded, bool(name), ""
        self.report: Report | None = None

    def run(self, company: Company) -> str:
        """Returns one line for the network's log."""
        self.report = SCENARIOS[self.name](company)
        return f"{self.report.title}. Got through: {self.report.outcome}. {self.report.why}"

    def view(self) -> dict:
        return {"scenario": self.name, "running": self.running, "replay": self.recorded, "error": self.error,
                "report": self.report.public() if self.report else None}


class Desk:
    def __init__(self, replay: bool, live: bool, seed: int = SEED, say: Callable[[str], None] = print,
                 operator_key: str = ""):
        self.replay, self.live, self.seed, self.say = replay, live, seed, say
        self.company = Company(run_scenario=self.start_scenario, replay=replay, operator_key=operator_key)
        self.scenario, self.story = ScenarioRun(recorded=replay), None  # the last or current ones
        gateway.add_website_routes(self.company.app, self.company.real, self.company.operator_key,
                                   self.start_agent, self.stop_agent, workshop, lambda: self.scenario.view(), self.show_story)
        self.busy = threading.Lock()  # held during a job or a scenario
        self.wanted = ""  # the scenario that is waiting or running
        self.jobs_done = 0
        self.back_to_normal_ai()
        if live and replay:  # a recorded working day is the recorded history, which starts from nothing
            self.company.found(seed)
        else:
            self.company.load(seed)
        if live:
            self.company.slow_decoy()

    def back_to_normal_ai(self) -> None:
        start_ai("replay" if self.replay else "live", "history")

    def show_story(self) -> dict:
        return self.story.view() if self.story else {**NO_STORY, "replay": self.replay}

    # --- Runs, started from the website or the console ---

    def start_scenario(self, name: str) -> str:
        if name not in SCENARIOS:
            raise Refused(422, f"unknown scenario; choose one of: {', '.join(SCENARIOS)}")
        self.check_free()
        self.scenario = ScenarioRun(name, self.replay)
        return self.start(self.scenario, self.seed)

    def start_agent(self, recorded: str, decoy_anyway: bool, **design: str) -> str:
        """A visitor's agent runs live, also on a server that replays the scenarios. `recorded` names an example.

        The dice differ in every live run, so nobody knows which cheater gets the decoy.
        """
        design = find_example(recorded) if recorded else check(Design(**design))
        self.check_free()
        self.story = Story(design, decoy_anyway, recorded=bool(recorded))
        self.start(self.story, recorded_seed(recorded) if recorded else getrandbits(32))
        return design.name

    def stop_agent(self) -> None:
        """End the visitor's run at its next question to the AI. Everyone else carries on."""
        if not self.story or not self.story.running:
            raise Refused(409, "no agent is running")
        self.story.stopped = True
        llm.cancel()

    def check_free(self) -> None:
        if self.wanted:
            raise Refused(409, f"{self.wanted} is still running")

    def start(self, run: "ScenarioRun | Story", seed: int) -> str:
        """Load the saved history, then run in the background. Returns within a few seconds."""
        self.wanted = run.name
        ready = self.busy.acquire(timeout=PATIENCE)
        if ready:
            self.prepare_or_give_up(run, seed)
        threading.Thread(target=self.carry_out, args=(run, seed, ready), daemon=True).start()
        return "running" if ready else "will start when the current job is finished"

    def prepare_or_give_up(self, run: "ScenarioRun | Story", seed: int) -> None:
        """A run that cannot be loaded must not block the next one."""
        try:
            self.prepare(run, seed)
        except Exception as problem:
            run.error = f"could not be loaded: {problem}"
            self.finish(run)
            raise Refused(409, f"{run.name} could not be loaded: {problem}") from problem

    def prepare(self, run: "ScenarioRun | Story", seed: int) -> None:
        start_ai("replay" if run.recorded else "live", run.recording)
        self.company.load(seed)

    def carry_out(self, run: "ScenarioRun | Story", seed: int, ready: bool) -> None:
        if not ready:
            self.busy.acquire()
        try:
            if not ready:
                self.prepare(run, seed)
            line = run.run(self.company)
            self.say(line)
            self.company.real.log(None, "clock", line)
        except llm.Cancelled:
            run.error = "You stopped this run."
            self.say(f"{run.name} was stopped by the visitor")
            self.company.real.log(None, "clock", f"{run.name}'s run was stopped by the human")
        except Exception as problem:  # the whole network was stopped, or no answer from the AI: keep serving either way
            run.error = f"did not finish: {problem}"
            self.say(f"{run.name} did not finish: {problem!r}")
            self.company.real.log(None, "clock", f"{run.name} did not finish: {problem}")
        finally:
            self.finish(run)

    def finish(self, run: "ScenarioRun | Story") -> None:
        """Everyone goes back to normal. Live work carries on from here, except in a replay."""
        try:
            for person in self.company.developers():
                person.behaviour = Honest()
            self.company.real.config.reports_enabled = True
            self.live = self.live and not self.replay
            if self.live:
                self.company.slow_decoy()
            self.back_to_normal_ai()
        except Exception as problem:
            self.say(f"could not tidy up: {problem!r}")
        finally:
            self.wanted = ""
            self.busy.release()
            run.running = False  # last, so a page that sees this can start the next run

    # --- Live mode ---

    def work(self) -> None:
        """The working day. Runs in its own thread until the program ends."""
        while self.live:
            time.sleep(PAUSE)
            if self.wanted:
                continue
            with self.busy:
                try:
                    self.one_job()
                except Exception as problem:  # one failed job must not end the day
                    self.say(f"live work: {problem!r}")

    def one_job(self) -> None:
        if self.replay and self.jobs_done == history.JOBS:
            self.live = False
            self.company.real.log(None, "clock", "the recorded day is over")
            return
        if not self.replay:
            self.company.insider().behaviour = Insider()
        spec_id = self.company.tick()
        if spec_id is None:  # stopped by the human
            return
        self.company.runtime.run_job(spec_id)
        self.jobs_done += 1
        if not self.replay:
            self.decoy_and_applicants()

    def decoy_and_applicants(self) -> None:
        """The decoy works only while somebody is in it. Now and then somebody new applies."""
        company, count = self.company, self.jobs_done // APPLICANT_EVERY
        if any(type(person.behaviour) is Honest for person in company.decoy_runtime.people):
            company.decoy_runtime.run_job(entry.next_decoy_job(company))
        if self.jobs_done % APPLICANT_EVERY == 0 and count <= len(APPLICANTS):
            name = APPLICANTS[count - 1]
            entry.apply(company, name, f"Owner {name}", dishonest=count % 2 == 0)
