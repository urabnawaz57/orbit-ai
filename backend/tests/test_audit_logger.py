# File: backend/tests/test_audit_logger.py
# Purpose: Unit tests for audit logger hash chain (no DB required)
# Version: 1.0.0
# Dependencies: pytest, backend.services.audit_logger

import pytest

from backend.services import audit_logger as al


def test_compute_hash_deterministic():
    h1 = al.compute_hash(
        previous_hash=al.GENESIS_HASH,
        action="transaction_created",
        actor_id="user-1",
        transaction_id="tx-1",
        payload={"amount": 1000},
        created_at_iso="2026-01-01T00:00:00+00:00",
    )
    h2 = al.compute_hash(
        previous_hash=al.GENESIS_HASH,
        action="transaction_created",
        actor_id="user-1",
        transaction_id="tx-1",
        payload={"amount": 1000},
        created_at_iso="2026-01-01T00:00:00+00:00",
    )
    assert h1 == h2
    assert len(h1) == 64


def test_compute_hash_changes_with_payload():
    base = dict(
        previous_hash=al.GENESIS_HASH,
        action="x",
        actor_id="u",
        transaction_id="t",
        created_at_iso="2026-01-01T00:00:00+00:00",
    )
    h1 = al.compute_hash(payload={"a": 1}, **base)
    h2 = al.compute_hash(payload={"a": 2}, **base)
    assert h1 != h2


def test_compute_hash_invalid_previous():
    with pytest.raises(ValueError):
        al.compute_hash(
            previous_hash="short",
            action="x", actor_id=None, transaction_id=None,
            payload={}, created_at_iso="2026-01-01T00:00:00+00:00",
        )


def test_compute_hash_invalid_action():
    with pytest.raises(ValueError):
        al.compute_hash(
            previous_hash=al.GENESIS_HASH,
            action="", actor_id=None, transaction_id=None,
            payload={}, created_at_iso="2026-01-01T00:00:00+00:00",
        )


def test_verify_chain_empty():
    result = al.verify_chain([])
    assert result["valid"] is True


def test_verify_chain_valid_two_rows():
    payload1 = {"step": 1}
    iso1 = "2026-01-01T00:00:00+00:00"
    h1 = al.compute_hash(al.GENESIS_HASH, "a1", "u1", "t1", payload1, iso1)

    payload2 = {"step": 2}
    iso2 = "2026-01-01T00:01:00+00:00"
    h2 = al.compute_hash(h1, "a2", "u1", "t1", payload2, iso2)

    rows = [
        {"id": 1, "previous_hash": al.GENESIS_HASH, "hash": h1,
         "action": "a1", "actor_id": "u1", "transaction_id": "t1",
         "payload": payload1, "created_at": iso1},
        {"id": 2, "previous_hash": h1, "hash": h2,
         "action": "a2", "actor_id": "u1", "transaction_id": "t1",
         "payload": payload2, "created_at": iso2},
    ]
    result = al.verify_chain(rows)
    assert result["valid"] is True


def test_verify_chain_detects_tampered_payload():
    payload1 = {"step": 1}
    iso1 = "2026-01-01T00:00:00+00:00"
    h1 = al.compute_hash(al.GENESIS_HASH, "a1", "u1", "t1", payload1, iso1)

    rows = [
        {"id": 1, "previous_hash": al.GENESIS_HASH, "hash": h1,
         "action": "a1", "actor_id": "u1", "transaction_id": "t1",
         "payload": {"step": 999}, "created_at": iso1},
    ]
    result = al.verify_chain(rows)
    assert result["valid"] is False
    assert result["reason"] == "hash mismatch"


def test_verify_chain_detects_broken_link():
    payload1 = {"step": 1}
    iso1 = "2026-01-01T00:00:00+00:00"
    h1 = al.compute_hash(al.GENESIS_HASH, "a1", "u1", "t1", payload1, iso1)

    rows = [
        {"id": 1, "previous_hash": "f" * 64, "hash": h1,
         "action": "a1", "actor_id": "u1", "transaction_id": "t1",
         "payload": payload1, "created_at": iso1},
    ]
    result = al.verify_chain(rows)
    assert result["valid"] is False
    assert result["reason"] == "previous_hash mismatch"