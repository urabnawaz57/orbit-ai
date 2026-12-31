import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import BackgroundTasks, FastAPI
import jwt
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
    payload = jwt.decode(response.json()["access_token"], options={"verify_signature": False})
    assert response.json()["expires_in"] == 1800
    assert payload["exp"] - payload["iat"] == 1800
    assert client.get("/api/admin/session", headers={"Authorization": f"Bearer {response.json()['access_token']}"}).status_code == 200


def test_admin_pin_is_accepted(monkeypatch):
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("ADMIN_PIN", "123456")
    monkeypatch.setenv("JWT_SECRET", "test-secret-with-at-least-thirty-two-characters")
    app = FastAPI()
    app.include_router(admin_auth.router, prefix="/api/admin")

    response = TestClient(app).post("/api/admin/login", json={"pin": "123456"})

    assert response.status_code == 200
    assert response.json()["expires_in"] == 1800


def test_admin_payment_approval_stacks_credits_and_schedules_confirmation(monkeypatch):
    rpc = Mock(return_value=SimpleNamespace(execute=lambda: SimpleNamespace(data={
        "ok": True, "plan_id": "growth_pack", "credits": 500,
        "scans_limit": 715, "user_id": "user-1",
    })))
    profile_query = Mock()
    profile_query.select.return_value = profile_query
    profile_query.eq.return_value = profile_query
    profile_query.limit.return_value = profile_query
    profile_query.execute.return_value = SimpleNamespace(data=[{
        "email": "customer@example.com", "full_name": "Customer",
    }])
    client = SimpleNamespace(rpc=rpc, table=Mock(return_value=profile_query))
    monkeypatch.setattr(master_admin, "auth", lambda request: {})
    monkeypatch.setattr(master_admin, "sb", lambda: client)
    background_tasks = BackgroundTasks()

    result = asyncio.run(master_admin.approve(
        "payment-1", request=object(), background_tasks=background_tasks))

    assert result["ok"] is True
    assert result["credits"] == 500
    assert result["scans_limit"] == 715
    assert result["user_id"] == "user-1"
    rpc.assert_called_once_with("approve_payment_request", {"p_payment_id": "payment-1"})
    assert len(background_tasks.tasks) == 1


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


def test_signup_and_stacked_manual_approval_migration_contract():
    migration = Path(__file__).resolve().parents[2] / "Supabase" / "migrations" / "0037_fix_signup_and_stacking.sql"
    sql = migration.read_text(encoding="utf-8").lower()

    assert "create or replace function public.handle_new_user()" in sql
    assert "security definer" in sql
    assert "on conflict (id) do update" in sql
    assert "scans_limit = coalesce(scans_limit, 0) + v_credits" in sql
    assert "for update" in sql
    assert "where id = p_payment_id and status = 'pending'" in sql
    assert "coalesce(v_payment.credits_to_add, v_payment.credits)" in sql
    assert "v_expected := 2999" in sql
    assert "v_expected := 6499" in sql
    assert "v_expected := 11999" in sql
    assert "v_credits * 10.5" in sql
