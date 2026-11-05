# File: backend/tests/test_auth_api.py
# Purpose: 360-degree tests for auth endpoints
# Version: 1.1.0

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import auth as auth_api
from backend.middleware import rate_limit as rl


class FakeResp:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, t):
        self._t = t
        self._mode = None
        self._payload = None
        self._eq = {}

    def select(self, *_):
        self._mode = "select"
        return self

    def insert(self, p):
        self._mode = "insert"
        self._payload = p
        return self

    def update(self, p):
        self._mode = "update"
        self._payload = p
        return self

    def eq(self, k, v):
        self._eq[k] = v
        return self

    def limit(self, _):
        return self

    def execute(self):
        if self._mode == "select":
            rows = [r for r in self._t.rows if all(r.get(k) == v for k, v in self._eq.items())]
            return FakeResp(rows)
        if self._mode == "insert":
            row = dict(self._payload)
            row.setdefault("id", f"u-{len(self._t.rows)+1}")
            self._t.rows.append(row)
            return FakeResp([row])
        if self._mode == "update":
            updated = []
            for r in self._t.rows:
                if all(r.get(k) == v for k, v in self._eq.items()):
                    r.update(self._payload)
                    updated.append(r)
            return FakeResp(updated)
        return FakeResp([])


class FakeTable:
    def __init__(self):
        self.rows = []

    def select(self, *a):
        return FakeQuery(self).select(*a)

    def insert(self, p):
        return FakeQuery(self).insert(p)

    def update(self, p):
        return FakeQuery(self).update(p)


class FakeSupabase:
    def __init__(self):
        self.tables = {"users": FakeTable()}

    def table(self, n):
        return self.tables[n]


@pytest.fixture
def client(monkeypatch):
    rl.reset_buckets()
    app = FastAPI()
    app.include_router(auth_api.router)

    fake_sb = FakeSupabase()
    app.dependency_overrides[auth_api.get_supabase] = lambda: fake_sb

    async def fake_send(*args, **kwargs):
        return {"ok": True, "expires_at": "2026-01-02T00:00:00+00:00"}

    monkeypatch.setattr(auth_api, "send_verification_email_to_user", fake_send)

    return TestClient(app), fake_sb


VALID_REGISTER = {
    "email": "new@test.com",
    "password": "StrongPass123!",
    "full_name": "New User",
    "country": "PK",
}


# ─── Register tests ───────────────────────────────────────────
def test_register_ok(client):
    c, _ = client
    r = c.post("/api/auth/register", json=VALID_REGISTER)
    assert r.status_code == 201
    assert r.json()["ok"] is True
    assert r.json()["email"] == "new@test.com"


def test_register_duplicate(client):
    c, sb = client
    sb.tables["users"].rows.append({
        "id": "u1", "email": "a@b.com", "email_verified": False,
    })
    r = c.post("/api/auth/register", json={
        "email": "a@b.com", "password": "StrongPass123!",
        "full_name": "Dup User", "country": "PK",
    })
    assert r.status_code == 409
    assert r.json()["detail"] == "email_already_registered"


def test_register_case_insensitive_email(client):
    c, sb = client
    sb.tables["users"].rows.append({
        "id": "u1", "email": "test@b.com", "email_verified": False,
    })
    r = c.post("/api/auth/register", json={
        "email": "TEST@B.com", "password": "StrongPass123!",
        "full_name": "Dup", "country": "PK",
    })
    assert r.status_code == 409


def test_register_email_trimmed(client):
    c, _ = client
    r = c.post("/api/auth/register", json={
        "email": "  trimmed@test.com  ", "password": "StrongPass123!",
        "full_name": "  Trim User  ", "country": "  pk  ",
    })
    assert r.status_code == 201
    assert r.json()["email"] == "trimmed@test.com"


def test_register_bad_email(client):
    c, _ = client
    r = c.post("/api/auth/register", json={
        "email": "notanemail", "password": "StrongPass123!",
        "full_name": "Valid Name", "country": "PK",
    })
    assert r.status_code == 422


def test_register_bad_country(client):
    c, _ = client
    r = c.post("/api/auth/register", json={
        "email": "x@y.com", "password": "StrongPass123!",
        "full_name": "Valid Name", "country": "XX",
    })
    assert r.status_code == 422


def test_register_short_password(client):
    c, _ = client
    r = c.post("/api/auth/register", json={
        "email": "x@y.com", "password": "short",
        "full_name": "Valid Name", "country": "PK",
    })
    assert r.status_code == 422


def test_register_short_full_name(client):
    c, _ = client
    r = c.post("/api/auth/register", json={
        "email": "x@y.com", "password": "StrongPass123!",
        "full_name": "X", "country": "PK",
    })
    assert r.status_code == 422


def test_register_full_name_only_spaces(client):
    c, _ = client
    r = c.post("/api/auth/register", json={
        "email": "x@y.com", "password": "StrongPass123!",
        "full_name": "   ", "country": "PK",
    })
    assert r.status_code == 422


def test_register_password_72_bytes_max(client):
    c, _ = client
    long_password = "a" * 73
    r = c.post("/api/auth/register", json={
        "email": "x@y.com", "password": long_password,
        "full_name": "Valid Name", "country": "PK",
    })
    assert r.status_code == 422


def test_register_optional_fields_empty(client):
    c, _ = client
    r = c.post("/api/auth/register", json={
        "email": "opt@test.com", "password": "StrongPass123!",
        "full_name": "Opt User", "country": "PK",
        "company_name": "", "phone": "   ",
    })
    assert r.status_code == 201


# ─── Login tests ──────────────────────────────────────────────
def test_login_unverified(client):
    c, sb = client
    sb.tables["users"].rows.append({
        "id": "u1", "email": "a@b.com",
        "password_hash": auth_api._hash_password("StrongPass123!"),
        "email_verified": False,
    })
    r = c.post("/api/auth/login", json={"email": "a@b.com", "password": "StrongPass123!"})
    assert r.status_code == 403
    assert r.json()["detail"] == "email_not_verified"


def test_login_wrong_password(client):
    c, sb = client
    sb.tables["users"].rows.append({
        "id": "u1", "email": "a@b.com",
        "password_hash": auth_api._hash_password("RightPass123!"),
        "email_verified": True,
    })
    r = c.post("/api/auth/login", json={"email": "a@b.com", "password": "WrongPass123!"})
    assert r.status_code == 401


def test_login_unknown_email(client):
    c, _ = client
    r = c.post("/api/auth/login", json={"email": "nobody@b.com", "password": "StrongPass123!"})
    assert r.status_code == 401


def test_login_ok(client):
    c, sb = client
    sb.tables["users"].rows.append({
        "id": "u1", "email": "a@b.com",
        "password_hash": auth_api._hash_password("StrongPass123!"),
        "email_verified": True,
    })
    r = c.post("/api/auth/login", json={"email": "a@b.com", "password": "StrongPass123!"})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert "token" in r.json()
    assert r.json()["user"]["id"] == "u1"


def test_login_email_trimmed(client):
    c, sb = client
    sb.tables["users"].rows.append({
        "id": "u1", "email": "a@b.com",
        "password_hash": auth_api._hash_password("StrongPass123!"),
        "email_verified": True,
    })
    r = c.post("/api/auth/login", json={"email": "  A@B.com  ", "password": "StrongPass123!"})
    assert r.status_code == 200


# ─── Verify-email tests ───────────────────────────────────────
def test_verify_email_ok(client):
    c, sb = client
    from backend.services import email_verification_service as evs
    sb.tables["users"].rows.append({
        "id": "u1", "email": "a@b.com", "email_verified": False,
    })
    token = evs.create_verification_token("u1", "a@b.com")["token"]
    r = c.get(f"/api/auth/verify-email?token={token}")
    assert r.status_code == 200
    assert r.json()["email_verified"] is True
    assert sb.tables["users"].rows[0]["email_verified"] is True


def test_verify_email_invalid(client):
    c, _ = client
    r = c.get("/api/auth/verify-email?token=not.a.real.token.xxxxx")
    assert r.status_code == 400


def test_verify_email_wrong_purpose(client):
    c, sb = client
    from backend.auth import jwt_handler
    sb.tables["users"].rows.append({"id": "u1", "email": "a@b.com", "email_verified": False})
    normal = jwt_handler.create_access_token("u1", "a@b.com")["token"]
    r = c.get(f"/api/auth/verify-email?token={normal}")
    assert r.status_code == 400


def test_verify_email_idempotent(client):
    c, sb = client
    from backend.services import email_verification_service as evs
    sb.tables["users"].rows.append({
        "id": "u1", "email": "a@b.com", "email_verified": True,
    })
    token = evs.create_verification_token("u1", "a@b.com")["token"]
    r = c.get(f"/api/auth/verify-email?token={token}")
    assert r.status_code == 200
    assert r.json().get("already_verified") is True