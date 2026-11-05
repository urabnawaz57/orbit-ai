# File: backend/api/admin.py
# Purpose: Admin-only endpoints (hardened: role + IP whitelist)
# Version: 1.1.0
# Dependencies: fastapi, backend.auth, backend.middleware.admin_guard, backend.db

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from supabase import Client

from backend.db.supabase_client import get_supabase
from backend.middleware.admin_guard import require_admin_hardened
from backend.services.escrow_helpers import log_event

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/stats")
async def stats(
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        counts: dict[str, int] = {}
        for s in ["created", "accepted", "funded", "shipped",
                  "delivered", "released", "disputed", "refunded"]:
            try:
                r = (supabase.table("transactions")
                     .select("id", count="exact").eq("status", s).execute())
                counts[s] = getattr(r, "count", None) or len(getattr(r, "data", None) or [])
            except Exception:
                counts[s] = 0
        try:
            esc_held = (supabase.table("escrows")
                        .select("id", count="exact").eq("status", "held").execute())
            held_count = getattr(esc_held, "count", None) or len(getattr(esc_held, "data", None) or [])
        except Exception:
            held_count = 0
        return {
            "ok": True,
            "counts": counts,
            "escrows_held": held_count,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        log_event("error", "admin_stats", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="stats_failed")


@router.get("/pending-confirmations")
async def pending_confirmations(
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        r = (supabase.table("transactions").select("*")
             .not_.is_("payment_claimed_at", "null")
             .in_("status", ["created", "accepted"])
             .order("payment_claimed_at", desc=False)
             .execute())
        rows = getattr(r, "data", None) or []
        return {"ok": True, "pending": rows, "count": len(rows)}
    except Exception as exc:
        log_event("error", "admin_pending", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="pending_failed")


@router.get("/disputes")
async def disputes(
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        r = (supabase.table("transactions").select("*")
             .eq("status", "disputed")
             .order("disputed_at", desc=False)
             .execute())
        rows = getattr(r, "data", None) or []
        out = []
        for tx in rows:
            ev = []
            try:
                er = (supabase.table("dispute_evidence")
                      .select("*").eq("transaction_id", tx["id"]).execute())
                ev = getattr(er, "data", None) or []
            except Exception:
                pass
            esc = None
            try:
                escr = (supabase.table("escrows")
                        .select("*").eq("transaction_id", tx["id"]).limit(1).execute())
                edata = getattr(escr, "data", None) or []
                esc = edata[0] if edata else None
            except Exception:
                pass
            out.append({"transaction": tx, "evidence": ev, "escrow": esc})
        return {"ok": True, "disputes": out, "count": len(out)}
    except Exception as exc:
        log_event("error", "admin_disputes", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="disputes_failed")
# ═══════════════════════════════════════════════════════════════
# BATCH 5: KYC approval + User management + Override + Trust events
# ═══════════════════════════════════════════════════════════════

from pydantic import BaseModel, Field, field_validator
from backend.services import trust_score_service, limits_service

class KycApproveRequest(BaseModel):
    kyc_level: str = Field("basic", min_length=3, max_length=20)
    notes: str | None = Field(None, max_length=500)

    @field_validator("kyc_level")
    @classmethod
    def v_level(cls, v: str) -> str:
        v = (v or "basic").strip().lower()
        if v not in ("basic", "full"):
            raise ValueError("kyc_level must be basic or full")
        return v


class KycRejectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def v(cls, v: str) -> str:
        v = (v or "").strip()
        if len(v) < 3:
            raise ValueError("reason must be at least 3 characters")
        return v


class BlockUserRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class OverrideRequest(BaseModel):
    new_status: str = Field(..., min_length=3, max_length=30)
    reason: str = Field(..., min_length=5, max_length=500)

    @field_validator("new_status")
    @classmethod
    def v_status(cls, v: str) -> str:
        allowed = {"created","accepted","funded","shipped","delivered","released","disputed","refunded","cancelled"}
        v = (v or "").strip().lower()
        if v not in allowed:
            raise ValueError(f"invalid status: {v}")
        return v


# ─── KYC: pending list ────────────────────────────────────────
@router.get("/kyc/pending")
async def kyc_pending(
    limit: int = 50,
    offset: int = 0,
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    if limit < 1: limit = 50
    if limit > 200: limit = 200
    try:
        r = (supabase.table("users")
             .select("id,email,full_name,company_name,country,phone,kyc_status,kyc_level,trust_score,created_at")
             .eq("kyc_status", "pending")
             .order("created_at", desc=False)
             .range(offset, offset + limit - 1)
             .execute())
        rows = getattr(r, "data", None) or []
        # attach doc counts
        out = []
        for u in rows:
            try:
                d = supabase.table("kyc_documents").select("id,doc_type,status,created_at").eq("user_id", u["id"]).execute()
                docs = getattr(d, "data", None) or []
            except Exception:
                docs = []
            u["documents"] = docs
            out.append(u)
        return {"ok": True, "pending": out, "count": len(out)}
    except Exception as exc:
        log_event("error", "kyc_pending", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="kyc_list_failed")


@router.post("/kyc/{user_id}/approve")
async def kyc_approve(
    user_id: str,
    body: KycApproveRequest,
    admin: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        now = datetime.now(timezone.utc).isoformat()
        supabase.table("users").update({
            "kyc_status": "verified",
            "kyc_level": body.kyc_level,
        }).eq("id", user_id).execute()

        # Mark all pending docs approved
        try:
            supabase.table("kyc_documents").update({
                "status": "approved", "reviewed_by": admin["user_id"], "reviewed_at": now,
            }).eq("user_id", user_id).eq("status", "pending").execute()
        except Exception:
            pass

        # Trust +10
        await trust_score_service.apply_trust_delta(
            supabase, user_id, "kyc_approved", transaction_id=None,
        )

        try:
            await audit_logger.log_action(
                supabase=supabase, action="kyc_approved", actor_id=admin["user_id"],
                transaction_id=None, payload={"target_user": user_id, "level": body.kyc_level, "notes": body.notes},
            )
            await audit_logger.log_action(
                supabase=supabase, action="kyc_level_changed", actor_id=admin["user_id"],
                transaction_id=None, payload={"target_user": user_id, "level": body.kyc_level},
            )
        except Exception:
            pass

        return {"ok": True, "user_id": user_id, "kyc_status": "verified", "kyc_level": body.kyc_level}
    except Exception as exc:
        log_event("error", "kyc_approve", f"failed: {exc}", admin.get("user_id"))
        raise HTTPException(status_code=500, detail="approve_failed")


@router.post("/kyc/{user_id}/reject")
async def kyc_reject(
    user_id: str,
    body: KycRejectRequest,
    admin: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        now = datetime.now(timezone.utc).isoformat()
        supabase.table("users").update({"kyc_status": "rejected"}).eq("id", user_id).execute()
        try:
            supabase.table("kyc_documents").update({
                "status": "rejected", "reviewed_by": admin["user_id"], "reviewed_at": now,
                "rejection_reason": body.reason,
            }).eq("user_id", user_id).eq("status", "pending").execute()
        except Exception:
            pass

        try:
            await audit_logger.log_action(
                supabase=supabase, action="kyc_rejected", actor_id=admin["user_id"],
                transaction_id=None, payload={"target_user": user_id, "reason": body.reason},
            )
        except Exception:
            pass

        return {"ok": True, "user_id": user_id, "kyc_status": "rejected", "reason": body.reason}
    except Exception as exc:
        log_event("error", "kyc_reject", f"failed: {exc}", admin.get("user_id"))
        raise HTTPException(status_code=500, detail="reject_failed")


# ─── Users list + management ──────────────────────────────────
@router.get("/users")
async def list_users(
    search: str | None = None,
    blocked: bool | None = None,
    kyc_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    if limit < 1: limit = 50
    if limit > 200: limit = 200
    try:
        q = supabase.table("users").select(
            "id,email,full_name,company_name,country,phone,role,kyc_status,kyc_level,trust_score,is_blocked,email_verified,created_at",
            count="exact",
        )
        if search:
            s = search.strip().lower()
            q = q.or_(f"email.ilike.%{s}%,full_name.ilike.%{s}%,company_name.ilike.%{s}%")
        if blocked is not None:
            q = q.eq("is_blocked", blocked)
        if kyc_status:
            q = q.eq("kyc_status", kyc_status)
        q = q.order("created_at", desc=True).range(offset, offset + limit - 1)
        r = q.execute()
        rows = getattr(r, "data", None) or []
        total = getattr(r, "count", None) or len(rows)
        return {"ok": True, "users": rows, "count": len(rows), "total": total}
    except Exception as exc:
        log_event("error", "list_users", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="users_list_failed")


@router.post("/users/{user_id}/block")
async def block_user(
    user_id: str,
    body: BlockUserRequest,
    admin: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        now = datetime.now(timezone.utc).isoformat()
        supabase.table("users").update({
            "is_blocked": True, "blocked_reason": body.reason, "blocked_at": now,
        }).eq("id", user_id).execute()
        try:
            await audit_logger.log_action(
                supabase=supabase, action="user_blocked", actor_id=admin["user_id"],
                transaction_id=None, payload={"target_user": user_id, "reason": body.reason},
            )
        except Exception:
            pass
        return {"ok": True, "user_id": user_id, "is_blocked": True}
    except Exception as exc:
        log_event("error", "block_user", f"failed: {exc}", admin.get("user_id"))
        raise HTTPException(status_code=500, detail="block_failed")


@router.post("/users/{user_id}/unblock")
async def unblock_user(
    user_id: str,
    admin: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        supabase.table("users").update({
            "is_blocked": False, "blocked_reason": None, "blocked_at": None,
        }).eq("id", user_id).execute()
        try:
            await audit_logger.log_action(
                supabase=supabase, action="user_unblocked", actor_id=admin["user_id"],
                transaction_id=None, payload={"target_user": user_id},
            )
        except Exception:
            pass
        return {"ok": True, "user_id": user_id, "is_blocked": False}
    except Exception as exc:
        log_event("error", "unblock_user", f"failed: {exc}", admin.get("user_id"))
        raise HTTPException(status_code=500, detail="unblock_failed")


@router.get("/users/{user_id}/trust-events")
async def user_trust_events(
    user_id: str,
    limit: int = 50,
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    result = await trust_score_service.list_events(supabase, user_id, limit=limit)
    return result


# ─── Ready for release + Override ─────────────────────────────
@router.get("/ready-for-release")
async def ready_for_release(
    limit: int = 50,
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    if limit < 1: limit = 50
    if limit > 200: limit = 200
    try:
        r = (supabase.table("transactions").select("*")
             .eq("status", "delivered")
             .order("delivered_at", desc=False)
             .limit(limit)
             .execute())
        rows = getattr(r, "data", None) or []
        out = []
        for tx in rows:
            try:
                er = supabase.table("escrows").select("*").eq("transaction_id", tx["id"]).limit(1).execute()
                ed = getattr(er, "data", None) or []
                tx["escrow"] = ed[0] if ed else None
            except Exception:
                tx["escrow"] = None
            out.append(tx)
        return {"ok": True, "items": out, "count": len(out)}
    except Exception as exc:
        log_event("error", "ready_for_release", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="release_list_failed")


@router.post("/transactions/{transaction_id}/override")
async def admin_override(
    transaction_id: str,
    body: OverrideRequest,
    admin: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        r = supabase.table("transactions").select("id,status").eq("id", transaction_id).limit(1).execute()
        rows = getattr(r, "data", None) or []
        if not rows:
            raise HTTPException(status_code=404, detail="transaction_not_found")
        prev = rows[0]["status"]

        supabase.table("transactions").update({"status": body.new_status}).eq("id", transaction_id).execute()

        try:
            await audit_logger.log_action(
                supabase=supabase, action="admin_override", actor_id=admin["user_id"],
                transaction_id=transaction_id,
                payload={"from": prev, "to": body.new_status, "reason": body.reason},
            )
        except Exception:
            pass

        log_event("warning", "admin_override",
                  f"override {prev} -> {body.new_status}", admin["user_id"], transaction_id)
        return {"ok": True, "transaction_id": transaction_id,
                "from": prev, "to": body.new_status}
    except HTTPException:
        raise
    except Exception as exc:
        log_event("error", "admin_override", f"failed: {exc}", admin.get("user_id"))
        raise HTTPException(status_code=500, detail="override_failed")


# ─── Global trust events feed ─────────────────────────────────
@router.get("/trust-events")
async def global_trust_events(
    limit: int = 100,
    user: dict = Depends(require_admin_hardened),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    if limit < 1: limit = 100
    if limit > 500: limit = 500
    try:
        r = (supabase.table("trust_score_events").select("*")
             .order("created_at", desc=True).limit(limit).execute())
        rows = getattr(r, "data", None) or []
        return {"ok": True, "events": rows, "count": len(rows)}
    except Exception as exc:
        log_event("error", "global_trust_events", f"failed: {exc}", user.get("user_id"))
        raise HTTPException(status_code=500, detail="trust_events_failed")