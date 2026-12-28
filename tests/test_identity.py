"""Forged, altered and replayed messages must not pass."""
import json

import pytest

from network import identity
from network.models import Message

PRIVATE, PUBLIC = identity.new_keypair()
OTHER_PRIVATE, OTHER_PUBLIC = identity.new_keypair()


@pytest.fixture
def message():
    return identity.make_message(
        "alpha", "network", "work", {"code": "x = 1", "summary": "caf\u00e9"}, PRIVATE, job_id="j1", now=1000
    )


def test_a_signed_message_verifies(message):
    assert identity.verify(message, PUBLIC)


def test_it_still_verifies_after_travelling_as_json(message):
    assert identity.verify(Message.model_validate_json(message.model_dump_json()), PUBLIC)


def test_canonical_is_sorted_json_without_the_signature(message):
    fields = json.loads(identity.canonical(message))
    assert list(fields) == sorted(fields)
    assert set(fields) == set(Message.model_fields) - {"signature"}


def test_sign_leaves_the_original_alone(message):
    unsigned = message.model_copy(update={"signature": ""})
    assert identity.sign(unsigned, PRIVATE).signature
    assert unsigned.signature == ""


@pytest.mark.parametrize("field, value", [
    ("id", "x"), ("sender", "rogue"), ("to", "beta"), ("job_id", "j2"), ("kind", "chat"),
    ("body", {"code": "x = 2"}), ("sent_at", 1001), ("nonce", "x"),
])
def test_changing_any_field_breaks_the_signature(message, field, value):
    assert not identity.verify(message.model_copy(update={field: value}), PUBLIC)


@pytest.mark.parametrize("signature", ["", "not hex", "ab", "00" * 64])
def test_bad_signatures_are_refused(message, signature):
    assert not identity.verify(message.model_copy(update={"signature": signature}), PUBLIC)


def test_wrong_or_broken_keys_are_refused(message):
    assert not identity.verify(message, OTHER_PUBLIC)
    assert not identity.verify(message, "not a key")


def test_a_replay_is_refused_however_late(message):
    guard = identity.ReplayGuard()
    assert guard.check(message, now=1010) is None
    assert guard.check(message, now=1011) == identity.REPLAYED
    assert guard.check(message, now=9999) == identity.REPLAYED


def test_message_age_limit(message):
    assert identity.ReplayGuard().check(message, now=1120) is None
    assert identity.ReplayGuard().check(message, now=1121) == identity.BAD_TIME
    assert identity.ReplayGuard().check(message, now=879) == identity.BAD_TIME


def test_resending_a_late_message_is_not_called_a_replay(message):
    guard = identity.ReplayGuard()
    guard.check(message, now=2000)
    assert guard.check(message, now=2001) == identity.BAD_TIME


def test_receipts():
    receipt = identity.sign_receipt("j1", ["alpha", "beta"], PRIVATE)
    assert identity.verify_receipt(receipt, PUBLIC)
    assert not identity.verify_receipt(receipt, OTHER_PUBLIC)
    assert not identity.verify_receipt(receipt.model_copy(update={"agents": ["alpha", "rogue"]}), PUBLIC)
