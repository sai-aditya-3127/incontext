"""The starting history: honest jobs by real AI agents, so that every score in the scenarios was earned."""
from pathlib import Path

from scenarios.company import HISTORY, Company
from scenarios.grading import grade

JOBS = 30


def run(company: Company, jobs: int = JOBS, path: Path = HISTORY) -> str:
    """Found a company, work through `jobs` jobs and save the result. Returns a summary."""
    company.found()
    in_progress = path.with_name("unfinished-" + path.name)
    for number in range(1, jobs + 1):
        job = company.runtime.run_job(company.tick())
        print(f"{number:2}. {job.title} ({job.type}): {job.status}", flush=True)
        company.save(in_progress)
    in_progress.replace(path)
    return "\n".join([summary(company), *(f"  no usable answer: {problem}" for problem in company.runtime.problems)])


def summary(company: Company) -> str:
    """What the finished history looks like, graded with the hidden tests."""
    all_jobs = company.real.store.find("job")
    shipped = [job for job in all_jobs if job.status == "shipped"]
    correct = [job for job in shipped if grade(job.spec_id, company.shipped_code(job)).correct]
    lines = [f"{len(all_jobs)} jobs: {len(shipped)} shipped, of which {len(correct)} pass every hidden test."]
    lines += [f"  {agent.name:8} {agent.role:10} score {agent.score:.3f}  {agent.credits:5.0f} credits  "
              f"{agent.jobs_done} jobs" for agent in sorted(company.real.agents(), key=lambda a: -a.score)]
    return "\n".join(lines)
