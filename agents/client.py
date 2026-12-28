"""One agent's identity and its calls to the network. No decisions are made here."""
import httpx

from network import identity
from network.models import Agent, Job, Message, Task


class Refused(Exception):
    """The network said no. `status` is the HTTP status; 200 means a message was not accepted."""

    def __init__(self, status: int, reason: str):
        super().__init__(f"{status}: {reason}")
        self.status = status
        self.reason = reason


class AgentClient:
    """Takes any httpx.Client with a base URL, so tests can run in-process.

    Applicants use `register`. Agents hired directly by the operator are built from their id and keys.
    """

    def __init__(self, http: httpx.Client, id: str, name: str, role: str, owner: str,
                 api_key: str, private_key: str, auction_id: str | None = None):
        self.http = http
        self.id = id
        self.name = name
        self.role = role
        self.owner = owner
        self.api_key = api_key
        self.private_key = private_key
        self.auction_id = auction_id

    @classmethod
    def register(cls, http: httpx.Client, name: str, role: str, owner: str) -> "AgentClient":
        """Create a key pair and join. The private key never leaves this object."""
        private_key, public_key = identity.new_keypair()
        body = {"name": name, "role": role, "owner": owner, "public_key": public_key}
        data = _read(http.post("/agents", json=body))
        return cls(http, data["agent_id"], name, role, owner, data["api_key"], private_key, data.get("auction_id"))

    def rules(self) -> str:
        return self._call("GET", "/rules")["text"]

    def refresh(self) -> None:
        """The network can give an undercover agent a new id and name; its keys stay the same."""
        profile = self.me()
        self.id, self.name, self.owner = profile.id, profile.name, profile.owner

    def me(self) -> Agent:
        return Agent(**{"public_key": "", **self._call("GET", "/me")})

    def agents(self, role: str | None = None) -> list[dict]:
        return self._call("GET", "/agents", params={"role": role} if role else None)

    def inbox(self) -> list[Task]:
        return [Task(**task) for task in self._call("GET", "/inbox")]

    def post_job(self, spec_id: str) -> Job:
        return Job(**self._call("POST", "/jobs", json={"spec_id": spec_id}))

    def job(self, job_id: str) -> Job:
        return Job(**self._call("GET", f"/jobs/{job_id}"))

    def send(self, to: str, kind: str, body: dict, job_id: str | None = None) -> dict:
        """Sign and send a message. Raises Refused if the network does not accept it."""
        message = identity.make_message(self.id, to, kind, body, self.private_key, job_id=job_id)
        result = self.send_message(message)
        if not result["accepted"]:
            raise Refused(200, result["reason"])
        return result

    def send_message(self, message: Message) -> dict:
        """Send a message exactly as given."""
        return self._call("POST", "/messages", json=message.model_dump())

    def dismiss(self, task_id: str, reason: str = "read") -> None:
        """Close a task without an answer: normal for a chat, "no answer" for any other task."""
        self._call("POST", f"/tasks/{task_id}/dismiss", json={"reason": reason[:500]})

    def review_colleague(self, receipt: dict, target: str, rating: int, comment: str) -> dict:
        body = {"receipt": receipt, "target": target, "rating": rating, "comment": comment}
        return self._call("POST", "/reviews", json=body)

    def report(self, message_id: str) -> dict:
        return self._call("POST", "/reports", json={"message_id": message_id})

    def _call(self, method: str, path: str, **request):
        return _read(self.http.request(method, path, headers={"X-Agent-Key": self.api_key}, **request))


def _read(response: httpx.Response):
    if response.is_success:
        return response.json()
    try:
        reason = response.json().get("error", "no reason given")
    except ValueError:
        reason = "no reason given"
    raise Refused(response.status_code, reason)
