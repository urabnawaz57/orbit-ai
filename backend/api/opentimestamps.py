# File: backend/api/opentimestamps.py
# Purpose: OpenTimestamps endpoints (submit, upgrade, verify, block, persist)
# Version: 1.0.0
# Dependencies: fastapi, pydantic, ots_advanced_service

import base64
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from backend.services.ots_advanced_service import (
    hash_document, submit_digest, build_ots_file, upgrade_ots,
    verify_bitcoin_anchor, fetch_bitcoin_block_info,
    build_audit_payload, persist_anchor,
)
from backend.services import audit_ai as audit

router = APIRouter(prefix="/api/opentimestamps", tags=["OpenTimestamps"])


class SubmitRequest(BaseModel):
    document_base64: str
    transaction_id: Optional[str] = None
    persist: bool = True


class UpgradeRequest(BaseModel):
    digest: str
    receipt_b64: str


class VerifyRequest(BaseModel):
    digest: str
    ots_file_base64: str


@router.get("/health")
async def health():
    return {"ok": True, "service": "opentimestamps", "version": "1.0.0"}


@router.get("/constants")
async def constants():
    return {"calendars": [
        "a.pool.opentimestamps.org",
        "b.pool.opentimestamps.org",
        "alice.btc.calendar.opentimestamps.org",
        "btc.calendar.catallaxy.com",
    ], "blockchain": "Bitcoin", "standard": "OpenTimestamps"}


@router.post("/submit")
async def submit(req: SubmitRequest,
                 x_user_id: Optional[str] = Header(None),
                 x_transaction_id: Optional[str] = Header(None)):
    try:
        raw = base64.b64decode(req.document_base64)
    except Exception:
        raise HTTPException(status_code=400, detail="invalid_base64")
    try:
        digest = hash_document(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    result = await submit_digest(digest)
    if not result.get("ok"):
        raise HTTPException(status_code=502,
                            detail="all_calendars_unreachable")

    first_receipt = next((r for r in result["receipts"]
                          if r.get("receipt_b64")), None)
    ots_file = None
    persist_res = None
    if first_receipt:
        try:
            ots_file = build_ots_file(digest, first_receipt["receipt_b64"])
            if req.persist:
                persist_res = persist_anchor(
                    digest=digest,
                    ots_format=ots_file["format"],
                    ots_file_bytes=ots_file["bytes"],
                    receipt_b64=first_receipt["receipt_b64"],
                    calendar_url=first_receipt["calendar"],
                    transaction_id=req.transaction_id or x_transaction_id,
                    user_id=x_user_id,
                )
        except ValueError:
            ots_file = None

    payload = build_audit_payload(result)
    entry = audit.build_entry("ots.submitted", x_user_id,
                              req.transaction_id or x_transaction_id, payload)

    return {
        "ok": True,
        "digest": digest,
        "submitted_at": result["submitted_at"],
        "receipts": result["receipts"],
        "receipt_count": result["receipt_count"],
        "ots_file": ({
            "format": ots_file["format"],
            "size": ots_file["size"],
            "base64": base64.b64encode(ots_file["bytes"]).decode(),
        } if ots_file else None),
        "persisted": bool(persist_res and persist_res.get("ok")),
        "row_id": (persist_res or {}).get("row_id"),
        "audit_entry": entry,
    }


@router.post("/upgrade")
async def upgrade(req: UpgradeRequest):
    try:
        result = await upgrade_ots(req.digest, req.receipt_b64)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.post("/verify")
async def verify(req: VerifyRequest):
    try:
        ots_bytes = base64.b64decode(req.ots_file_base64)
    except Exception:
        raise HTTPException(status_code=400, detail="invalid_ots_file_base64")
    try:
        result = verify_bitcoin_anchor(req.digest, ots_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.get("/block/{height}")
async def block_info(height: int):
    if height <= 0:
        raise HTTPException(status_code=400, detail="invalid_block_height")
    return await fetch_bitcoin_block_info(height)
