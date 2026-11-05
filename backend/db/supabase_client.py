# File: backend/db/supabase_client.py
# Purpose: Supabase service-role client (server-side only)
# Version: 1.0.0
# Dependencies: supabase, backend.config

import logging
from functools import lru_cache

from supabase import Client, create_client

from backend.config import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_supabase() -> Client:
    """Cached service-role Supabase client."""
    if not settings.SUPABASE_URL:
        raise ValueError("SUPABASE_URL is not set")
    if not settings.SUPABASE_SERVICE_KEY:
        raise ValueError("SUPABASE_SERVICE_KEY is not set")
    try:
        return create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_KEY)
    except Exception as exc:
        logger.error({
            "action": "get_supabase",
            "message": f"client creation failed: {exc}",
        })
        raise