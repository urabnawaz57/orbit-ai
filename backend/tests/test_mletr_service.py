# File: backend/tests/test_mletr_service.py
# Purpose: Tests for mletr_service (UNCITRAL MLETR compliance)
# Version: 1.0.0

from unittest.mock import MagicMock, patch

import pytest

from backend.services import mletr_service as m


# ═══ compute_record_hash ═══
def test_hash_deterministic():
    r = {"a": 1, "b": 2}
    assert m.compute_record_hash(r) == m.compute_record_hash(r)


def test_hash_ignores_record_hash_field():
    r = {"a": 1, "record_hash": "x"}
    h1 = m.compute_record_hash(r)
    r2 = {"a": 1}
    h2 = m.compute_record_hash(r2)
    assert h1 == h2


def test_hash_invalid():
    with pytest.raises(ValueError):
        m.compute_record_hash("not a dict")


# ═══ build_mletr_record ═══
def test_build_valid():
    r = m.build_mletr_record("a" * 64, "issuer-1", "holder-1")
    assert r["record_id"]
    assert r["document_hash"] == "a" * 64
    assert r["issuer_id"] == "issuer-1"
    assert r["holder_id"] == "holder-1"
    assert r["status"] == "active"
    assert r["record_hash"]
    assert len(r["record_hash"]) == 64
    assert "UNCITRAL" in r["mletr_compliance"]
    assert "art_10" in r["articles_referenced"]
    assert len(r["control_history"]) == 1


def test_build_invalid_hash():
    with pytest.raises(ValueError, match="invalid_document_hash"):
        m.build_mletr_record("short", "i", "h")


def test_build_missing_issuer():
    with pytest.raises(ValueError, match="missing_issuer_id"):
        m.build_mletr_record("a" * 64, "", "h")


def test_build_missing_holder():
    with pytest.raises(ValueError, match="missing_holder_id"):
        m.build_mletr_record("a" * 64, "i", "")


def test_build_custom_title():
    r = m.build_mletr_record("a" * 64, "i", "h", title="Bill of Lading")
    assert r["title"] == "Bill of Lading"


def test_build_with_metadata():
    r = m.build_mletr_record("a" * 64, "i", "h",
                              metadata={"port": "KHI", "cargo": "textiles"})
    assert r["metadata"]["port"] == "KHI"


# ═══ verify_record ═══
def test_verify_valid():
    r = m.build_mletr_record("a" * 64, "i", "h")
    ok, msg = m.verify_record(r)
    assert ok is True
    assert msg == "ok"


def test_verify_tampered():
    r = m.build_mletr_record("a" * 64, "i", "h")
    r["holder_id"] = "HACKER"
    ok, msg = m.verify_record(r)
    assert ok is False
    assert "mismatch" in msg


def test_verify_missing_hash():
    ok, msg = m.verify_record({"holder_id": "h"})
    assert ok is False
    assert msg == "record_hash_missing"


def test_verify_not_dict():
    ok, msg = m.verify_record("not a dict")
    assert ok is False


def test_verify_replaced():
    r = m.build_mletr_record("a" * 64, "i", "h")
    r = m.mark_replaced(r, "superseded")
    ok, msg = m.verify_record(r)
    assert ok is False
    assert msg == "record_replaced"


# ═══ transfer_control ═══
def test_transfer_control_valid():
    r = m.build_mletr_record("a" * 64, "i", "holder-1")
    r2 = m.transfer_control(r, "holder-2", reason="sale")
    assert r2["holder_id"] == "holder-2"
    assert len(r2["control_history"]) == 2
    assert r2["control_history"][-1]["reason"] == "sale"
    ok, _ = m.verify_record(r2)
    assert ok is True


def test_transfer_control_missing_holder():
    r = m.build_mletr_record("a" * 64, "i", "h")
    with pytest.raises(ValueError, match="missing_new_holder_id"):
        m.transfer_control(r, "")


def test_transfer_control_invalid_record():
    with pytest.raises(ValueError, match="invalid_record"):
        m.transfer_control({"holder_id": "x"}, "new")


# ═══ mark_replaced ═══
def test_mark_replaced():
    r = m.build_mletr_record("a" * 64, "i", "h")
    r2 = m.mark_replaced(r, "paper replacement")
    assert r2["status"] == "replaced"
    assert r2["replacement_reason"] == "paper replacement"


def test_mark_replaced_invalid():
    with pytest.raises(ValueError):
        m.mark_replaced({"holder_id": "x"})


# ═══ is_mletr_compliant ═══
def test_compliant_true():
    r = m.build_mletr_record("a" * 64, "i", "h")
    assert m.is_mletr_compliant(r) is True


def test_compliant_tampered():
    r = m.build_mletr_record("a" * 64, "i", "h")
    r["holder_id"] = "X"
    assert m.is_mletr_compliant(r) is False


# ═══ audit ═══
def test_audit_issued():
    from backend.services import audit_ai as audit
    r = m.build_mletr_record("a" * 64, "i", "h")
    e = m.build_audit_entry(m.ACTION_MLETR_ISSUED, r)
    assert e["action"] == "mletr.record_issued"
    ok, _ = audit.verify_entry(e)
    assert ok is True


def test_audit_invalid_action():
    r = m.build_mletr_record("a" * 64, "i", "h")
    with pytest.raises(ValueError):
        m.build_audit_entry("bogus", r)


# ═══ persist ═══
def test_persist_no_client():
    with patch.object(m, "_get_client", return_value=None):
        r = m.persist_record({"record_id": "r1"})
    assert r["ok"] is False
    assert r["error"] == "supabase_not_configured"


def test_persist_with_mock():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-1"}])
    rec = m.build_mletr_record("a" * 64, "i", "h")
    r = m.persist_record(rec, transaction_id="t1", client=mock)
    assert r["ok"] is True
    assert r["row_id"] == "row-1"


# ═══ integration scenario ═══
def test_full_lifecycle():
    r = m.build_mletr_record("a" * 64, "issuer", "buyer", title="B/L")
    assert m.is_mletr_compliant(r)
    r = m.transfer_control(r, "bank", reason="pledge")
    assert m.is_mletr_compliant(r)
    r = m.transfer_control(r, "carrier", reason="delivery")
    assert len(r["control_history"]) == 3
    r = m.mark_replaced(r, "digitized final")
    assert r["status"] == "replaced"
