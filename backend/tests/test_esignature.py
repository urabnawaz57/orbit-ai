# File: backend/tests/test_esignature.py
# Purpose: Tests for esignature_service + /api/esignature
# Version: 1.0.0

import base64
import hashlib
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import esignature_service as es


client = TestClient(app)


# ═══ hash_document ═══
def test_hash_known():
    data = b"ORBIT"
    assert es.hash_document(data) == hashlib.sha256(data).hexdigest()


def test_hash_empty_raises():
    with pytest.raises(ValueError):
        es.hash_document(b"")


# ═══ build_signature_payload ═══
def test_build_payload_valid():
    p = es.build_signature_payload("a" * 64, "u1", "u@example.com")
    assert p["document_hash"] == "a" * 64
    assert p["level"] == es.SIGN_LEVEL_SES
    assert p["signer_email"] == "u@example.com"
    assert "signed_at" in p
    assert p["intent_text"]


def test_build_payload_invalid_hash():
    with pytest.raises(ValueError, match="invalid_document_hash"):
        es.build_signature_payload("short", "u1", "u@e.com")


def test_build_payload_missing_signer():
    with pytest.raises(ValueError, match="missing_signer_id"):
        es.build_signature_payload("a" * 64, "", "u@e.com")


def test_build_payload_invalid_level():
    with pytest.raises(ValueError, match="invalid_level"):
        es.build_signature_payload("a" * 64, "u1", "u@e.com", level="XXX")


def test_build_payload_email_lowercased():
    p = es.build_signature_payload("a" * 64, "u1", "U@Example.COM")
    assert p["signer_email"] == "u@example.com"


# ═══ create_signature ═══
def test_create_signature_basic():
    s = es.create_signature("a" * 64, "u1", "u@example.com")
    assert s["signature_hash"]
    assert len(s["signature_hash"]) == 64


def test_create_signature_aes_level():
    s = es.create_signature("a" * 64, "u1", "u@e.com", level=es.SIGN_LEVEL_AES)
    assert s["level"] == es.SIGN_LEVEL_AES


# ═══ verify_signature ═══
def test_verify_valid():
    s = es.create_signature("a" * 64, "u1", "u@e.com")
    ok, msg = es.verify_signature(s)
    assert ok is True
    assert msg == "ok"


def test_verify_tampered():
    s = es.create_signature("a" * 64, "u1", "u@e.com")
    s["signer_id"] = "HACKER"
    ok, msg = es.verify_signature(s)
    assert ok is False
    assert "mismatch" in msg


def test_verify_missing_hash():
    ok, msg = es.verify_signature({"signer_id": "u1"})
    assert ok is False
    assert msg == "signature_hash_missing"


def test_verify_not_dict():
    ok, msg = es.verify_signature("not a dict")
    assert ok is False


# ═══ is_eidas_compliant ═══
def test_compliant_signature():
    s = es.create_signature("a" * 64, "u1", "u@e.com")
    assert es.is_eidas_compliant(s) is True


def test_non_compliant_tampered():
    s = es.create_signature("a" * 64, "u1", "u@e.com")
    s["signer_id"] = "X"
    assert es.is_eidas_compliant(s) is False


# ═══ build_audit_entry ═══
def test_audit_entry_signed():
    s = es.create_signature("a" * 64, "u1", "u@e.com")
    e = es.build_audit_entry(es.ACTION_SIGNED, s, "t1", "u1")
    assert e["action"] == "esignature.signed"
    from backend.services import audit_ai as audit
    ok, _ = audit.verify_entry(e)
    assert ok is True


def test_audit_entry_invalid_action():
    s = es.create_signature("a" * 64, "u1", "u@e.com")
    with pytest.raises(ValueError):
        es.build_audit_entry("bogus", s)


# ═══ API ═══
def test_api_health():
    r = client.get("/api/esignature/health")
    assert r.status_code == 200


def test_api_constants():
    r = client.get("/api/esignature/constants")
    assert r.status_code == 200
    body = r.json()
    assert "SES" in body["levels"]
    assert "AES" in body["levels"]
    assert "QES" in body["levels"]


def test_api_intent():
    r = client.get("/api/esignature/intent")
    assert r.status_code == 200
    assert "intent" in r.json()["intent_text"].lower()


def test_api_hash():
    data = b"ORBIT-DOC"
    encoded = base64.b64encode(data).decode()
    r = client.post("/api/esignature/hash", json={"document_base64": encoded})
    assert r.status_code == 200
    assert r.json()["document_hash"] == hashlib.sha256(data).hexdigest()


def test_api_hash_invalid_base64():
    r = client.post("/api/esignature/hash", json={"document_base64": "!!!notb64!!!"})
    assert r.status_code == 400


def test_api_sign_requires_user():
    r = client.post("/api/esignature/sign",
                    json={"document_hash": "a" * 64})
    assert r.status_code == 401


def test_api_sign_invalid_level():
    r = client.post("/api/esignature/sign",
                    json={"document_hash": "a" * 64, "level": "XXX"},
                    headers={"X-User-Id": "u1"})
    assert r.status_code == 400


def test_api_sign_invalid_hash():
    r = client.post("/api/esignature/sign",
                    json={"document_hash": "short"},
                    headers={"X-User-Id": "u1"})
    assert r.status_code == 400


def test_api_sign_success_no_db():
    with patch.object(es, "_get_client", return_value=None):
        r = client.post("/api/esignature/sign",
                        json={"document_hash": "a" * 64,
                              "signer_email": "u@e.com"},
                        headers={"X-User-Id": "u1", "X-Transaction-Id": "t1"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["signature"]["signature_hash"]
    assert body["eidas_compliant"] is True
    assert body["audit_valid"] is True


def test_api_sign_with_db():
    mock = MagicMock()
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "sig-row-1"}])
    with patch.object(es, "_get_client", return_value=mock):
        r = client.post("/api/esignature/sign",
                        json={"document_hash": "a" * 64},
                        headers={"X-User-Id": "u1"})
    assert r.status_code == 200
    assert r.json()["persisted"] is True
    assert r.json()["row_id"] == "sig-row-1"


def test_api_verify_valid():
    s = es.create_signature("a" * 64, "u1", "u@e.com")
    r = client.post("/api/esignature/verify", json={"signature": s})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["eidas_compliant"] is True


def test_api_verify_tampered():
    s = es.create_signature("a" * 64, "u1", "u@e.com")
    s["signer_id"] = "HACKER"
    r = client.post("/api/esignature/verify", json={"signature": s})
    assert r.status_code == 200
    assert r.json()["ok"] is False
