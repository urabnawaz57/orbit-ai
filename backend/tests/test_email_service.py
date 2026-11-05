# File: backend/tests/test_email_service.py
# Purpose: Unit tests for email_service
# Version: 1.0.0

from unittest.mock import patch
import pytest
from backend.integrations import email_service


@pytest.mark.asyncio
async def test_invalid_email_returns_error():
    result = await email_service.send_welcome("not-an-email", "Ali", "user-1")
    assert result["ok"] is False
    assert "invalid email format" in result["error"]


@pytest.mark.asyncio
async def test_missing_api_key_skips(monkeypatch):
    monkeypatch.setattr(email_service.settings, "RESEND_API_KEY", "")
    result = await email_service.send_welcome("a@b.com", "Ali", "user-1")
    assert result["ok"] is False
    assert result["error"] == "missing_api_key"


@pytest.mark.asyncio
async def test_successful_send(monkeypatch):
    monkeypatch.setattr(email_service.settings, "RESEND_API_KEY", "test_key")
    with patch.object(email_service.resend.Emails, "send", side_effect=lambda p: {"id": "email_123"}):
        result = await email_service.send_welcome("a@b.com", "Ali", "user-1")
    assert result["ok"] is True
    assert result["result"]["id"] == "email_123"


@pytest.mark.asyncio
async def test_retry_then_fail(monkeypatch):
    monkeypatch.setattr(email_service.settings, "RESEND_API_KEY", "test_key")
    with patch.object(email_service.resend.Emails, "send", side_effect=Exception("boom")):
        result = await email_service.send_welcome("a@b.com", "Ali", "user-1")
    assert result["ok"] is False
    assert "boom" in result["error"]
