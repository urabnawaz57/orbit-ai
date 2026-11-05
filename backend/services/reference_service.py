# File: backend/services/reference_service.py
# Purpose: Generate unique human-readable reference codes for bank transfers
# Version: 1.0.0
# Dependencies: supabase, secrets

import logging
import secrets
import string
from typing import Any

from supabase import Client

logger = logging.getLogger(__name__)

ALPHABET = string.ascii_uppercase + string.digits
EXCLUDE = {"O", "0", "I", "1"}  # avoid confusion
SAFE = "".join(c for c in ALPHABET if c not in EXCLUDE)
PREFIX = "ORBIT-"
CODE_LEN = 8
MAX_ATTEMPTS = 12


def _generate_code() -> str:
    suffix = "".join(secrets.choice(SAFE) for _ in range(CODE_LEN))
    return f"{PREFIX}{suffix}"


def generate_unique_reference(supabase: Client) -> str:
    """Generate a unique reference code, verified against DB."""
    for _ in range(MAX_ATTEMPTS):
        code = _generate_code()
        try:
            r = supabase.table("transactions").select("id").eq("reference_code", code).limit(1).execute()
            rows = getattr(r, "data", None) or []
            if not rows:
                return code
        except Exception as exc:
            logger.warning({"action": "generate_unique_reference", "error": str(exc)})
            # On error, try next attempt
            continue
    # Last resort — longer code
    return f"{PREFIX}{secrets.token_hex(6).upper()}"