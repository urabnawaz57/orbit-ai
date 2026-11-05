# File: backend/api/mletr.py
# Purpose: MLETR endpoints (issue, transfer, verify, replace)
# Version: 1.0.0
# Dependencies: fastapi, pydantic, mletr_service

from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from backend.services.mletr_service import (
    build_mletr_record, verify_record, transfer_control, mark_replaced,
    is_mletr_compliant, build_audit_entry,
    ACTION_MLETR_ISSUED, ACTION_MLETR_CONTROL_TRANSFERRED,
    ACTION_MLETR_REPLACED, ACTION_MLETR_VERIFIED,
    MLETR_COMPLIANT_TEXT, MLETR_ARTICLES,
)
from backend.services import audit_ai as audit

router = APIRouter(prefix="/api/mletr", tags=["MLETR"])


class IssueRequest(BaseModel):
    document_hash: str
    issuer_id: Optional[str] = None
    holder_id: Optional[str] = None
    title: Optional[str] = None
    metadata: Optional[dict] = None
    previous_hash: Optional[str] = None


class TransferRequest(BaseModel):
    record: dict
    new_holder_id: str
    reason: Optional[str] = None
    previous_hash: Optional[str] = None


class VerifyRequest(BaseModel):
    record: dict


class ReplaceRequest(BaseModel):
    record: dict
    replacement_reason: Optional[str] = None
    previous_hash: Optional[str] = None


@router.get("/health")
async def health():
    return {"ok": True, "service": "mletr", "version": "1.0.0"}


@router.get("/constants")
async def constants():
    return {
        "articles": MLETR_ARTICLES,
        "compliance_text": MLETR_COMPLIANT_TEXT,
        "standard": "UNCITRAL MLETR (2017)",
    }


@router.post("/issue")
async def issue(req: IssueRequest,
                x_user_id: Optional[str] = Header(None),
                x_transaction_id: Optional[str] = Header(None)):
    issuer = req.issuer_id or x_user_id
    holder = req.holder_id or x_user_id
    if not issuer or not holder:
        raise HTTPException(status_code=401, detail="missing_user_id")
    try:
        record = build_mletr_record(
            req.document_hash, issuer, holder,
            title=req.title, metadata=req.metadata,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    entry = build_audit_entry(
        ACTION_MLETR_ISSUED, record,
        previous_hash=req.previous_hash,
    )
    ok, errs = audit.verify_entry(entry)
    return {
        "ok": True,
        "record": record,
        "mletr_compliant": is_mletr_compliant(record),
        "audit_entry": entry,
        "audit_valid": ok,
    }


@router.post("/transfer")
async def transfer(req: TransferRequest):
    try:
        updated = transfer_control(req.record, req.new_holder_id, req.reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    entry = build_audit_entry(
        ACTION_MLETR_CONTROL_TRANSFERRED, updated,
        previous_hash=req.previous_hash,
    )
    ok, _ = audit.verify_entry(entry)
    return {
        "ok": True, "record": updated,
        "mletr_compliant": is_mletr_compliant(updated),
        "audit_entry": entry, "audit_valid": ok,
    }


@router.post("/verify")
async def verify(req: VerifyRequest):
    ok, msg = verify_record(req.record)
    compliant = is_mletr_compliant(req.record) if ok else False
    return {
        "ok": ok, "message": msg,
        "mletr_compliant": compliant,
        "record_hash": req.record.get("record_hash") if isinstance(req.record, dict) else None,
        "holder_id": req.record.get("holder_id") if isinstance(req.record, dict) else None,
    }


@router.post("/replace")
async def replace(req: ReplaceRequest):
    try:
        updated = mark_replaced(req.record, req.replacement_reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    entry = build_audit_entry(
        ACTION_MLETR_REPLACED, updated,
        previous_hash=req.previous_hash,
    )
    ok, _ = audit.verify_entry(entry)
    return {
        "ok": True, "record": updated,
        "audit_entry": entry, "audit_valid": ok,
    }