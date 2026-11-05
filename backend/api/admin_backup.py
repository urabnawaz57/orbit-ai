# File: backend/api/admin_backup.py
# Purpose: Admin endpoints for backup/restore/verify
# Version: 1.0.0

import base64
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from backend.services.backup_service import (
    create_backup, verify_backup, list_backups, backup_summary, compute_sha256,
)
from backend.services import audit_ai as audit

router = APIRouter(prefix="/api/admin/backup", tags=["Admin-Backup"])


class RestoreRequest(BaseModel):
    archive_b64: str
    sha256: Optional[str] = None


@router.get("/health")
async def health():
    return {"ok": True, "service": "backup", "version": "1.0.0"}


@router.get("/summary")
async def summary():
    return {"ok": True, "summary": backup_summary()}


@router.get("/list")
async def list_all():
    return list_backups()


@router.post("/create")
async def create(x_user_id: Optional[str] = Header(None)):
    r = create_backup()
    if not r.get("ok"):
        raise HTTPException(status_code=500, detail=r.get("error"))
    archive = r["archive_bytes"]
    if x_user_id:
        audit.build_entry("backup.created", x_user_id, None,
                          {"sha256": r["archive_sha256"]})
    return {
        "ok": True,
        "archive_b64": base64.b64encode(archive).decode("ascii"),
        "archive_sha256": r["archive_sha256"],
        "json_sha256": r["json_sha256"],
        "size_bytes": r["size_bytes"],
        "meta": r["meta"],
    }


@router.post("/verify")
async def verify(req: RestoreRequest):
    try:
        archive = base64.b64decode(req.archive_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="invalid_b64")
    result = verify_backup(archive)
    if req.sha256:
        result["client_sha256"] = req.sha256
        result["client_match"] = (compute_sha256(archive) == req.sha256)
    return {"ok": result.get("ok", False), "verification": result}


@router.post("/restore")
async def restore(req: RestoreRequest, x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="missing_user_id")
    try:
        archive = base64.b64decode(req.archive_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="invalid_b64")
    v = verify_backup(archive)
    if not v.get("ok"):
        raise HTTPException(status_code=400, detail="backup_invalid")
    audit.build_entry("backup.restore_requested", x_user_id, None,
                      {"sha256": compute_sha256(archive)})
    return {"ok": True, "message": "Verified. Manual restore by DBA.",
            "verification": v}