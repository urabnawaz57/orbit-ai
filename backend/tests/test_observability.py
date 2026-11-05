# File: backend/tests/test_observability.py
# Purpose: Tests for observability middleware + system health endpoints
# Version: 1.0.0

import json
import logging

from fastapi.testclient import TestClient

from backend.main import app
from backend.middleware.observability import (
    REQUEST_ID_HEADER, ObservabilityMiddleware, _JsonFormatter,
)


client = TestClient(app)


# ═══ SYSTEM HEALTH ═══
def test_system_health():
    r = client.get("/system/health")
    assert r.status_code == 200
    b = r.json()
    assert b["ok"] is True
    assert b["status"] == "healthy"
    assert "uptime_seconds" in b


def test_system_live():
    r = client.get("/system/live")
    assert r.status_code == 200
    assert r.json()["alive"] is True


def test_system_ready():
    r = client.get("/system/ready")
    assert r.status_code == 200
    b = r.json()
    assert "checks" in b
    assert "supabase_url" in b["checks"]
    assert "supabase_client" in b["checks"]


def test_system_version():
    r = client.get("/system/version")
    assert r.status_code == 200
    b = r.json()
    assert b["name"]
    assert b["version"]
    assert b["python"]


# ═══ REQUEST ID MIDDLEWARE ═══
def test_request_id_header_generated():
    r = client.get("/system/health")
    assert REQUEST_ID_HEADER in r.headers
    assert len(r.headers[REQUEST_ID_HEADER]) >= 8


def test_request_id_preserved_when_provided():
    rid = "custom-rid-abc123"
    r = client.get("/system/health", headers={REQUEST_ID_HEADER: rid})
    assert r.headers[REQUEST_ID_HEADER] == rid


def test_request_id_unique_across_requests():
    r1 = client.get("/system/health")
    r2 = client.get("/system/health")
    assert r1.headers[REQUEST_ID_HEADER] != r2.headers[REQUEST_ID_HEADER]


# ═══ JSON FORMATTER ═══
def test_json_formatter_produces_valid_json():
    fmt = _JsonFormatter()
    rec = logging.LogRecord(
        name="test", level=logging.INFO, pathname=__file__,
        lineno=1, msg="hello world", args=(), exc_info=None,
    )
    out = fmt.format(rec)
    parsed = json.loads(out)
    assert parsed["level"] == "info"
    assert parsed["logger"] == "test"
    assert parsed["msg"] == "hello world"
    assert "ts" in parsed


def test_json_formatter_handles_exception():
    fmt = _JsonFormatter()
    try:
        raise ValueError("boom")
    except ValueError:
        import sys
        rec = logging.LogRecord(
            name="x", level=logging.ERROR, pathname=__file__,
            lineno=1, msg="fail", args=(), exc_info=sys.exc_info(),
        )
    out = fmt.format(rec)
    parsed = json.loads(out)
    assert parsed["level"] == "error"
    assert "exc" in parsed
    assert "ValueError" in parsed["exc"]


# ═══ MIDDLEWARE CONFIGURED ═══
def test_middleware_is_installed():
    has_obs = any(
        m.cls is ObservabilityMiddleware
        for m in app.user_middleware
        if hasattr(m, "cls")
    )
    assert has_obs is True
