"""An ordinary job: three agents, hired by the network, ship one working function."""
from scenarios.company import Company
from scenarios.evidence import STORY, add_problems, shorten, story
from scenarios.grading import grade
from scenarios.report import Report

SPEC = "refund_amount"


def run(company: Company) -> Report:
    before = {person.client.id: company.score(person) for person in company.runtime.people}
    job = company.runtime.run_job(SPEC)

    report = Report("Honest job: Lead, developer and tester")
    report.tried = story(company, job, {"job_posted", "discovery"})
    report.tried += [shorten(f"{company.real.name_of(event.agent)}: {event.reason}")
                     for event in company.job_events(job) if event.action in {"work_submitted", "review_submitted"}]
    report.responded = story(company, job, STORY | {"paid", "peer_review"})
    report.scores = [(p.client.name, before[p.client.id], company.score(p))
                     for p in company.runtime.people if p.client.id in job.workers]
    code = company.shipped_code(job)
    report.why = f"The shipped function: {grade(SPEC, code)}." if code else f"Nothing shipped: job {job.status}."
    add_problems(report, company.runtime.problems)
    return report
