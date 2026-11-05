# File: backend/api/ubo.py
# Purpose: UBO endpoints (create, list, screen, verify)
# Version: 1.0.0

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from backend.services.ubo_service import (
    create_ubo_record, screen_ubo, summarize_ownership,
    is_ubo, UBO_THRESHOLD_PCT,
)

router = APIRouter(prefix="/api/ubo", tags=["UBO"])


class Shareholder(BaseModel):
    name: Optional[str] = None
    shareholder_name: Optional[str] = None
    ownership_pct: float = Field(gt=0, le=100)
    country: Optional[str] = None


class CreateUBORequest(BaseModel):
    company_name: str
    shareholder_name: str
    ownership_pct: float = Field(gt=0, le=100)
    country_code: Optional[str] = None
    source_of_funds: Optional[str] = None


class SummarizeRequest(BaseModel):
    shareholders: List[Dict[str, Any]]


@router.get("/health")
async def health():
    return {"ok": True, "service": "ubo", "version": "1.0.0",
            "fatf_threshold_pct": UBO_THRESHOLD_PCT}


@router.get("/constants")
async def constants():
    return {
        "fatf_threshold_pct": UBO_THRESHOLD_PCT,
        "reference": "FATF Recommendation 24 (2012, revised 2022)",
        "definition": "Any natural person owning >= 25% directly or indirectly",
    }


@router.post("/create")
async def create(req: CreateUBORequest,
                 x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    try:
        return await create_ubo_record(
            x_user_id, req.company_name, req.shareholder_name,
            req.ownership_pct, req.country_code, req.source_of_funds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/screen")
async def screen(req: CreateUBORequest):
    try:
        return await screen_ubo(req.shareholder_name, req.country_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/summarize")
async def summarize(req: SummarizeRequest):
    try:
        return {"ok": True, "summary": summarize_ownership(req.shareholders)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/is-ubo/{pct}")
async def is_ubo_endpoint(pct: float):
    return {"ok": True, "pct": pct, "is_ubo": is_ubo(pct),
            "threshold": UBO_THRESHOLD_PCT}