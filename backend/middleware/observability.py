# File: backend/middleware/observability.py
# Purpose: Request ID tracking + structured JSON logging middleware
# Version: 1.0.0
# Dependencies: time, uuid, json, logging, starlette

import time
import uuid
import json
import logging
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("orbit.access")

REQUEST_ID_HEADER = "X-Request-Id"


def _now_iso():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """Adds request ID + logs every request as JSON."""

    async def dispatch(self, request, call_next):
        rid = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:16]
        request.state.request_id = rid

        start = time.perf_counter()
        status_code = 500
        error = None
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers[REQUEST_ID_HEADER] = rid
            return response
        except Exception as exc:
            error = str(exc)
            raise
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            entry = {
                "ts": _now_iso(),
                "level": "error" if error else "info",
                "kind": "access",
                "request_id": rid,
                "method": request.method,
                "path": request.url.path,
                "status": status_code,
                "duration_ms": duration_ms,
                "client": request.client.host if request.client else None,
                "user_agent": (request.headers.get("user-agent") or "")[:120],
            }
            if error:
                entry["error"] = error[:200]
            logger.info(json.dumps(entry))


def configure_structured_logging(level=logging.INFO):
    """Configure root logger to emit JSON in production, plain in dev."""
    import os
    is_prod = os.getenv("ENVIRONMENT", "development").lower() == "production"

    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)

    handler = logging.StreamHandler()
    if is_prod:
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        ))
    root.addHandler(handler)


class _JsonFormatter(logging.Formatter):
    def format(self, record):
        base = {
            "ts": _now_iso(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            base["exc"] = self.formatException(record.exc_info)[:500]
        return json.dumps(base)
