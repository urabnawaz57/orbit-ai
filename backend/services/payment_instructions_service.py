# File: backend/services/payment_instructions_service.py
# Purpose: Return manual bank transfer instructions for buyer
# Version: 1.0.0
# Dependencies: backend.config

import logging
from datetime import datetime, timezone
from typing import Any

from backend.config import settings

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


def get_payment_instructions(transaction: dict[str, Any]) -> dict[str, Any]:
    try:
        provider = (settings.PAYMENT_PROVIDER or "manual").lower()
        tx_id = transaction.get("id") or ""
        amount = transaction.get("amount")
        currency = transaction.get("currency", "USD")

        if provider == "manual":
            instructions = {
                "provider": "manual",
                "bank_name": settings.MANUAL_BANK_NAME,
                "account_number": settings.MANUAL_BANK_ACCOUNT,
                "account_holder": settings.MANUAL_BANK_HOLDER,
                "reference": f"ORBIT-{tx_id[:8].upper()}" if tx_id else "ORBIT",
                "amount_cents": amount,
                "currency": currency,
                "note": (
                    "Send the exact amount to the account above. Include the reference "
                    "in the transfer description. After sending, click 'I have paid' "
                    "and enter the bank reference number."
                ),
            }
        elif provider == "stripe":
            instructions = {"provider": "stripe", "message": "Stripe checkout link will be sent shortly."}
        elif provider == "paddle":
            instructions = {"provider": "paddle", "message": "Paddle checkout link will be sent shortly."}
        else:
            instructions = {"provider": provider, "message": "Contact support for payment details."}

        return {"ok": True, "instructions": instructions}
    except Exception as exc:
        _log("error", "get_payment_instructions", f"unexpected: {exc}",
             transaction_id=transaction.get("id"))
        return {"ok": False, "error": "internal_error"}