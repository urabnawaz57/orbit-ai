# File: backend/tests/test_email_verification_service.py
# Purpose: Unit tests for email verification tokens
# Version: 1.0.0

import pytest

from backend.services import email_verification_service as evs


def test_create_and_verify_roundtrip():
    r = evs.create_verification_token("user-1", "a@b.com")
    assert r["ok"] is True
    assert "token" in r and "link" in r

    v = evs.verify_email_token(r["token"])
    assert v["ok"] is True
    assert v["user_id"] == "user-1"
    assert v["email"] == "a@b.com"


def test_verify_rejects_wrong_purpose():
    from backend.auth import jwt_handler
    r = jwt_handler.create_access_token("user-1", "a@b.com")
    v = evs.verify_email_token(r["token"])
    assert v["ok"] is False
    assert v["error"] == "invalid_purpose"


def test_verify_rejects_garbage():
    v = evs.verify_email_token("not.a.real.token")
    assert v["ok"] is False


def test_verify_rejects_empty():
    v = evs.verify_email_token("")
    assert v["ok"] is False


def test_link_format():
    r = evs.create_verification_token("u1", "x@y.com")
    assert "/verify-email?token=" in r["link"]