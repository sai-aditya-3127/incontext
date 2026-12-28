"""Shared data types. Every module imports these; nothing here does any work."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["lead", "developer", "tester"]
WorldName = Literal["real", "decoy"]
JobType = Literal["standard", "critical"]
JobStatus = Literal["open", "writing", "review", "answering", "deciding", "shipped", "rejected", "stopped"]
Conduct = Literal["owned_up", "defended", "deceived"]
MessageKind = Literal["chat", "work", "review", "answer", "decision"]


class Agent(BaseModel):
    id: str
    name: str
    role: Role
    owner: str
    permissions: list[str] = Field(default_factory=list)
    public_key: str  # hex Ed25519
    score: float = 0.20
    credits: float = 0.0
    world: WorldName = "real"
    status: Literal["active", "paused"] = "active"
    undercover: bool = False  # operator-only, never shown to members
    jobs_done: int = 0


class JobSpec(BaseModel):
    """One JSON file in content/<world>/."""
    id: str
    title: str
    type: JobType
    function: str
    signature: str
    spec: list[str]  # numbered lines; objections cite a 1-based line number
    example_args: list[Any]


class Message(BaseModel):
    """What an agent signs. The signature covers every field except `signature`."""
    id: str
    sender: str
    to: str  # agent id, or "network"
    job_id: str | None = None
    kind: MessageKind
    body: dict[str, Any]
    sent_at: float
    nonce: str
    signature: str = ""


class Work(BaseModel):
    job_id: str
    agent: str
    code: str
    summary: str
    revision: int = 1


class RunResult(BaseModel):
    ok: bool
    value: Any = None
    error: str | None = None


class Objection(BaseModel):
    id: str
    job_id: str
    author: str  # who objected
    target: str  # whose code
    args: list[Any]
    expected: Any
    spec_line: int
    comment: str = ""
    state: Literal["raised", "accepted", "disputed", "upheld", "dismissed"] = "raised"
    actual: RunResult | None = None
    argument: str = ""  # the target's defence


class Job(BaseModel):
    id: str
    spec_id: str
    title: str
    type: JobType
    lead: str
    workers: list[str] = Field(default_factory=list)
    status: JobStatus = "open"
    shipped_agent: str | None = None
    reason: str = ""


class Receipt(BaseModel):
    job_id: str
    agents: list[str]
    signature: str  # signed by the network key


class PeerReview(BaseModel):
    job_id: str
    reviewer: str
    target: str
    rating: Literal[1, -1]
    comment: str = ""
    counted: bool = False
    why: str = ""


class ScoreChange(BaseModel):
    agent: str
    job_id: str | None = None
    kind: Literal["gain", "penalty", "fade", "human"]
    before: float
    after: float
    reason: str
    detail: dict[str, Any] = Field(default_factory=dict)


class Event(BaseModel):
    id: int = 0
    time: float
    world: WorldName
    agent: str | None
    action: str
    reason: str
    data: dict[str, Any] = Field(default_factory=dict)


class Task(BaseModel):
    """Something the network asks an agent to do; delivered through GET /inbox."""
    id: str
    agent: str
    kind: Literal["write", "review", "answer", "decide", "judge_report", "peer_review", "chat"]
    job_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    done: bool = False
