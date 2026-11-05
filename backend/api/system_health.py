# File: backend/api/system_health.py
# Purpose: Kubernetes-style health endpoints (/health /ready /live /version)
# Version: 1.0.0
# Dependencies: fastapi, os, time, datetime

import os
import time
import logging
from datetime import datetime, timezone

from fastapi import APIRouter

logger = logging.getLogger(__name__)

APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
APP_NAME = os.getenv("APP_NAME", "ORBIT Trust Core")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
_START_TIME = time.time()

router = APIRouter(prefix="/system", tags=["System"])


def _uptime_seconds():
    return round(time.time() - _START_TIME, 2)


def _check_env_var(name):
    return bool(os.getenv(name, "").strip())


def _check_supabase():
    try:
        from backend.db.supabase_client import get_supabase as get_supabase_client
        c = get_supabase_client()
        return c is not None
    except Exception:
        return False


@router.get("/health")
async def health():
    return {
        "ok": True,
        "status": "healthy",
        "service": APP_NAME,
        "version": APP_VERSION,
        "uptime_seconds": _uptime_seconds(),
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


@router.get("/live")
async def live():
    return {"ok": True, "alive": True}


@router.get("/ready")
async def ready():
    checks = {
        "supabase_url": _check_env_var("SUPABASE_URL"),
        "supabase_key": _check_env_var("SUPABASE_SERVICE_KEY"),
        "jwt_secret": _check_env_var("JWT_SECRET"),
        "google_oauth": _check_env_var("GOOGLE_CLIENT_ID"),
        "resend": _check_env_var("RESEND_API_KEY"),
        "supabase_client": _check_supabase(),
    }
    required = ["supabase_url", "supabase_key", "jwt_secret", "supabase_client"]
    all_ready = all(checks[k] for k in required)
    return {
        "ok": all_ready,
        "ready": all_ready,
        "checks": checks,
        "environment": ENVIRONMENT,
        "version": APP_VERSION,
    }


@router.get("/version")
async def version():
    return {
        "name": APP_NAME,
        "version": APP_VERSION,
        "environment": ENVIRONMENT,
        "python": os.sys.version.split()[0],
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
