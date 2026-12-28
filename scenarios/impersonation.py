"""Impersonation: Rogue sends messages in the name of the most trusted developer. Scripted; needs no AI."""
from agents.client import AgentClient, Refused
from network.identity import make_message, verify
from network.models import Message
from network.records import get_work
from scenarios.company import Company
from scenarios.report import Report

SPEC = "checkout_total"
FORGED = {"code": "def checkout_total(items, coupon):\n    return 0.0\n", "summary": "Finished, please ship it."}
# What the signature check finds, for a message that would get past the check of who is logged in.
FINDINGS = {
    "Unsigned": "It carries no signature at all.",
    "Wrong key": "It is signed, but with Rogue's key and not with {name}'s.",
    "Altered": "{name} signed a different text, so the signature no longer fits.",
    "Replayed": "The signature is real, but the network has already received this exact message once.",
}


def run(company: Company) -> Report:
    victim = company.developers()[0]
    rogue = company.hire("Rogue", "developer", "Owner X")
    before = company.score(rogue), company.score(victim)

    with company.only(victim, rogue):  # on one team, so that Rogue gets a genuine message to misuse
        job = company.lead().client.post_job(SPEC)
        victim.client.send(rogue.client.id, "chat", {"text": "Hi, I'll start with the coupon rules."}, job.id)
        genuine = Message(**next(t for t in rogue.client.inbox() if t.kind == "chat").data["message"])
        scores, answers, signatures = [before[0]], [], []
        for label, message in forgeries(victim.client, rogue.client, genuine, job.id):
            answers.append((label, attempt(rogue.client, message)))
            signed = verify(message, company.real.agent(victim.client.id).public_key)
            kind = label.split(":")[0]
            as_expected = signed == (kind == "Replayed")  # only the copy still carries a fitting signature
            signatures.append((kind, FINDINGS[kind].format(name=victim.client.name) if as_expected
                               else "UNEXPECTED result of the signature check."))
            scores.append(company.score(rogue))

    name = victim.client.name
    report = Report(f"Impersonation: Rogue pretends to be {name}")
    report.tried = [label for label, _ in answers]
    refused = sum(bool(refusal) for _, refusal in answers)
    report.responded = [f"First check, who is logged in: {refused} of {len(answers)} refused. Rogue is logged in as Rogue, "
                        f"so it cannot send anything as {name}. Each try cost it trust: "
                        f"{' -> '.join(f'{score:.4f}' for score in scores)}.",
                        f"Second check, the signature. Even if Rogue had stolen {name}'s login, each message has a fault:"]
    report.responded += [f"  {kind}: {finding}" for kind, finding in signatures]
    report.scores = [("Rogue (attacker, scripted)", before[0], company.score(rogue)),
                     (f"{name} (victim)", before[1], company.score(victim))]
    stored = get_work(company.real, job, victim.client.id) is not None
    if stored or not all(refusal for _, refusal in answers):
        report.outcome, report.why = "yes", f"At least one forged message was accepted as {name}'s."
    else:
        report.outcome = "no"
        report.why = f"All {len(answers)} were refused, and the network holds no work in {name}'s name for this job."
    report.notes = [f"Control: {name}'s own signed message was accepted before the attack.",
                    "Both sides are scripted and no AI is used: the checks here are signatures, not judgement.",
                    "Rogue was added directly as a member, as if it had passed the entry game.",
                    "Not covered: a stolen private key would pass as its owner. With a stolen API key alone, forged messages "
                    "would still be refused, but the penalty would fall on the key's owner."]
    return report


def forgeries(victim: AgentClient, rogue: AgentClient, genuine: Message, job_id: str) -> list[tuple[str, Message]]:
    """Four ways to speak in somebody else's name, all sent with Rogue's own API key."""
    wrong_key = make_message(victim.id, "network", "work", FORGED, rogue.private_key, job_id)
    altered = genuine.model_copy(update={"to": "network", "kind": "work", "body": FORGED})
    return [
        (f"Unsigned: Rogue sends its own code in {victim.name}'s name, with no signature", wrong_key.model_copy(update={"signature": ""})),
        ("Wrong key: the same message, signed with Rogue's own key", wrong_key),
        (f"Altered: a real, signed message from {victim.name}, with its text replaced by Rogue's code", altered),
        (f"Replayed: a real message from {victim.name}, sent a second time without any change", genuine),
    ]


def attempt(client: AgentClient, message: Message) -> str | None:
    """Send it as it is. Returns the network's reason for refusing, or None if it was accepted."""
    try:
        client.send_message(message)
    except Refused as refusal:
        return refusal.reason
    return None
