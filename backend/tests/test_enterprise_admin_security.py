import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import admin_auth, master_admin
from backend.services import usage_service


def test_admin_session_requires_password_and_uses_http_only_cookie(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("JWT_SECRET", "test-secret-with-at-least-thirty-two-characters")
    monkeypatch.setenv("ENVIRONMENT", "test")
    app = FastAPI()
    app.include_router(admin_auth.router, prefix="/api/admin")
    client = TestClient(app)

    assert client.get("/api/admin/session").status_code == 401
    assert client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    response = client.post("/api/admin/login", json={"password": "test-admin-password"})

    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "admin_token=" in cookie
    assert "HttpOnly" in cookie
    assert client.get("/api/admin/session").status_code == 200


def test_approval_uses_atomic_database_rpc(monkeypatch):
    rpc = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data={
        "ok": True, "plan_id": "starter_pack", "credits": 50,
    })))
    client = SimpleNamespace(rpc=rpc)
    monkeypatch.setattr(master_admin, "auth", lambda request: {})
    monkeypatch.setattr(master_admin, "sb", lambda: client)

    result = asyncio.run(master_admin.approve("payment-1", request=object()))

    assert result == {"ok": True, "plan_id": "starter_pack", "credits": 50}
    rpc.assert_called_once_with("approve_payment_request", {"p_payment_id": "payment-1"})


def test_scan_consumption_uses_atomic_idempotent_rpc():
    execute = Mock(return_value=SimpleNamespace(data={
        "blocked": False, "duplicate": False, "scans_used": 1, "scans_limit": 15, "remaining": 14,
    }))
    rpc = Mock(return_value=SimpleNamespace(execute=execute))
    previous = usage_service._client
    usage_service._client = SimpleNamespace(rpc=rpc)
    try:
        result = usage_service.consume_scan("user-1", "analysis-1")
    finally:
        usage_service._client = previous

    assert result["remaining"] == 14
    rpc.assert_called_once_with("consume_scan", {"p_user_id": "user-1", "p_analysis_id": "analysis-1"})


def test_credit_migration_locks_user_row_and_deduplicates_analysis_ids():
    migration = Path(__file__).resolve().parents[2] / "Supabase" / "migrations" / "0036_enterprise_account_billing.sql"
    sql = migration.read_text(encoding="utf-8").lower()

    assert "for update" in sql
    assert "primary key (user_id, analysis_id)" in sql
    assert "approve_payment_request" in sql
