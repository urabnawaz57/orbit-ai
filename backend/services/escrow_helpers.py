# File: backend/services/escrow_helpers.py
# Purpose: Validation and DB helpers for escrow service
# Version: 1.0.0
# Dependencies: supabase, backend.config

import logging
import re
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

ALLOWED_CURRENCIES = frozenset({"USD", "PKR", "AED"})
UUID_REGEX = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def log_event(level, action, message, user_id=None, transaction_id=None):
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id or "system",
        "transaction_id": transaction_id or "-",
        "action": action,
        "message": message,
    }
    getattr(logger, level, logger.info)(entry)


def validate_uuid(value, name):
    if not isinstance(value, str) or not UUID_REGEX.match(value):
        raise ValueError(f"{name} must be a valid UUID")


def validate_amount(amount_cents):
    if not isinstance(amount_cents, int) or isinstance(amount_cents, bool):
        raise ValueError("amount_cents must be an integer")
    if amount_cents <= 0:
        raise ValueError("amount_cents must be positive")


def validate_currency(currency):
    if not isinstance(currency, str) or currency not in ALLOWED_CURRENCIES:
        raise ValueError(f"currency must be one of {sorted(ALLOWED_CURRENCIES)}")


async def fetch_transaction(supabase, transaction_id):
    try:
        resp = supabase.table("transactions").select("*").eq("id", transaction_id).limit(1).execute()
        data = getattr(resp, "data", None) or []
        return data[0] if data else None
    except Exception as exc:
        log_event("error", "fetch_transaction", f"failed: {exc}", transaction_id=transaction_id)
        raise


async def fetch_escrow_by_transaction(supabase, transaction_id):
    try:
        resp = supabase.table("escrows").select("*").eq("transaction_id", transaction_id).limit(1).execute()
        data = getattr(resp, "data", None) or []
        return data[0] if data else None
    except Exception as exc:
        log_event("error", "fetch_escrow_by_transaction", f"failed: {exc}", transaction_id=transaction_id)
        raise


async def fetch_escrow_by_id(supabase, escrow_id):
    try:
        resp = supabase.table("escrows").select("*").eq("id", escrow_id).limit(1).execute()
        data = getattr(resp, "data", None) or []
        return data[0] if data else None
    except Exception as exc:
        log_event("error", "fetch_escrow_by_id", f"failed: {exc}")
        raise


async def update_transaction_status(supabase, transaction_id, new_status):
    try:
        resp = supabase.table("transactions").update({"status": new_status}).eq("id", transaction_id).execute()
        return getattr(resp, "data", None)
    except Exception as exc:
        log_event("error", "update_transaction_status", f"failed: {exc}", transaction_id=transaction_id)
        raise


async def update_escrow_status(supabase, escrow_id, new_status):
    try:
        resp = supabase.table("escrows").update({"status": new_status}).eq("id", escrow_id).execute()
        return getattr(resp, "data", None)
    except Exception as exc:
        log_event("error", "update_escrow_status", f"failed: {exc}")
        raise