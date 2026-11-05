# File: backend/services/seller_invitation_service.py
# Purpose: Best-effort invitation email to seller when buyer creates transaction
# Version: 1.0.0
# Dependencies: backend.integrations.email_service, backend.config

import logging
from datetime import datetime, timezone
from typing import Any

from supabase import Client

from backend.config import settings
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


def _build_view_link(transaction_id: str) -> str:
    base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    return f"{base}/transactions/{transaction_id}"


async def send_seller_invitation(supabase: Client, transaction: dict[str, Any]) -> dict[str, Any]:
    try:
        tx_id = transaction.get("id")
        seller_id = transaction.get("seller_id")
        buyer_id = transaction.get("buyer_id")
        if not tx_id or not seller_id:
            return {"ok": False, "error": "invalid_transaction"}

        try:
            resp = supabase.table("users").select("id,email,full_name").eq("id", seller_id).limit(1).execute()
            data = getattr(resp, "data", None) or []
            seller = data[0] if data else None
        except Exception as exc:
            _log("error", "send_seller_invitation", f"fetch seller failed: {exc}", transaction_id=tx_id)
            return {"ok": False, "error": "fetch_seller_failed"}

        if not seller or not seller.get("email"):
            _log("warning", "send_seller_invitation", "seller not registered", transaction_id=tx_id)
            return {"ok": False, "error": "seller_not_found"}

        buyer_name = "A buyer"
        try:
            resp = supabase.table("users").select("full_name").eq("id", buyer_id).limit(1).execute()
            data = getattr(resp, "data", None) or []
            if data:
                buyer_name = data[0].get("full_name") or buyer_name
        except Exception:
            pass

        amount = transaction.get("amount")
        currency = transaction.get("currency", "USD")
        view_link = _build_view_link(tx_id)

        result = await email_service.send_seller_invitation(
            to_email=seller["email"],
            seller_name=seller.get("full_name") or "there",
            buyer_name=buyer_name,
            transaction_id=tx_id,
            amount_cents=amount if isinstance(amount, int) else 0,
            currency=currency,
            view_link=view_link,
            seller_user_id=seller["id"],
        )
        if not result.get("ok"):
            _log("warning", "send_seller_invitation",
                 f"email failed: {result.get('error')}", transaction_id=tx_id)
            return {"ok": False, "error": result.get("error")}

        _log("info", "send_seller_invitation", "invitation sent", transaction_id=tx_id)
        return {"ok": True}
    except Exception as exc:
        _log("error", "send_seller_invitation", f"unexpected: {exc}",
             transaction_id=transaction.get("id"))
        return {"ok": False, "error": "internal_error"}