# File: backend/middleware/rate_limit.py
# Purpose: In-memory sliding-window rate limiter (per user OR per IP)
# Version: 1.1.0
# Dependencies: fastapi

import logging
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import Depends, HTTPException, Request, status

from backend.auth.middleware import get_current_user

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_buckets: dict[str, deque[float]] = defaultdict(deque)


def _log(level: str, action: str, message: str, user_id: str | None = None) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id or "system",
        "action": action,
        "message": message,
    }
    getattr(logger, level, logger.info)(entry)


def check_rate(key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
    if max_requests <= 0 or window_seconds <= 0:
        raise ValueError("max_requests and window_seconds must be positive")
    now = time.monotonic()
    cutoff = now - window_seconds
    with _lock:
        bucket = _buckets[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_requests:
            retry_after = int(window_seconds - (now - bucket[0])) + 1
            return False, max(1, retry_after)
        bucket.append(now)
        return True, 0


def reset_buckets() -> None:
    with _lock:
        _buckets.clear()


def _client_key(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def rate_limit(max_requests: int = 30, window_seconds: int = 60, scope: str = "default"):
    """Authenticated rate limit — uses user_id."""
    async def _dep(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        user_id = user.get("user_id") or "anon"
        key = f"{scope}:user:{user_id}"
        allowed, retry_after = check_rate(key, max_requests, window_seconds)
        if not allowed:
            _log("warning", "rate_limit", f"blocked key={key} retry_after={retry_after}s", user_id)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="rate_limited",
                headers={"Retry-After": str(retry_after)},
            )
        return user
    return _dep


def rate_limit_public(
    max_requests: int = 30,
    window_seconds: int = 60,
    scope: str = "public",
    key_func: Callable[[Request], str] | None = None,
):
    """Public rate limit — uses IP (no auth required)."""
    async def _dep(request: Request) -> None:
        key_part = (key_func(request) if key_func else _client_key(request)) or "unknown"
        key = f"{scope}:ip:{key_part}"
        allowed, retry_after = check_rate(key, max_requests, window_seconds)
        if not allowed:
            _log("warning", "rate_limit_public",
                 f"blocked key={key} retry_after={retry_after}s")
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="rate_limited",
                headers={"Retry-After": str(retry_after)},
            )
        return None
    return _dep