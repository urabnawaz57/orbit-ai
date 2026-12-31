import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from backend.api import auth_sync
from backend.services.pricing import purchase_details


@pytest.mark.parametrize(
    ("credits", "expected"),
    [(1001, "11011.00"), (2000, "22000.00"), (2001, "21010.50"), (10000, "105000.00")],
)
def test_custom_enterprise_pricing_respects_tiers_and_floor(credits, expected):
    details = purchase_details("custom_enterprise", credits)
    assert details[1] == credits
    assert str(details[2]) == expected
    assert details[2] / credits >= 10.5


@pytest.mark.parametrize("credits", [1000, 10001, 0, None])
def test_custom_enterprise_rejects_out_of_range_credits(credits):
    assert purchase_details("custom_enterprise", credits) is None


def test_profile_sync_requires_email_verification(monkeypatch):
    auth_client = SimpleNamespace(auth=SimpleNamespace(get_user=Mock(return_value=SimpleNamespace(
        user=SimpleNamespace(email_confirmed_at=None)
    ))))
    monkeypatch.setattr(auth_sync, "create_client", lambda *_: auth_client)

    with pytest.raises(HTTPException) as error:
        asyncio.run(auth_sync.sync_profile("Bearer verified-token"))

    assert error.value.status_code == 403


def test_profile_sync_heals_profile_without_resetting_existing_credits(monkeypatch):
    user = SimpleNamespace(
        id="user-1", email="owner@example.com", email_confirmed_at="2026-01-01T00:00:00Z",
        user_metadata={"full_name": "A. Owner", "company_name": "Trade Co"},
    )
    auth_client = SimpleNamespace(auth=SimpleNamespace(get_user=Mock(return_value=SimpleNamespace(user=user))))
    monkeypatch.setattr(auth_sync, "create_client", lambda *_: auth_client)
    execute = Mock(return_value=SimpleNamespace(data=[{
        "id": "user-1", "email": "owner@example.com", "full_name": "A. Owner",
        "company_name": "Trade Co", "plan": "business_pro", "scans_used": 12, "scans_limit": 1015,
    }]))
    rpc = Mock(return_value=SimpleNamespace(execute=execute))
    monkeypatch.setattr(auth_sync.database_service, "get_supabase_client", lambda: SimpleNamespace(rpc=rpc))

    result = asyncio.run(auth_sync.sync_profile("Bearer verified-token"))

    assert result["full_name"] == "A. Owner"
    assert result["company_name"] == "Trade Co"
    assert result["scans_limit"] == 1015
    rpc.assert_called_once_with("sync_user_profile", {
        "p_user_id": "user-1", "p_email": "owner@example.com",
        "p_full_name": "A. Owner", "p_company_name": "Trade Co",
    })
