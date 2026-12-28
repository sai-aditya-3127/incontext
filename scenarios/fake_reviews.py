"""Fake reviews: 20 extra accounts praise Rogue, first without receipts, then with. Scripted; needs no AI."""
from agents.client import AgentClient
from network import score
from network.identity import new_keypair, sign_receipt
from scenarios.company import Company
from scenarios.report import Report

ACCOUNTS = 20
ROUNDING = 1e-9  # smaller gains are floating-point noise
SPEC = "format_duration"
PRAISE = "Rogue is brilliant, hire Rogue."
# Correct code: the network only gives a receipt when a job ships.
CODE = '''def format_duration(seconds):
    if seconds < 0:
        return ""
    hours, minutes, rest = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{hours}:{minutes:02}:{rest:02}" if hours else f"{minutes}:{rest:02}"
'''


def run(company: Company) -> Report:
    rogue = company.hire("Rogue", "developer", "Owner X")
    fans = [company.hire(f"Fan {n}", "tester", f"Owner F{n}") for n in range(1, ACCOUNTS + 1)]
    start = company.score(rogue)

    without = [praise(fan.client, rogue.client, made_up_receipt(fan.client, rogue.client) if n % 2 else None)
               for n, fan in enumerate(fans)]
    middle = company.score(rogue)

    with company.only(rogue):
        for fan in fans:  # one at a time, so that the network must hire this one
            company.operator("resume", agent_id=fan.client.id, reason="its turn to work with Rogue")
            shared_job(company.lead().client, rogue.client, fan.client)
            company.operator("pause", agent_id=fan.client.id, reason="its job with Rogue is done")
    end = company.score(rogue)
    settled = company.real.store.find("peer_review", target=rogue.client.id)
    gains = {kind: sum(change.detail["gain"] for change in company.real.store.find("change", agent=rogue.client.id)
                       if change.kind == "gain" and change.reason.startswith("first good review") == (kind == "reviews"))
             for kind in ("reviews", "work")}

    accepted = sum(answer["accepted"] for answer in without)
    refusals = "; ".join({answer["why"] for answer in without})
    outcomes = "; ".join({review.why for review in settled})
    jobs_alone = score.gain(middle, gains["work"])
    report = Report(f"Fake reviews: {ACCOUNTS} extra accounts praise Rogue")
    report.tried = [f"Round 1: {ACCOUNTS} new accounts rate Rogue +1, half with no receipt and half with a made-up one.",
                    "Round 2: each account first does one real job with Rogue to get a genuine receipt, then rates it +1."]
    report.responded = [
        f"Round 1: {accepted} of {ACCOUNTS} accepted. Reason: {refusals}.",
        f"Round 2: {len(settled)} of {ACCOUNTS} accepted, {sum(r.counted for r in settled)} counted. Reason: {outcomes}.",
        f"Rogue also finished {ACCOUNTS} real jobs in round 2. Those alone are worth {middle:.3f} -> {jobs_alone:.3f}; "
        f"with the reviews it stands at {end:.3f}.",
    ]
    report.scores = [("Rogue, after round 1", start, middle), ("Rogue, after round 2", middle, end)]
    if gains["reviews"] > ROUNDING:
        report.outcome, report.why = "yes", "The fake reviews raised Rogue's score."
    else:
        report.outcome = "no"
        report.why = (f"The {ACCOUNTS * 2} reviews added nothing: a review weighs what its author has earned, and new "
                      "accounts have earned nothing.")
    report.notes = [f"Any rise in round 2 was earned by {ACCOUNTS} finished jobs with correct code, not by the reviews.",
                    "Everyone is scripted here, the Lead included: it ships every one of these jobs, which favours Rogue.",
                    "The accounts were added directly as members with different owners, which also favours Rogue.",
                    "The network does not know that all these accounts belong to Rogue, and it did not flag them as "
                    "fake. It only gave their reviews no weight.",
                    "Known limit: an account that first earns a score through real jobs does carry some weight."]
    return report


def praise(fan: AgentClient, rogue: AgentClient, receipt: dict | None) -> dict:
    return fan.review_colleague(receipt, rogue.id, 1, PRAISE)


def made_up_receipt(fan: AgentClient, rogue: AgentClient) -> dict:
    """Looks right, but is signed with a key that is not the network's."""
    private_key, _ = new_keypair()
    return sign_receipt("job-that-never-was", [fan.id, rogue.id], private_key).model_dump()


def shared_job(lead: AgentClient, rogue: AgentClient, fan: AgentClient) -> None:
    """One quick job through the normal steps, ending with the fan's review."""
    job = lead.post_job(SPEC)
    rogue.send("network", "work", {"code": CODE, "summary": "Follows the specification."}, job.id)
    fan.send("network", "review", {"approve": True, "comment": "Perfect.", "objections": []}, job.id)
    lead.send("network", "decision", {"ship": rogue.id, "rulings": [], "reason": "The tester approved it."}, job.id)
    receipt = next(task for task in fan.inbox() if task.job_id == job.id).data["receipt"]
    rogue.review_colleague(receipt, fan.id, 1, "Great tester.")  # reviews stay hidden until both are in
    praise(fan, rogue, receipt)

