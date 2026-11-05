# File: backend/api/uploads.py
# Purpose: Server-side file upload to Supabase Storage
# Version: 1.1.0
# Dependencies: fastapi, backend.auth, backend.db, backend.services

import hashlib
import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from supabase import Client

from backend.auth.middleware import get_current_user
from backend.db.supabase_client import get_supabase
from backend.middleware.rate_limit import rate_limit
from backend.services.escrow_helpers import log_event

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/uploads", tags=["uploads"])

ALLOWED_MIME = frozenset({"image/png", "image/jpeg", "image/webp", "application/pdf"})
MAX_BYTES = 10 * 1024 * 1024
ALLOWED_KINDS = frozenset({"kyc", "evidence", "payment_proof"})

BUCKET_MAP = {
    "kyc": "kyc-documents",
    "evidence": "dispute-evidence",
    "payment_proof": "payment-proofs",
}


def _safe_ext(mime: str) -> str:
    return {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "application/pdf": "pdf"}[mime]


def _safe_slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "", s)[:40] or "file"


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_file(
    kind: str = Form(..., description="kyc | evidence | payment_proof"),
    file: UploadFile = File(...),
    user: dict = Depends(rate_limit(max_requests=30, window_seconds=3600, scope="upload")),
    supabase: Client = Depends(get_supabase),
) -> dict[str, Any]:
    kind = (kind or "").strip().lower()
    if kind not in ALLOWED_KINDS:
        raise HTTPException(status_code=422, detail="invalid_kind")

    mime = (file.content_type or "").lower()
    if mime not in ALLOWED_MIME:
        raise HTTPException(status_code=415, detail=f"unsupported_type:{mime}")

    try:
        content = await file.read()
    except Exception as exc:
        log_event("error", "upload", f"read failed: {exc}", user["user_id"])
        raise HTTPException(status_code=400, detail="read_failed")

    if len(content) < 1:
        raise HTTPException(status_code=400, detail="empty_file")
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="file_too_large")

    sha256 = hashlib.sha256(content).hexdigest()
    ext = _safe_ext(mime)
    filename = _safe_slug(file.filename or "file")
    bucket = BUCKET_MAP[kind]
    path = f"{user['user_id']}/{sha256[:16]}-{filename}.{ext}"

    try:
        supabase.storage.from_(bucket).upload(
            path=path,
            file=content,
            file_options={"content-type": mime, "upsert": "true"},
        )
    except Exception as exc:
        log_event("error", "upload", f"storage failed: {exc}", user["user_id"])
        raise HTTPException(status_code=500, detail="storage_failed")

    try:
        signed = supabase.storage.from_(bucket).create_signed_url(path, 60 * 60 * 24 * 7)
        url = signed.get("signedURL") or signed.get("signed_url") or signed.get("signedUrl")
    except Exception:
        url = None

    if not url:
        try:
            url = supabase.storage.from_(bucket).get_public_url(path)
        except Exception:
            url = f"{bucket}/{path}"

    log_event("info", "upload", f"stored {kind}", user["user_id"])
    return {
        "ok": True,
        "bucket": bucket,
        "path": path,
        "file_url": url,
        "file_sha256": sha256,
        "file_type": mime,
        "size_bytes": len(content),
    }