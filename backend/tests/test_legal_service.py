# File: backend/tests/test_legal_service.py
# Purpose: Tests for legal_service + /api/legal
# Version: 1.0.0

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import legal_service as ls


client = TestClient(app)


# ═══ build_acceptance_row ═══
def test_build_row_valid():
    row = ls.build_acceptance_row("u1", "terms", ip_address="1.2.3.4",
                                   user_agent="Mozilla/5.0")
    assert row["user_id"] == "u1"
    assert row["document_type"] == "terms"
    assert row["version"] == ls.DOCUMENT_VERSIONS["terms"]
    assert row["ip_address"] == "1.2.3.4"
    assert len(row["accepted_hash"]) == 64


def test_build_row_missing_user():
    with pytest.raises(ValueError, match="missing_user_id"):
        ls.build_acceptance_row("", "terms")


def test_build_row_invalid_doc_type():
    with pytest.raises(ValueError, match="invalid_document_type"):
        ls.build_acceptance_row("u1", "bogus")


def test_build_row_user_agent_truncated():
    long_ua = "A" * 1000
    row = ls.build_acceptance_row("u1", "terms", user_agent=long_ua)
    assert len(row["user_agent"]) == 500


def test_hash_is_deterministic_for_same_input():
    row1 = ls.build_acceptance_row("u1", "terms")
    row2 = ls.build_acceptance_row("u1", "terms")
    # hashes differ because timestamps differ
    assert row1["accepted_hash"] != row2["accepted_hash"]
    # but same doc version
    assert row1["version"] == row2["version"]


def test_all_doc_types_supported():
    for dt in ls.ALLOWED_DOC_TYPES:
        row = ls.build_acceptance_row("u1", dt)
        assert row["document_type"] == dt


# ═══ ai_liability_payload ═══
def test_ai_liability_payload_structure():
    p = ls.ai_liability_payload()
    assert "en" in p and "ur" in p and "version" in p
    assert "Pakistan Customs" in p["pakistan_customs_notice"]
    assert "AI" in p["en"]


def test_ai_liability_en_contains_responsibility():
    p = ls.ai_liability_payload()
    assert "responsible" in p["en"].lower()


# ═══ get_version ═══
def test_get_version_valid():
    assert ls.get_version("terms") == "1.0.0"


def test_get_version_invalid():
    with pytest.raises(ValueError):
        ls.get_version("invalid")


# ═══ record_acceptance (mock) ═══
def test_record_no_client():
    with patch.object(ls, "_get_client", return_value=None):
        r = ls.record_acceptance("u1", "terms")
    assert r["ok"] is False
    assert r["error"] == "supabase_not_configured"


def test_record_with_mock_client():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-1"}])
    r = ls.record_acceptance("u1", "terms", client=mock)
    assert r["ok"] is True
    assert r["row_id"] == "row-1"


def test_record_invalid_doc_type():
    r = ls.record_acceptance("u1", "bogus")
    assert r["ok"] is False
    assert "invalid_document_type" in r["error"]


# ═══ user_has_accepted_all ═══
def test_has_accepted_all_missing():
    with patch.object(ls, "get_user_acceptances", return_value=[]):
        r = ls.user_has_accepted_all("u1")
    assert r["ok"] is False
    assert len(r["missing"]) == len(ls.DOCUMENT_VERSIONS)


def test_has_accepted_all_complete():
    rows = [
        {"document_type": dt, "version": ls.DOCUMENT_VERSIONS[dt]}
        for dt in ls.ALLOWED_DOC_TYPES
    ]
    with patch.object(ls, "get_user_acceptances", return_value=rows):
        r = ls.user_has_accepted_all("u1")
    assert r["ok"] is True
    assert r["missing"] == []


def test_has_accepted_all_wrong_version():
    rows = [{"document_type": "terms", "version": "0.9.0"}]
    with patch.object(ls, "get_user_acceptances", return_value=rows):
        r = ls.user_has_accepted_all("u1")
    assert r["ok"] is False
    assert "terms" in r["missing"]


# ═══ API ═══
def test_api_health():
    r = client.get("/api/legal/health")
    assert r.status_code == 200


def test_api_versions():
    r = client.get("/api/legal/versions")
    assert r.status_code == 200
    body = r.json()
    assert "terms" in body["documents"]
    assert "ai_disclaimer" in body["documents"]


def test_api_ai_disclaimer():
    r = client.get("/api/legal/ai-disclaimer")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["disclaimer"]["en"]
    assert body["disclaimer"]["ur"]


def test_api_accept_requires_user():
    r = client.post("/api/legal/accept", json={"document_type": "terms"})
    assert r.status_code == 401


def test_api_accept_invalid_doc_type():
    r = client.post("/api/legal/accept", json={"document_type": "bogus"},
                    headers={"X-User-Id": "u1"})
    assert r.status_code == 400


def test_api_accept_success():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "row-1"}])
    with patch.object(ls, "_get_client", return_value=mock):
        r = client.post("/api/legal/accept",
                        json={"document_type": "terms"},
                        headers={"X-User-Id": "u1",
                                 "User-Agent": "TestAgent/1.0"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["document_type"] == "terms"
    assert len(body["accepted_hash"]) == 64


def test_api_my_acceptances_requires_user():
    r = client.get("/api/legal/my-acceptances")
    assert r.status_code == 401


def test_api_status_requires_user():
    r = client.get("/api/legal/status")
    assert r.status_code == 401


def test_api_status_reports_missing():
    with patch.object(ls, "get_user_acceptances", return_value=[]):
        r = client.get("/api/legal/status",
                       headers={"X-User-Id": "u1"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"]["ok"] is False


def test_api_one_version():
    r = client.get("/api/legal/version/terms")
    assert r.status_code == 200
    assert r.json()["version"] == "1.0.0"


def test_api_one_version_invalid():
    r = client.get("/api/legal/version/bogus")
    assert r.status_code == 400
