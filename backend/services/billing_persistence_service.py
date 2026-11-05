# File: backend/services/billing_persistence_service.py
# Purpose: Persist + retrieve invoices (Supabase)
# Version: 1.0.0

import logging
from typing import Optional

from backend.services.billing_service import build_invoice, build_audit_payload_invoice

logger = logging.getLogger(__name__)


def _get_client():
    try:
        from backend.db.supabase_client import get_supabase as get_supabase_client
        return get_supabase_client()
    except Exception as exc:
        logger.warning("supabase unavailable: %s", exc)
        return None


def build_invoice_row(user_id, transaction_id, feature, count, currency,
                      country_code=None, is_free_tier_used=None, metadata=None):
    inv = build_invoice(user_id, transaction_id, feature, count, currency,
                        country_code, is_free_tier_used)
    row = {
        "invoice_number": inv["invoice_number"],
        "user_id": user_id,
        "transaction_id": transaction_id,
        "feature": feature,
        "count": count,
        "billable_count": inv["billable_count"],
        "free_applied": inv["free_applied"],
        "currency": inv["currency"],
        "subtotal_cents": inv["subtotal_cents"],
        "vat_cents": inv["vat_cents"],
        "vat_rate": inv["vat_rate"],
        "total_cents": inv["total_cents"],
        "country_code": country_code,
        "status": "draft",
        "metadata": metadata or {},
    }
    return row, inv


def save_invoice(user_id, transaction_id, feature, count, currency,
                 country_code=None, is_free_tier_used=None, metadata=None,
                 client=None):
    try:
        row, inv = build_invoice_row(user_id, transaction_id, feature, count,
                                     currency, country_code,
                                     is_free_tier_used, metadata)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured",
                "row": row}

    try:
        res = client.table("invoices").insert(row).execute()
    except Exception as exc:
        logger.exception("save_invoice failed")
        return {"ok": False, "error": "insert_failed",
                "message": str(exc), "row": row}

    data = getattr(res, "data", None)
    row_id = None
    if isinstance(data, list) and data:
        row_id = data[0].get("id")
    return {"ok": True, "row_id": row_id, "row": row, "invoice": inv}


def get_invoice_by_number(invoice_number, client=None):
    if not invoice_number:
        raise ValueError("missing_invoice_number")
    if client is None:
        client = _get_client()
    if client is None:
        return None
    try:
        res = (client.table("invoices")
               .select("*")
               .eq("invoice_number", invoice_number)
               .limit(1)
               .execute())
    except Exception as exc:
        logger.warning("get_invoice_by_number failed: %s", exc)
        return None
    data = getattr(res, "data", None) or []
    if isinstance(data, list) and data:
        return data[0]
    return None


def list_user_invoices(user_id, limit=50, offset=0, client=None):
    if not user_id:
        raise ValueError("missing_user_id")
    if limit < 1 or limit > 200:
        raise ValueError("invalid_limit")
    if client is None:
        client = _get_client()
    if client is None:
        return []
    try:
        res = (client.table("invoices")
               .select("*")
               .eq("user_id", user_id)
               .order("issued_at", desc=True)
               .range(offset, offset + limit - 1)
               .execute())
    except Exception as exc:
        logger.warning("list_user_invoices failed: %s", exc)
        return []
    return getattr(res, "data", None) or []


def update_invoice_status(invoice_number, new_status, client=None):
    if not invoice_number:
        raise ValueError("missing_invoice_number")
    if new_status not in ("draft", "issued", "paid", "void", "refunded"):
        raise ValueError("invalid_status")
    if client is None:
        client = _get_client()
    if client is None:
        return {"ok": False, "error": "supabase_not_configured"}
    try:
        res = (client.table("invoices")
               .update({"status": new_status})
               .eq("invoice_number", invoice_number)
               .execute())
    except Exception as exc:
        logger.exception("update_invoice_status failed")
        return {"ok": False, "error": "update_failed", "message": str(exc)}
    return {"ok": True, "invoice_number": invoice_number, "status": new_status}


def get_audit_payload(invoice):
    return build_audit_payload_invoice(invoice)