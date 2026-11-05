# File: backend/api/legal.py
# Purpose: Legal endpoints (terms acceptance, AI disclaimer, status)
# Version: 1.0.0
# Dependencies: fastapi, pydantic, legal_service

from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from backend.services.legal_service import (
    DOCUMENT_VERSIONS, ALLOWED_DOC_TYPES,
    ai_liability_payload, record_acceptance,
    get_user_acceptances, user_has_accepted_all,
    get_version,
)

router = APIRouter(prefix="/api/legal", tags=["Legal"])


class AcceptRequest(BaseModel):
    document_type: str


def _client_ip(request: Request) -> Optional[str]:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else None


@router.get("/health")
async def health():
    return {"ok": True, "service": "legal", "version": "1.0.0"}


@router.get("/versions")
async def versions():
    return {"ok": True, "documents": DOCUMENT_VERSIONS,
            "allowed_types": list(ALLOWED_DOC_TYPES)}


@router.get("/ai-disclaimer")
async def ai_disclaimer():
    return {"ok": True, "disclaimer": ai_liability_payload()}


@router.get("/version/{document_type}")
async def one_version(document_type: str):
    try:
        v = get_version(document_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "document_type": document_type, "version": v}


@router.post("/accept")
async def accept(req: AcceptRequest, request: Request,
                 x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    if req.document_type not in ALLOWED_DOC_TYPES:
        raise HTTPException(status_code=400,
                            detail="invalid_document_type: " + req.document_type)

    ip = _client_ip(request)
    ua = request.headers.get("user-agent")

    result = record_acceptance(x_user_id, req.document_type,
                               ip_address=ip, user_agent=ua)
    if not result.get("ok"):
        raise HTTPException(status_code=400,
                            detail=result.get("error", "accept_failed"))

    return {
        "ok": True,
        "document_type": req.document_type,
        "version": result["row"]["version"],
        "accepted_hash": result["row"]["accepted_hash"],
        "accepted_at": result["row"]["accepted_at"],
    }


@router.get("/my-acceptances")
async def my_acceptances(x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    rows = get_user_acceptances(x_user_id)
    return {"ok": True, "acceptances": rows}


@router.get("/status")
async def status(x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    result = user_has_accepted_all(x_user_id)
    return {"ok": True, "status": result}
