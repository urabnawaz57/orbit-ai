# File: backend/api/audit_view.py
# Purpose: Read-only audit trail for a transaction (participant only)
# Version: 1.0.0
# Dependencies: fastapi, backend.auth, backend.db

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from supabase import Client

from backend.auth.middleware import get_current_user
from backend.db.supabase_client import get_supabase
from backend.middleware.rate_limit import rate_limit
from backend.services.escrow_helpers import log_event, validate_uuid

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("/transaction/{transaction_id}")
async def transaction_audit(
    transaction_id: str,
    limit: int = Query(100, ge=1, le=500),
    user: dict = Depends(rate_limit(max_requests=60, window_seconds=60, scope="audit_view")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    validate_uuid(transaction_id, "transaction_id")
    try:
        txr = supabase.table("transactions").select("id,buyer_id,seller_id").eq("id", transaction_id).limit(1).execute()
        txrows = getattr(txr, "data", None) or []
        if not txrows:
            raise HTTPException(status_code=404, detail="transaction_not_found")
        tx = txrows[0]
        uid = user["user_id"]
        claims = user.get("claims") or {}
        is_admin = claims.get("role") == "admin"
        if not is_admin and tx.get("buyer_id") != uid and tx.get("seller_id") != uid:
            raise HTTPException(status_code=403, detail="forbidden")
    except HTTPException: raise
    except Exception as exc:
        log_event("error", "audit_view", f"tx check failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="fetch_failed")

    try:
        r = (supabase.table("audit").select("id,action,actor_id,payload,hash,previous_hash,created_at")
             .eq("transaction_id", transaction_id)
             .order("id", desc=False).limit(limit).execute())
        rows = getattr(r, "data", None) or []
    except Exception as exc:
        log_event("error", "audit_view", f"list failed: {exc}", user["user_id"], transaction_id)
        raise HTTPException(status_code=500, detail="list_failed")

    # Shorten hashes for display
    cleaned = []
    for row in rows:
        cleaned.append({
            "id": row.get("id"),
            "action": row.get("action"),
            "actor_id": row.get("actor_id"),
            "payload": row.get("payload"),
            "hash_short": (row.get("hash") or "")[:16],
            "previous_hash_short": (row.get("previous_hash") or "")[:16],
            "created_at": row.get("created_at"),
        })
    return {"ok": True, "entries": cleaned, "count": len(cleaned)}