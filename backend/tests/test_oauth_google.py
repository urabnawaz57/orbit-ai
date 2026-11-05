# File: backend/tests/test_oauth_google.py
# Purpose: Tests for Google OAuth service + /api/auth/oauth/google
# Version: 1.0.0

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services import oauth_google_service as og


client = TestClient(app)


def _profile(**overrides):
    d = {
        "sub": "google-sub-123",
        "email": "test@example.com",
        "email_verified": True,
        "name": "Test User",
        "picture": "https://example.com/pic.jpg",
        "locale": "en",
        "given_name": "Test",
        "family_name": "User",
    }
    d.update(overrides)
    return d


# ═══ verify_google_id_token — early validation ═══
def test_verify_empty_token():
    with pytest.raises(ValueError, match="empty_id_token"):
        og.verify_google_id_token("")


def test_verify_no_client_id_configured():
    with patch.object(og, "GOOGLE_CLIENT_ID", ""):
        with pytest.raises(ValueError, match="google_client_id_not_configured"):
            og.verify_google_id_token("fake")


def test_verify_invalid_token():
    with patch.object(og, "GOOGLE_CLIENT_ID", "test-client-id"):
        with patch("backend.services.oauth_google_service.google_id_token.verify_oauth2_token",
                   side_effect=Exception("bad token")):
            with pytest.raises(ValueError, match="invalid_google_token"):
                og.verify_google_id_token("fake", client_id="test-client-id")


def test_verify_success():
    claims = {
        "iss": "accounts.google.com",
        "email": "USER@Example.COM",
        "email_verified": True,
        "name": "Jane Doe",
        "sub": "abc",
        "picture": "https://x/y.jpg",
        "locale": "en",
    }
    with patch("backend.services.oauth_google_service.google_id_token.verify_oauth2_token",
               return_value=claims):
        p = og.verify_google_id_token("fake", client_id="cid")
    assert p["email"] == "user@example.com"
    assert p["name"] == "Jane Doe"
    assert p["email_verified"] is True


def test_verify_wrong_issuer():
    claims = {"iss": "evil.com", "email": "a@b.c", "email_verified": True}
    with patch("backend.services.oauth_google_service.google_id_token.verify_oauth2_token",
               return_value=claims):
        with pytest.raises(ValueError, match="invalid_issuer"):
            og.verify_google_id_token("fake", client_id="cid")


def test_verify_email_not_verified():
    claims = {"iss": "accounts.google.com", "email": "a@b.c", "email_verified": False}
    with patch("backend.services.oauth_google_service.google_id_token.verify_oauth2_token",
               return_value=claims):
        with pytest.raises(ValueError, match="email_not_verified"):
            og.verify_google_id_token("fake", client_id="cid")


# ═══ find_or_create_user ═══
def test_find_or_create_invalid_profile():
    r = og.find_or_create_user({"foo": "bar"})
    assert r["ok"] is False
    assert r["error"] == "invalid_profile"


def test_find_or_create_no_supabase():
    with patch.object(og, "_get_supabase", return_value=None):
        r = og.find_or_create_user(_profile())
    assert r["ok"] is False
    assert r["error"] == "supabase_not_configured"


def test_find_or_create_existing_user():
    mock = MagicMock()
    mock.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = \
        MagicMock(data=[{"id": "u1", "email": "test@example.com",
                          "role": "user", "is_blocked": False}])
    r = og.find_or_create_user(_profile(), client=mock)
    assert r["ok"] is True
    assert r["created"] is False
    assert r["user"]["id"] == "u1"


def test_find_or_create_blocked_user():
    mock = MagicMock()
    mock.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = \
        MagicMock(data=[{"id": "u1", "email": "test@example.com",
                          "is_blocked": True}])
    r = og.find_or_create_user(_profile(), client=mock)
    assert r["ok"] is False
    assert r["error"] == "account_blocked"


def test_find_or_create_new_user():
    mock = MagicMock()
    # 1st call: find → empty
    mock.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = \
        MagicMock(data=[])
    # 2nd call: insert → returns new row
    mock.table.return_value.insert.return_value.execute.return_value = \
        MagicMock(data=[{"id": "new-id", "email": "test@example.com",
                         "role": "user", "is_blocked": False}])
    with patch("passlib.hash.bcrypt.hash", return_value="$2b$fake"):
        r = og.find_or_create_user(_profile(), client=mock)
    assert r["ok"] is True
    assert r["created"] is True
    assert r["user"]["id"] == "new-id"


# ═══ API ═══
def test_api_health():
    r = client.get("/api/auth/oauth/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_api_missing_token():
    r = client.post("/api/auth/oauth/google", json={"id_token": ""})
    assert r.status_code == 400
    assert "missing_id_token" in r.json()["detail"]


def test_api_invalid_token():
    with patch.object(og, "GOOGLE_CLIENT_ID", "test-cid"):
        with patch("backend.services.oauth_google_service.google_id_token.verify_oauth2_token",
                   side_effect=Exception("bad")):
            r = client.post("/api/auth/oauth/google", json={"id_token": "fake"})
    assert r.status_code == 401


def test_api_success_existing_user():
    claims = {"iss": "accounts.google.com", "email": "u@e.com",
              "email_verified": True, "name": "U", "sub": "s"}
    mock = MagicMock()
    mock.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = \
        MagicMock(data=[{"id": "u1", "email": "u@e.com", "role": "user",
                          "full_name": "U", "kyc_status": "pending",
                          "trust_score": 50, "email_verified": True,
                          "is_blocked": False}])
    with patch.object(og, "GOOGLE_CLIENT_ID", "cid"), \
         patch("backend.services.oauth_google_service.google_id_token.verify_oauth2_token",
               return_value=claims), \
         patch("backend.services.oauth_google_service._get_supabase", return_value=mock):
        r = client.post("/api/auth/oauth/google", json={"id_token": "fake"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["token"]
    assert body["user"]["email"] == "u@e.com"
