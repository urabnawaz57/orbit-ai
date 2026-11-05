# File: backend/api/esignature.py
# Purpose: e-signature endpoints (eIDAS-aligned)
# Version: 1.0.0
# Dependencies: fastapi, pydantic, esignature_service

from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from backend.services.esignature_service import (
    SIGN_LEVEL_SES, SIGN_LEVEL_AES, SIGN_LEVEL_QES, ALLOWED_LEVELS,
    create_signature, verify_signature, is_eidas_compliant,
    esign_intent_text, hash_document, persist_signature,
    build_audit_entry, ACTION_SIGNED,
)
from backend.services import audit_ai as audit

router = APIRouter(prefix="/api/esignature", tags=["E-Signature"])


class HashRequest(BaseModel):
    document_base64: str


class SignRequest(BaseModel):
    document_hash: str
    signer_email: Optional[str] = None
    level: str = SIGN_LEVEL_SES
    transaction_id: Optional[str] = None
    previous_hash: Optional[str] = None
    extra: Optional[Dict[str, Any]] = None


class VerifyRequest(BaseModel):
    signature: Dict[str, Any]


@router.get("/health")
async def health():
    return {"ok": True, "service": "esignature", "version": "1.0.0"}


@router.get("/constants")
async def constants():
    return {
        "levels": list(ALLOWED_LEVELS),
        "default_level": SIGN_LEVEL_SES,
        "intent_text": esign_intent_text(),
        "standards": ["eIDAS (EU)", "ESIGN Act (US)", "PAdES-ready"],
    }


@router.post("/hash")
async def hash_doc(req: HashRequest):
    import base64
    try:
        raw = base64.b64decode(req.document_base64)
    except Exception:
        raise HTTPException(status_code=400, detail="invalid_base64")
    try:
        h = hash_document(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "document_hash": h}


@router.post("/sign")
async def sign(req: SignRequest,
               x_user_id: Optional[str] = Header(None),
               x_transaction_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    if req.level not in ALLOWED_LEVELS:
        raise HTTPException(status_code=400,
                            detail="invalid_level: " + str(req.level))
    try:
        sig = create_signature(req.document_hash, x_user_id,
                                req.signer_email, req.level, req.extra)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    tx_id = req.transaction_id or x_transaction_id
    persist = persist_signature(sig, tx_id, x_user_id)

    entry = build_audit_entry(
        ACTION_SIGNED, sig,
        transaction_id=tx_id,
        user_id=x_user_id,
        previous_hash=req.previous_hash,
    )
    ok, errs = audit.verify_entry(entry)

    return {
        "ok": True,
        "signature": sig,
        "eidas_compliant": is_eidas_compliant(sig),
        "persisted": bool(persist.get("ok")),
        "row_id": persist.get("row_id"),
        "audit_entry": entry,
        "audit_valid": ok,
    }


@router.post("/verify")
async def verify(req: VerifyRequest):
    ok, msg = verify_signature(req.signature)
    compliant = is_eidas_compliant(req.signature) if ok else False
    return {"ok": ok, "message": msg, "eidas_compliant": compliant}


@router.get("/intent")
async def intent():
    return {"ok": True, "intent_text": esign_intent_text()}
