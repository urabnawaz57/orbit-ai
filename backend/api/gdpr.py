# File: backend/api/gdpr.py
# Purpose: GDPR / PECA data rights endpoints
# Version: 1.0.0

import base64
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel

from backend.services.gdpr_service import (
    export_user_data, delete_user_data, gdpr_summary,
)
from backend.services import audit_ai as audit

router = APIRouter(prefix="/api/gdpr", tags=["GDPR"])


class DeleteRequest(BaseModel):
    confirm: bool = False


@router.get("/health")
async def health():
    return {"ok": True, "service": "gdpr", "version": "1.0.0"}


@router.get("/summary")
async def summary():
    return {"ok": True, "summary": gdpr_summary()}


@router.get("/export")
async def export(x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    try:
        r = export_user_data(x_user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not r.get("ok"):
        raise HTTPException(status_code=500, detail=r.get("error"))
    entry = audit.build_entry("gdpr.data_exported", x_user_id, None,
                              {"tables": r.get("tables_count")})
    return {"ok": True, "export": r, "audit_hash": entry["hash"]}


@router.get("/export/download")
async def export_download(x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    r = export_user_data(x_user_id)
    if not r.get("ok"):
        raise HTTPException(status_code=500, detail=r.get("error"))
    raw = base64.b64decode(r["archive_b64"])
    return Response(
        content=raw,
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=" + r["filename"]},
    )


@router.post("/delete")
async def delete(req: DeleteRequest, x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    try:
        r = delete_user_data(x_user_id, confirm=req.confirm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not r.get("ok"):
        raise HTTPException(status_code=500, detail=r.get("error"))
    audit.build_entry("gdpr.data_deleted", x_user_id, None, r.get("deleted_counts", {}))
    return {"ok": True, "result": r}