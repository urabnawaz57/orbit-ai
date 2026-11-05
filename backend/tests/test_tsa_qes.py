# File: backend/tests/test_tsa_qes.py
# Purpose: 360-degree tests for tsa_service + qes_service
# Version: 1.0.0
# Coverage: normal, edge, failure, security, legal, audit

from unittest.mock import AsyncMock, patch
import hashlib
import pytest

from backend.services import tsa_service as tsa
from backend.services import qes_service as qes
from backend.services import audit_ai as audit


# ═══════════════════════════════════════════════════════════════
# ═══ NORMAL — happy path ═══
# ═══════════════════════════════════════════════════════════════

def test_tsa_request_builder_returns_dict():
    req = tsa.build_timestamp_request_der("a" * 64)
    assert req["ok"] is True
    assert "format" in req
    assert "nonce" in req


@pytest.mark.asyncio
async def test_tsa_mock_returns_valid_receipt():
    d = hashlib.sha256(b"test").hexdigest()
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "server": "x", "error": "test"})):
        r = await tsa.get_timestamp(d)
    assert r["ok"] is True
    assert r["mode"] == "mock"
    assert r["receipt_b64"]


@pytest.mark.asyncio
async def test_tsa_real_success():
    d = hashlib.sha256(b"test").hexdigest()
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={
                          "ok": True, "server": "srv1",
                          "mode": "real", "receipt_b64": "abc",
                          "receipt_bytes": 100, "received_at": "2026-01-01T00:00:00Z",
                      })):
        r = await tsa.get_timestamp(d)
    assert r["ok"] is True
    assert r["mode"] == "real"


def test_tsa_verify_receipt_valid_mock():
    r = {"ok": True, "mode": "mock", "receipt_b64": "abc"}
    ok, msg = tsa.verify_timestamp_receipt(r)
    assert ok is True


def test_tsa_verify_receipt_valid_real():
    r = {"ok": True, "mode": "real", "receipt_b64": "abc"}
    ok, _ = tsa.verify_timestamp_receipt(r)
    assert ok is True


def test_tsa_is_real_false_for_mock():
    assert tsa.is_real_timestamp({"mode": "mock"}) is False


def test_tsa_is_mock_true_for_mock():
    assert tsa.is_mock_timestamp({"mode": "mock"}) is True


def test_tsa_build_audit_payload():
    r = {"mode": "real", "server": "srv", "received_at": "x",
         "receipt_bytes": 100}
    p = tsa.build_audit_payload(r)
    assert p["mode"] == "real"
    assert p["is_real"] is True


# ═══════════════════════════════════════════════════════════════
# ═══ EDGE — unicode, empty, large ═══
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_tsa_missing_digest():
    with pytest.raises(ValueError, match="missing_digest"):
        await tsa.get_timestamp("")


@pytest.mark.asyncio
async def test_tsa_none_digest():
    with pytest.raises(ValueError):
        await tsa.get_timestamp(None)


@pytest.mark.asyncio
async def test_tsa_wrong_length_digest():
    with pytest.raises(ValueError, match="digest_must_be_sha256"):
        await tsa.get_timestamp("abc")


@pytest.mark.asyncio
async def test_tsa_non_hex_digest():
    with pytest.raises(ValueError, match="non_hex_digest"):
        await tsa.get_timestamp("z" * 64)


@pytest.mark.asyncio
async def test_qes_unicode_document():
    text = "تجارتی دستاویز کی تصدیق".encode("utf-8")
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "test"})):
        env = await qes.create_qes_signature(text, "signer-1", "u@e.com")
    ok, _ = qes.verify_qes_signature(env)
    assert ok is True


@pytest.mark.asyncio
async def test_qes_chinese_document():
    text = "商业发票".encode("utf-8")
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "test"})):
        env = await qes.create_qes_signature(text, "signer-1")
    ok, _ = qes.verify_qes_signature(env)
    assert ok is True


@pytest.mark.asyncio
async def test_qes_large_document():
    big = b"x" * (1024 * 1024)  # 1 MB
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "test"})):
        env = await qes.create_qes_signature(big, "signer-1")
    ok, _ = qes.verify_qes_signature(env)
    assert ok is True


# ═══════════════════════════════════════════════════════════════
# ═══ FAILURE — offline, timeout, all fail ═══
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_tsa_no_mock_allowed():
    d = hashlib.sha256(b"t").hexdigest()
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "test"})):
        r = await tsa.get_timestamp(d, allow_mock=False)
    assert r["ok"] is False
    assert r["mode"] == "none"


@pytest.mark.asyncio
async def test_qes_empty_document_raises():
    with pytest.raises(ValueError, match="empty_document"):
        await qes.create_qes_signature(b"", "signer-1")


@pytest.mark.asyncio
async def test_qes_missing_signer_raises():
    with pytest.raises(ValueError, match="missing_signer_id"):
        await qes.create_qes_signature(b"doc", "")


@pytest.mark.asyncio
async def test_qes_tsa_exception_propagates():
    with patch.object(qes.tsa_service, "get_timestamp",
                      new=AsyncMock(side_effect=RuntimeError("boom"))):
        with pytest.raises(ValueError, match="tsa_call_failed"):
            await qes.create_qes_signature(b"doc", "signer-1")


@pytest.mark.asyncio
async def test_qes_tsa_not_ok_raises():
    with patch.object(qes.tsa_service, "get_timestamp",
                      new=AsyncMock(return_value={"ok": False, "error": "x"})):
        with pytest.raises(ValueError, match="timestamp_request_failed"):
            await qes.create_qes_signature(b"doc", "signer-1")


# ═══════════════════════════════════════════════════════════════
# ═══ SECURITY — tamper, replay, hash mismatch ═══
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_qes_verify_tampered_document_hash():
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "t"})):
        env = await qes.create_qes_signature(b"doc", "signer-1")
    env["document_hash"] = "f" * 64
    ok, errors = qes.verify_qes_signature(env)
    assert ok is False
    assert any("document_hash_mismatch" in e for e in errors)


@pytest.mark.asyncio
async def test_qes_verify_missing_signature():
    env = {"level": qes.SIGN_LEVEL_QES, "document_hash": "a" * 64,
           "timestamp": {"ok": True, "mode": "mock", "receipt_b64": "x"}}
    ok, errors = qes.verify_qes_signature(env)
    assert ok is False
    assert "missing_signature" in errors


@pytest.mark.asyncio
async def test_qes_verify_missing_timestamp():
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "t"})):
        env = await qes.create_qes_signature(b"doc", "signer-1")
    del env["timestamp"]
    ok, errors = qes.verify_qes_signature(env)
    assert ok is False
    assert "missing_timestamp" in errors


def test_qes_verify_not_dict():
    ok, errors = qes.verify_qes_signature("not a dict")
    assert ok is False
    assert "envelope_not_dict" in errors


def test_qes_verify_wrong_level():
    env = {"level": "SES", "signature": {}, "timestamp": {}}
    ok, errors = qes.verify_qes_signature(env)
    assert ok is False
    assert "not_qes_level" in errors


@pytest.mark.asyncio
async def test_qes_two_signatures_have_different_hashes():
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "t"})):
        e1 = await qes.create_qes_signature(b"doc", "s1")
        e2 = await qes.create_qes_signature(b"doc", "s1")
    assert e1["signature"]["signature_hash"] != e2["signature"]["signature_hash"]


# ═══════════════════════════════════════════════════════════════
# ═══ LEGAL — eIDAS Article 26 ═══
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_qes_envelope_has_eidas_article():
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "t"})):
        env = await qes.create_qes_signature(b"doc", "s1")
    assert "Article 26" in env["eidas_article"]
    assert env["level"] == qes.SIGN_LEVEL_QES


@pytest.mark.asyncio
async def test_qes_summary_real_vs_mock():
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={
                          "ok": True, "mode": "real",
                          "receipt_b64": "x", "receipt_bytes": 100,
                          "received_at": "2026-01-01T00:00:00Z", "server": "srv",
                      })):
        env_real = await qes.create_qes_signature(b"doc", "s1")
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "t"})):
        env_mock = await qes.create_qes_signature(b"doc", "s1")
    assert qes.qes_summary(env_real)["is_qes_ready"] is True
    assert qes.qes_summary(env_mock)["is_qes_ready"] is False
    assert qes.qes_summary(env_mock)["is_qes"] is True


# ═══════════════════════════════════════════════════════════════
# ═══ AUDIT — SHA-256 chain ═══
# ═══════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_qes_audit_entry_valid():
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "t"})):
        env = await qes.create_qes_signature(b"doc", "s1")
    entry = qes.build_audit_entry(qes.ACTION_QES_SIGNED, env, "u1", "t1")
    assert entry["action"] == "qes.signed"
    ok, _ = audit.verify_entry(entry)
    assert ok is True


@pytest.mark.asyncio
async def test_qes_audit_entry_invalid_action():
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "t"})):
        env = await qes.create_qes_signature(b"doc", "s1")
    with pytest.raises(ValueError, match="invalid_action"):
        qes.build_audit_entry("bogus", env)


@pytest.mark.asyncio
async def test_qes_audit_chain_links():
    with patch.object(tsa, "_request_real_tsa",
                      new=AsyncMock(return_value={"ok": False, "error": "t"})):
        env = await qes.create_qes_signature(b"doc", "s1")
    e1 = qes.build_audit_entry(qes.ACTION_QES_SIGNED, env, "u1", "t1")
    e2 = qes.build_audit_entry(qes.ACTION_QES_VERIFIED, env, "u1", "t1",
                                previous_hash=e1["hash"])
    ok, errors = audit.verify_chain([e1, e2])
    assert ok is True
    assert errors == []
