# File: backend/tests/test_audit_ai.py
# Purpose: Unit tests for audit_ai (SHA-256 chain)
# Version: 1.0.0

import re
import pytest
from backend.services import audit_ai as a


# ═══ Canonical JSON ═══
def test_canonical_json_sorted():
    a1 = {"b": 1, "a": 2}
    a2 = {"a": 2, "b": 1}
    assert a._canonical_json(a1) == a._canonical_json(a2)


def test_canonical_json_no_whitespace():
    assert " " not in a._canonical_json({"a": 1, "b": 2})


# ═══ compute_hash ═══
def test_hash_is_64_hex():
    h = a.compute_hash({"x": 1})
    assert len(h) == 64
    assert re.match(r"^[0-9a-f]{64}$", h)


def test_hash_deterministic():
    obj = {"a": 1, "b": 2}
    assert a.compute_hash(obj) == a.compute_hash(obj)


def test_hash_changes_with_payload():
    assert a.compute_hash({"a": 1}) != a.compute_hash({"a": 2})


def test_hash_key_order_independent():
    assert a.compute_hash({"a": 1, "b": 2}) == a.compute_hash({"b": 2, "a": 1})


# ═══ build_entry ═══
def test_build_entry_has_all_fields():
    e = a.build_entry("test.action", actor_id="u1", transaction_id="t1",
                      payload={"x": 1})
    for k in ["action", "actor_id", "transaction_id", "payload",
              "previous_hash", "timestamp", "hash"]:
        assert k in e


def test_build_entry_default_previous_is_genesis():
    e = a.build_entry("test.action")
    assert e["previous_hash"] == a.GENESIS_HASH


def test_build_entry_genesis_hash_is_64_zeros():
    assert a.GENESIS_HASH == "0" * 64


def test_build_entry_empty_action_raises():
    with pytest.raises(ValueError):
        a.build_entry("")


def test_build_entry_none_action_raises():
    with pytest.raises(ValueError):
        a.build_entry(None)


def test_build_entry_timestamp_iso8601():
    e = a.build_entry("test.action")
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z$",
                    e["timestamp"])


# ═══ verify_entry ═══
def test_verify_entry_valid():
    e = a.build_entry("test.action", payload={"x": 1})
    ok, msg = a.verify_entry(e)
    assert ok is True
    assert msg == "ok"


def test_verify_entry_detects_tampering():
    e = a.build_entry("test.action", payload={"x": 1})
    e["payload"]["x"] = 999
    ok, msg = a.verify_entry(e)
    assert ok is False
    assert msg == "hash_mismatch"


def test_verify_entry_missing_hash():
    ok, msg = a.verify_entry({"action": "x"})
    assert ok is False
    assert msg == "hash_missing"


def test_verify_entry_not_dict():
    ok, msg = a.verify_entry("not a dict")
    assert ok is False
    assert msg == "entry_not_dict"


# ═══ verify_chain ═══
def test_chain_empty_valid():
    ok, errors = a.verify_chain([])
    assert ok is True
    assert errors == []


def test_chain_none_invalid():
    ok, errors = a.verify_chain(None)
    assert ok is False


def test_chain_single_entry():
    e = a.build_entry("action.1")
    ok, errors = a.verify_chain([e])
    assert ok is True


def test_chain_multiple_linked():
    e1 = a.build_entry("action.1")
    e2 = a.build_entry("action.2", previous_hash=e1["hash"])
    e3 = a.build_entry("action.3", previous_hash=e2["hash"])
    ok, errors = a.verify_chain([e1, e2, e3])
    assert ok is True
    assert errors == []


def test_chain_broken_link_detected():
    e1 = a.build_entry("action.1")
    e2 = a.build_entry("action.2", previous_hash="wrong_hash")
    ok, errors = a.verify_chain([e1, e2])
    assert ok is False
    assert any("previous_hash_break" in x for x in errors)


def test_chain_tampered_entry_detected():
    e1 = a.build_entry("action.1")
    e2 = a.build_entry("action.2", previous_hash=e1["hash"])
    e2["payload"]["injected"] = "bad"
    ok, errors = a.verify_chain([e1, e2])
    assert ok is False
    assert any("hash_mismatch" in x for x in errors)


# ═══ audit_analysis_completed ═══
def test_analysis_completed_structure():
    e = a.audit_analysis_completed("u1", "t1",
                                   fields={"hs_code": "610910"},
                                   validation={"ok": True, "errors": []},
                                   hs_enrichment={"chapter": 61},
                                   risk_band="civilian")
    assert e["action"] == a.ACTION_ANALYSIS_COMPLETED
    assert e["payload"]["risk_band"] == "civilian"
    ok, _ = a.verify_entry(e)
    assert ok is True


def test_analysis_completed_defaults():
    e = a.audit_analysis_completed("u1", "t1", None, None, None, None)
    assert e["payload"]["fields"] == {}
    assert e["payload"]["validation"] == {}
    assert e["payload"]["hs_enrichment"] is None


# ═══ audit_user_decision ═══
def test_user_confirmed_action():
    e = a.audit_user_decision("u1", "t1", confirmed=True)
    assert e["action"] == a.ACTION_USER_CONFIRMED


def test_user_rejected_action():
    e = a.audit_user_decision("u1", "t1", confirmed=False, reason="wrong amount")
    assert e["action"] == a.ACTION_USER_REJECTED
    assert e["payload"]["reason"] == "wrong amount"


# ═══ audit_validation_* ═══
def test_validation_failed_entry():
    e = a.audit_validation_failed("u1", "t1", ["bad currency"])
    assert e["action"] == a.ACTION_VALIDATION_FAILED
    assert e["payload"]["errors"] == ["bad currency"]


def test_validation_passed_entry():
    e = a.audit_validation_passed("u1", "t1")
    assert e["action"] == a.ACTION_VALIDATION_PASSED


# ═══ Integration: full realistic chain ═══
def test_full_chain_scenario():
    e1 = a.build_entry(a.ACTION_ANALYSIS_STARTED, "u1", "t1")
    e2 = a.audit_analysis_completed("u1", "t1",
                                    fields={"hs_code": "610910"},
                                    validation={"ok": True, "errors": []},
                                    hs_enrichment={"chapter": 61},
                                    risk_band="civilian",
                                    previous_hash=e1["hash"])
    e3 = a.audit_user_decision("u1", "t1", confirmed=True,
                               previous_hash=e2["hash"])
    ok, errors = a.verify_chain([e1, e2, e3])
    assert ok is True
    assert errors == []
    assert e2["payload"]["fields"]["hs_code"] == "610910"

# ═══ Forgery action ═══
def test_forgery_checked_entry():
    e = a.audit_forgery_checked("u1", "t1",
        {"status": "MINOR_WARNINGS", "score": 0.2,
         "warnings": ["metadata_unreadable"],
         "producer": None, "page_count": None})
    assert e["action"] == a.ACTION_FORGERY_CHECKED
    assert e["payload"]["status"] == "MINOR_WARNINGS"
    ok, _ = a.verify_entry(e)
    assert ok is True


def test_forgery_checked_handles_non_dict():
    e = a.audit_forgery_checked("u1", "t1", None)
    assert e["action"] == a.ACTION_FORGERY_CHECKED
    assert e["payload"]["status"] == "REVIEW"

