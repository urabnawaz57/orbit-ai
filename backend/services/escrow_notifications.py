# File: backend/services/escrow_notifications.py
# Purpose: Best-effort email notifications for escrow events (fund/release/refund)
# Version: 1.0.0
# Dependencies: backend.integrations.email_service, backend.db.supabase_client

import logging
from datetime import datetime, timezone
from typing import Any

from supabase import Client

from backend.integrations import email_service

logger = logging.getLogger(__name__)


def _log(level: str, action: str, message: str,
         user_id: str | None = None,
         transaction_id: str | None = None) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id or "system",
        "transaction_id": transaction_id or "-",
        "action": action,
        "message": message,
    }
    getattr(logger, level, logger.info)(entry)


def _fetch_user(supabase: Client, user_id: str) -> dict[str, Any] | None:
    try:
        resp = supabase.table("users").select("id,email,full_name").eq("id", user_id).limit(1).execute()
        data = getattr(resp, "data", None) or []
        return data[0] if data else None
    except Exception as exc:
        _log("error", "fetch_user", f"failed: {exc}", user_id)
        return None


async def _notify_both(
    supabase: Client,
    escrow: dict[str, Any],
    transaction: dict[str, Any],
    status: str,
) -> None:
    """Send best-effort email to both buyer and seller. Never raises."""
    try:
        amount = escrow.get("amount")
        currency = transaction.get("currency", "USD")
        tx_id = transaction.get("id") or escrow.get("transaction_id")
        if not isinstance(amount, int) or amount <= 0:
            _log("warning", "notify_both", "invalid amount; skipping email", transaction_id=tx_id)
            return

        for role_key in ("buyer_id", "seller_id"):
            uid = transaction.get(role_key)
            if not uid:
                continue
            user = _fetch_user(supabase, uid)
            if not user or not user.get("email"):
                continue
            try:
                await email_service.send_escrow_notification(
                    to_email=user["email"],
                    user_id=uid,
                    transaction_id=tx_id,
                    escrow_status=status,
                    amount_cents=amount,
                    currency=currency,
                )
            except Exception as exc:
                _log("warning", "notify_both",
                     f"email to {role_key} failed: {exc}", uid, tx_id)
    except Exception as exc:
        _log("error", "notify_both", f"unexpected: {exc}", transaction_id=escrow.get("transaction_id"))


async def notify_escrow_funded(supabase: Client, escrow: dict[str, Any], transaction: dict[str, Any]) -> None:
    await _notify_both(supabase, escrow, transaction, "held")


async def notify_escrow_released(supabase: Client, escrow: dict[str, Any], transaction: dict[str, Any]) -> None:
    await _notify_both(supabase, escrow, transaction, "released")


async def notify_escrow_refunded(supabase: Client, escrow: dict[str, Any], transaction: dict[str, Any]) -> None:
    await _notify_both(supabase, escrow, transaction, "refunded")