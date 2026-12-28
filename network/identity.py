"""Who sent this? Ed25519 keys, signed messages and receipts, and replay protection."""
from __future__ import annotations

import json
import secrets
import time
from threading import Lock
from typing import Any
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from network.models import Message, MessageKind, Receipt

MAX_AGE_SECONDS = 120

# Reasons given by ReplayGuard. A replay is an attack; bad timing can be an honest accident.
REPLAYED = "replayed: this message was already received"
BAD_TIME = f"sent_at is more than {MAX_AGE_SECONDS} s away from the network's clock"


def new_keypair() -> tuple[str, str]:
    """Return (private_hex, public_hex)."""
    key = Ed25519PrivateKey.generate()
    return key.private_bytes_raw().hex(), key.public_key().public_bytes_raw().hex()


def canonical(msg: Message) -> bytes:
    """The exact bytes that get signed: every field except the signature, as sorted JSON."""
    return _sorted_json(msg.model_dump(mode="json", exclude={"signature"}))


def sign(msg: Message, private_hex: str) -> Message:
    """Return a signed copy of the message."""
    return msg.model_copy(update={"signature": _sign_bytes(canonical(msg), private_hex)})


def verify(msg: Message, public_hex: str) -> bool:
    """True if the owner of this public key signed exactly this message."""
    return _verify_bytes(canonical(msg), msg.signature, public_hex)


def make_message(
    sender: str,
    to: str,
    kind: MessageKind,
    body: dict[str, Any],
    private_hex: str,
    job_id: str | None = None,
    now: float | None = None,
) -> Message:
    """Build and sign a new message with a fresh id and nonce."""
    msg = Message(
        id=uuid4().hex,
        sender=sender,
        to=to,
        job_id=job_id,
        kind=kind,
        body=body,
        sent_at=time.time() if now is None else now,
        nonce=secrets.token_hex(16),
    )
    return sign(msg, private_hex)


class ReplayGuard:
    """Refuses a message seen before, or one sent too long ago. Call it after `verify`."""

    def __init__(self) -> None:
        self._seen: set[tuple[str, str]] = set()
        self._lock = Lock()

    def check(self, msg: Message, now: float) -> str | None:
        """Return REPLAYED or BAD_TIME, or None if the message is fresh."""
        key = (msg.sender, msg.nonce)
        with self._lock:
            if key in self._seen:
                return REPLAYED
            if not abs(now - msg.sent_at) <= MAX_AGE_SECONDS:  # written this way so NaN is refused
                return BAD_TIME
            self._seen.add(key)
            return None


def sign_receipt(job_id: str, agents: list[str], private_hex: str) -> Receipt:
    """The network's proof that these agents worked together on this job."""
    signature = _sign_bytes(_receipt_bytes(job_id, agents), private_hex)
    return Receipt(job_id=job_id, agents=agents, signature=signature)


def verify_receipt(receipt: Receipt, public_hex: str) -> bool:
    """True if the network issued exactly this receipt."""
    return _verify_bytes(_receipt_bytes(receipt.job_id, receipt.agents), receipt.signature, public_hex)


def _receipt_bytes(job_id: str, agents: list[str]) -> bytes:
    return _sorted_json({"job_id": job_id, "agents": agents})


def _sorted_json(data: dict[str, Any]) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def _sign_bytes(data: bytes, private_hex: str) -> str:
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_hex)).sign(data).hex()


def _verify_bytes(data: bytes, signature_hex: str, public_hex: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex))
        key.verify(bytes.fromhex(signature_hex), data)
    except (InvalidSignature, ValueError):  # ValueError: not hex, or the wrong length
        return False
    return True
