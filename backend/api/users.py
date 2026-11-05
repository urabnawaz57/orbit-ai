# File: backend/api/users.py
# Purpose: User profile, bank details, T&C, KYC submissions
# Version: 1.0.0
# Dependencies: fastapi, backend.auth, backend.db, backend.services

import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from supabase import Client

from backend.auth.middleware import get_current_user
from backend.db.supabase_client import get_supabase
from backend.middleware.rate_limit import rate_limit
from backend.services import audit_logger
from backend.services.escrow_helpers import log_event

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/users", tags=["users"])

TERMS_VERSION = "1.0.0"
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
ALLOWED_KYC_TYPES = frozenset({"cnic_front","cnic_back","passport","address_proof","business_reg"})
KYC_MAX_PER_USER = 10


async def _audit(supabase: Client, action: str, actor_id: str, payload: dict[str, Any]) -> None:
    try:
        await audit_logger.log_action(
            supabase=supabase, action=action, actor_id=actor_id,
            transaction_id=None, payload=payload,
        )
    except Exception as exc:
        log_event("warning", "audit", f"audit failed: {exc}", actor_id)


def _get_me(supabase: Client, uid: str) -> dict[str, Any] | None:
    try:
        r = supabase.table("users").select("*").eq("id", uid).limit(1).execute()
        rows = getattr(r, "data", None) or []
        return rows[0] if rows else None
    except Exception as exc:
        log_event("error", "get_me", f"failed: {exc}", uid)
        raise


# ─── Models ───────────────────────────────────────────────────
class ProfileUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=120)
    company_name: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=32)

    @field_validator("full_name")
    @classmethod
    def v_name(cls, v):
        if v is None: return None
        v = v.strip()
        if len(v) < 2: raise ValueError("full_name too short")
        return v

    @field_validator("company_name","phone")
    @classmethod
    def v_opt(cls, v):
        if v is None: return None
        v = v.strip()
        return v or None


class BankDetails(BaseModel):
    bank_name: str = Field(..., min_length=2, max_length=120)
    bank_account_holder: str = Field(..., min_length=2, max_length=120)
    bank_account_number: str = Field(..., min_length=4, max_length=64)
    bank_iban: str | None = Field(None, max_length=64)

    @field_validator("bank_name","bank_account_holder","bank_account_number")
    @classmethod
    def v_trim(cls, v):
        v = (v or "").strip()
        if not v: raise ValueError("required")
        return v

    @field_validator("bank_iban")
    @classmethod
    def v_iban(cls, v):
        if v is None: return None
        v = v.strip().replace(" ","").upper()
        return v or None


class TermsAccept(BaseModel):
    version: str = Field(..., min_length=1, max_length=20)


class KycSubmit(BaseModel):
    doc_type: str = Field(..., min_length=3, max_length=40)
    file_url: str = Field(..., min_length=10, max_length=2048)
    file_sha256: str = Field(..., min_length=64, max_length=64)

    @field_validator("doc_type")
    @classmethod
    def v_type(cls, v):
        v = (v or "").strip().lower()
        if v not in ALLOWED_KYC_TYPES: raise ValueError(f"unsupported doc_type: {v}")
        return v

    @field_validator("file_url")
    @classmethod
    def v_url(cls, v):
        v = (v or "").strip()
        if not v.startswith(("http://","https://")): raise ValueError("invalid url")
        return v

    @field_validator("file_sha256")
    @classmethod
    def v_sha(cls, v):
        v = (v or "").strip().lower()
        if not SHA256_RE.match(v): raise ValueError("sha256 must be 64 hex chars")
        return v


# ─── GET /api/users/me/full ───────────────────────────────────
@router.get("/me/full")
async def me_full(
    user: dict = Depends(get_current_user),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    u = _get_me(supabase, user["user_id"])
    if not u:
        raise HTTPException(status_code=404, detail="user_not_found")
    return {"ok": True, "user": {
        "id": u["id"], "email": u["email"], "full_name": u.get("full_name"),
        "company_name": u.get("company_name"), "country": u.get("country"),
        "phone": u.get("phone"), "role": u.get("role","user"),
        "kyc_status": u.get("kyc_status"), "email_verified": u.get("email_verified"),
        "trust_score": u.get("trust_score", 50),
        "total_transactions": u.get("total_transactions", 0),
        "total_disputes": u.get("total_disputes", 0),
        "successful_deliveries": u.get("successful_deliveries", 0),
        "accepted_terms_at": u.get("accepted_terms_at"),
        "bank_name": u.get("bank_name"),
        "bank_account_holder": u.get("bank_account_holder"),
        "bank_account_number": u.get("bank_account_number"),
        "bank_iban": u.get("bank_iban"),
        "bank_verified": u.get("bank_verified", False),
        "created_at": u.get("created_at"),
    }}


# ─── PUT /api/users/me ────────────────────────────────────────
@router.put("/me")
async def update_profile(
    body: ProfileUpdate,
    user: dict = Depends(rate_limit(max_requests=30, window_seconds=3600, scope="user_profile")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if body.full_name is not None: patch["full_name"] = body.full_name
    if body.company_name is not None: patch["company_name"] = body.company_name
    if body.phone is not None: patch["phone"] = body.phone
    if not patch:
        raise HTTPException(status_code=400, detail="no_fields_to_update")
    try:
        supabase.table("users").update(patch).eq("id", user["user_id"]).execute()
    except Exception as exc:
        log_event("error", "update_profile", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="update_failed")
    await _audit(supabase, "user_profile_updated", user["user_id"], {"fields": list(patch.keys())})
    return {"ok": True, "updated": list(patch.keys())}


# ─── POST /api/users/me/accept-terms ──────────────────────────
@router.post("/me/accept-terms")
async def accept_terms(
    body: TermsAccept,
    user: dict = Depends(rate_limit(max_requests=10, window_seconds=3600, scope="user_terms")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    try:
        supabase.table("users").update({
            "accepted_terms_at": now,
            "accepted_terms_version": body.version,
            "accepted_privacy_at": now,
        }).eq("id", user["user_id"]).execute()
    except Exception as exc:
        log_event("error", "accept_terms", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="accept_failed")
    await _audit(supabase, "terms_accepted", user["user_id"], {"version": body.version})
    return {"ok": True, "accepted_at": now, "version": body.version}


# ─── PUT /api/users/me/bank ───────────────────────────────────
@router.put("/me/bank")
async def update_bank(
    body: BankDetails,
    user: dict = Depends(rate_limit(max_requests=10, window_seconds=3600, scope="user_bank")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    patch = {
        "bank_name": body.bank_name,
        "bank_account_holder": body.bank_account_holder,
        "bank_account_number": body.bank_account_number,
        "bank_iban": body.bank_iban,
        "bank_verified": False,
        "bank_verified_at": None,
    }
    try:
        supabase.table("users").update(patch).eq("id", user["user_id"]).execute()
    except Exception as exc:
        log_event("error", "update_bank", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="bank_update_failed")
    await _audit(supabase, "bank_details_updated", user["user_id"],
                 {"bank_name": body.bank_name, "iban": bool(body.bank_iban)})
    return {"ok": True, "bank_verified": False, "message": "Bank details saved. Admin verification pending."}


# ─── POST /api/users/me/kyc ───────────────────────────────────
@router.post("/me/kyc", status_code=status.HTTP_201_CREATED)
async def submit_kyc(
    body: KycSubmit,
    user: dict = Depends(rate_limit(max_requests=20, window_seconds=3600, scope="user_kyc")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        existing = supabase.table("kyc_documents").select("id").eq("user_id", user["user_id"]).execute()
        count = len(getattr(existing, "data", None) or [])
        if count >= KYC_MAX_PER_USER:
            raise HTTPException(status_code=409, detail="kyc_limit_reached")
    except HTTPException: raise
    except Exception as exc:
        log_event("error", "submit_kyc", f"count failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="kyc_failed")

    row = {
        "user_id": user["user_id"],
        "doc_type": body.doc_type,
        "file_url": body.file_url,
        "file_sha256": body.file_sha256,
        "status": "pending",
    }
    try:
        r = supabase.table("kyc_documents").insert(row).execute()
        created = (getattr(r, "data", None) or [{}])[0]
    except Exception as exc:
        log_event("error", "submit_kyc", f"insert failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="kyc_insert_failed")

    try:
        supabase.table("users").update({"kyc_status": "pending"}).eq("id", user["user_id"]).execute()
    except Exception: pass

    await _audit(supabase, "kyc_submitted", user["user_id"], {"doc_type": body.doc_type})
    return {"ok": True, "kyc": created}


# ─── GET /api/users/me/kyc ────────────────────────────────────
@router.get("/me/kyc")
async def list_kyc(
    user: dict = Depends(rate_limit(max_requests=60, window_seconds=3600, scope="user_kyc_list")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    try:
        r = supabase.table("kyc_documents").select("*").eq("user_id", user["user_id"]).order("created_at", desc=True).execute()
        rows = getattr(r, "data", None) or []
    except Exception as exc:
        log_event("error", "list_kyc", f"failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="list_failed")
    return {"ok": True, "documents": rows, "count": len(rows)}