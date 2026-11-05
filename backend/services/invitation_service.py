# File: backend/services/invitation_service.py
# Purpose: Buyer -> seller invitations (register-then-accept flow)
# Version: 1.0.0
import logging, secrets
from datetime import datetime, timezone
from typing import Any
from supabase import Client
from backend.config import settings
from backend.integrations import email_service
from backend.services.escrow_helpers import log_event, validate_currency, validate_amount, validate_uuid

logger = logging.getLogger(__name__)
INVITATION_TTL_DAYS = 7

def _gen_token() -> str:
    return secrets.token_urlsafe(32)

def _register_link(token: str) -> str:
    base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    return f"{base}/register?invite={token}"

async def create_invitation(supabase: Client, buyer_id: str, buyer_name: str, seller_email: str, amount: int, currency: str, description: str | None) -> dict[str, Any]:
    try:
        validate_uuid(buyer_id, "buyer_id"); validate_amount(amount); validate_currency(currency)
        email = (seller_email or "").strip().lower()
        if not email or "@" not in email: return {"ok": False, "error": "invalid_seller_email"}
        try:
            ex = supabase.table("transaction_invitations").select("id").eq("buyer_id", buyer_id).eq("seller_email", email).eq("status", "pending").limit(1).execute()
            if getattr(ex, "data", None): return {"ok": False, "error": "invitation_already_pending"}
        except Exception: pass
        token = _gen_token()
        row = {"buyer_id": buyer_id, "seller_email": email, "amount": amount, "currency": currency, "description": description, "token": token, "status": "pending"}
        try:
            r = supabase.table("transaction_invitations").insert(row).execute()
            created = (getattr(r, "data", None) or [{}])[0]
        except Exception as exc:
            log_event("error", "create_invitation", f"insert: {exc}", buyer_id); return {"ok": False, "error": "invitation_insert_failed"}
        inv_id = created.get("id")
        link = _register_link(token)
        try:
            await email_service.send_invitation_to_register(to_email=email, buyer_name=buyer_name, amount_cents=amount, currency=currency, register_link=link, invitation_id=inv_id)
        except Exception as exc:
            log_event("warning", "create_invitation", f"email: {exc}", buyer_id)
        log_event("info", "create_invitation", "invitation created", buyer_id)
        return {"ok": True, "invitation_id": inv_id, "token": token, "expires_in_days": INVITATION_TTL_DAYS}
    except ValueError as exc: return {"ok": False, "error": f"validation:{exc}"}
    except Exception as exc:
        log_event("error", "create_invitation", f"unexpected: {exc}", buyer_id); return {"ok": False, "error": "internal_error"}

async def list_pending_for_email(supabase: Client, seller_email: str) -> dict[str, Any]:
    try:
        email = (seller_email or "").strip().lower()
        r = (supabase.table("transaction_invitations").select("*").eq("seller_email", email).eq("status", "pending").order("created_at", desc=True).execute())
        rows = getattr(r, "data", None) or []
        now_iso = datetime.now(timezone.utc).isoformat()
        valid = [x for x in rows if (x.get("expires_at") or "") >= now_iso]
        return {"ok": True, "invitations": valid, "count": len(valid)}
    except Exception as exc:
        log_event("error", "list_pending", f"failed: {exc}"); return {"ok": False, "error": "list_failed"}

async def accept_invitation(supabase: Client, token: str, seller_id: str, seller_email: str) -> dict[str, Any]:
    try:
        if not token or len(token) < 10: return {"ok": False, "error": "invalid_token"}
        validate_uuid(seller_id, "seller_id")
        try:
            r = supabase.table("transaction_invitations").select("*").eq("token", token).limit(1).execute()
            rows = getattr(r, "data", None) or []
        except Exception as exc: log_event("error", "accept_invitation", f"fetch: {exc}", seller_id); return {"ok": False, "error": "fetch_failed"}
        if not rows: return {"ok": False, "error": "invitation_not_found"}
        inv = rows[0]
        if inv.get("status") != "pending": return {"ok": False, "error": f"invitation_{inv.get('status')}"}
        if (inv.get("expires_at") or "") < datetime.now(timezone.utc).isoformat(): return {"ok": False, "error": "invitation_expired"}
        if (inv.get("seller_email") or "").lower() != (seller_email or "").lower(): return {"ok": False, "error": "email_mismatch"}
        if inv.get("buyer_id") == seller_id: return {"ok": False, "error": "cannot_accept_own"}
        tx_row = {"buyer_id": inv["buyer_id"], "seller_id": seller_id, "amount": inv["amount"], "currency": inv["currency"], "status": "created", "description": inv.get("description")}
        try:
            tr = supabase.table("transactions").insert(tx_row).execute()
            tx = (getattr(tr, "data", None) or [{}])[0]
        except Exception as exc:
            log_event("error", "accept_invitation", f"tx insert: {exc}", seller_id); return {"ok": False, "error": "transaction_create_failed"}
        try:
            supabase.table("transaction_invitations").update({"status": "accepted", "transaction_id": tx.get("id")}).eq("id", inv["id"]).execute()
        except Exception: pass
        log_event("info", "accept_invitation", "accepted", seller_id, tx.get("id"))
        return {"ok": True, "transaction": tx}
    except ValueError as exc: return {"ok": False, "error": f"validation:{exc}"}
    except Exception as exc:
        log_event("error", "accept_invitation", f"unexpected: {exc}", seller_id); return {"ok": False, "error": "internal_error"}

async def decline_invitation(supabase: Client, token: str, seller_id: str) -> dict[str, Any]:
    try:
        r = supabase.table("transaction_invitations").update({"status": "declined"}).eq("token", token).eq("status", "pending").execute()
        rows = getattr(r, "data", None) or []
        if not rows: return {"ok": False, "error": "invitation_not_found_or_not_pending"}
        return {"ok": True}
    except Exception as exc:
        log_event("error", "decline_invitation", f"failed: {exc}", seller_id); return {"ok": False, "error": "decline_failed"}