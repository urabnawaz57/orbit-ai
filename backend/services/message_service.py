# File: backend/services/message_service.py
# Purpose: Per-transaction chat (send/list) with participant guard
# Version: 1.0.0
# Dependencies: supabase, backend.config

import logging
from datetime import datetime, timezone
from typing import Any

from supabase import Client

from backend.services.escrow_helpers import log_event, validate_uuid

logger = logging.getLogger(__name__)

MAX_BODY_LEN = 2000
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
SYSTEM_USER_ID = "00000000-0000-0000-0000-000000000000"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_body(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("body must be a string")
    body = raw.strip()
    if len(body) < 1:
        raise ValueError("body cannot be empty")
    if len(body) > MAX_BODY_LEN:
        raise ValueError(f"body too long (max {MAX_BODY_LEN})")
    return body


def _fetch_tx(supabase: Client, tx_id: str) -> dict[str, Any] | None:
    try:
        r = supabase.table("transactions").select("id,buyer_id,seller_id,status").eq("id", tx_id).limit(1).execute()
        rows = getattr(r, "data", None) or []
        return rows[0] if rows else None
    except Exception as exc:
        log_event("error", "fetch_transaction", f"failed: {exc}", transaction_id=tx_id)
        raise


def _is_participant(tx: dict[str, Any], user_id: str) -> bool:
    return tx.get("buyer_id") == user_id or tx.get("seller_id") == user_id


async def send_message(
    supabase: Client,
    transaction_id: str,
    sender_id: str,
    body: str,
    is_system: bool = False,
) -> dict[str, Any]:
    try:
        validate_uuid(transaction_id, "transaction_id")
        if not is_system:
            validate_uuid(sender_id, "sender_id")

        text = _normalize_body(body)
        tx = _fetch_tx(supabase, transaction_id)
        if not tx:
            return {"ok": False, "error": "transaction_not_found"}

        if not is_system and not _is_participant(tx, sender_id):
            return {"ok": False, "error": "not_a_participant"}

        row = {
            "transaction_id": transaction_id,
            "sender_id": SYSTEM_USER_ID if is_system else sender_id,
            "body": text,
            "is_system": bool(is_system),
        }
        try:
            r = supabase.table("messages").insert(row).execute()
            created = (getattr(r, "data", None) or [{}])[0]
        except Exception as exc:
            log_event("error", "send_message", f"insert failed: {exc}", sender_id, transaction_id)
            return {"ok": False, "error": "insert_failed"}

        log_event("info", "send_message", "message sent", sender_id, transaction_id)
        return {"ok": True, "message": created}
    except ValueError as exc:
        return {"ok": False, "error": f"validation:{exc}"}
    except Exception as exc:
        log_event("error", "send_message", f"unexpected: {exc}", sender_id, transaction_id)
        return {"ok": False, "error": "internal_error"}


async def list_messages(
    supabase: Client,
    transaction_id: str,
    user_id: str,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
    before: str | None = None,
) -> dict[str, Any]:
    try:
        validate_uuid(transaction_id, "transaction_id")
        validate_uuid(user_id, "user_id")

        if not isinstance(limit, int) or limit < 1 or limit > MAX_PAGE_SIZE:
            limit = DEFAULT_PAGE_SIZE
        if not isinstance(offset, int) or offset < 0:
            offset = 0

        tx = _fetch_tx(supabase, transaction_id)
        if not tx:
            return {"ok": False, "error": "transaction_not_found"}
        if not _is_participant(tx, user_id):
            return {"ok": False, "error": "not_a_participant"}

        try:
            q = (
                supabase.table("messages")
                .select("*")
                .eq("transaction_id", transaction_id)
            )
            if before:
                q = q.lt("created_at", before)
            q = q.order("created_at", desc=True).limit(limit + 1)
            r = q.execute()
            rows = getattr(r, "data", None) or []
        except Exception as exc:
            log_event("error", "list_messages", f"query failed: {exc}", user_id, transaction_id)
            return {"ok": False, "error": "list_failed"}

        has_more = len(rows) > limit
        page = rows[:limit]
        page.reverse()

        return {
            "ok": True,
            "messages": page,
            "has_more": has_more,
            "count": len(page),
        }
    except ValueError as exc:
        return {"ok": False, "error": f"validation:{exc}"}
    except Exception as exc:
        log_event("error", "list_messages", f"unexpected: {exc}", user_id, transaction_id)
        return {"ok": False, "error": "internal_error"}