# File: backend/tests/test_middleware.py
# Purpose: Unit tests for auth middleware dependency
# Version: 1.0.0
# Dependencies: pytest, fastapi, backend.auth.middleware

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from backend.auth import jwt_handler, middleware


def _creds(token: str | None) -> HTTPAuthorizationCredentials | None:
    if token is None:
        return None
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


@pytest.mark.asyncio
async def test_missing_token_raises_401():
    with pytest.raises(HTTPException) as exc:
        await middleware.get_current_user(request=None, credentials=None)
    assert exc.value.status_code == 401
    assert exc.value.detail == "missing_token"


@pytest.mark.asyncio
async def test_invalid_token_raises_401():
    with pytest.raises(HTTPException) as exc:
        await middleware.get_current_user(request=None, credentials=_creds("bad.token.x"))
    assert exc.value.status_code == 401
    assert exc.value.detail == "invalid_token"


@pytest.mark.asyncio
async def test_valid_token_returns_user():
    created = jwt_handler.create_access_token("user-7", "u@e.com")
    assert created["ok"]
    user = await middleware.get_current_user(
        request=None, credentials=_creds(created["token"])
    )
    assert user["user_id"] == "user-7"
    assert user["email"] == "u@e.com"


@pytest.mark.asyncio
async def test_require_role_ok():
    created = jwt_handler.create_access_token(
        "u1", "a@b.com", extra={"role": "admin"}
    )
    user = await middleware.get_current_user(
        request=None, credentials=_creds(created["token"])
    )
    result = await middleware.require_role("admin", user=user)
    assert result["user_id"] == "u1"


@pytest.mark.asyncio
async def test_require_role_forbidden():
    created = jwt_handler.create_access_token(
        "u1", "a@b.com", extra={"role": "buyer"}
    )
    user = await middleware.get_current_user(
        request=None, credentials=_creds(created["token"])
    )
    with pytest.raises(HTTPException) as exc:
        await middleware.require_role("admin", user=user)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_require_role_missing_role():
    created = jwt_handler.create_access_token("u1", "a@b.com")
    user = await middleware.get_current_user(
        request=None, credentials=_creds(created["token"])
    )
    with pytest.raises(HTTPException) as exc:
        await middleware.require_role("admin", user=user)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_require_role_empty_required():
    user = {"user_id": "u1", "email": "a@b.com", "claims": {"role": "admin"}}
    with pytest.raises(HTTPException) as exc:
        await middleware.require_role("  ", user=user)
    assert exc.value.status_code == 500