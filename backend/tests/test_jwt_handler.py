# File: backend/tests/test_jwt_handler.py
# Purpose: Unit tests for JWT creation and verification
# Version: 1.0.0
# Dependencies: pytest, backend.auth.jwt_handler

import pytest

from backend.auth import jwt_handler


def test_create_token_ok():
    r = jwt_handler.create_access_token("user-1", "a@b.com")
    assert r["ok"] is True
    assert isinstance(r["token"], str) and len(r["token"]) > 20


def test_create_token_empty_user():
    r = jwt_handler.create_access_token("", "a@b.com")
    assert r["ok"] is False


def test_create_token_empty_email():
    r = jwt_handler.create_access_token("user-1", "")
    assert r["ok"] is False


def test_create_token_bad_expiry():
    r = jwt_handler.create_access_token("user-1", "a@b.com", expires_minutes=0)
    assert r["ok"] is False


def test_verify_token_roundtrip():
    created = jwt_handler.create_access_token("user-42", "x@y.com")
    assert created["ok"] is True
    verified = jwt_handler.verify_token(created["token"])
    assert verified["ok"] is True
    assert verified["payload"]["sub"] == "user-42"
    assert verified["payload"]["email"] == "x@y.com"


def test_verify_token_invalid():
    r = jwt_handler.verify_token("not.a.real.token")
    assert r["ok"] is False
    assert r["error"] == "invalid_token"


def test_verify_token_empty():
    r = jwt_handler.verify_token("")
    assert r["ok"] is False


def test_verify_token_tampered():
    created = jwt_handler.create_access_token("user-1", "a@b.com")
    tampered = created["token"][:-4] + "XXXX"
    r = jwt_handler.verify_token(tampered)
    assert r["ok"] is False


def test_extract_bearer_ok():
    assert jwt_handler.extract_bearer_token("Bearer abc.def.ghi") == "abc.def.ghi"


def test_extract_bearer_lowercase():
    assert jwt_handler.extract_bearer_token("bearer xyz") == "xyz"


def test_extract_bearer_missing():
    assert jwt_handler.extract_bearer_token(None) is None
    assert jwt_handler.extract_bearer_token("") is None
    assert jwt_handler.extract_bearer_token("Token abc") is None
    assert jwt_handler.extract_bearer_token("Bearer") is None
    assert jwt_handler.extract_bearer_token("Bearer  ") is None


def test_extra_payload():
    r = jwt_handler.create_access_token("u", "e@f.com", extra={"role": "seller"})
    assert r["ok"] is True
    v = jwt_handler.verify_token(r["token"])
    assert v["payload"]["role"] == "seller"