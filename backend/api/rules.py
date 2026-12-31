import os, logging, uuid
from fastapi import APIRouter, HTTPException, Header, Request
from pydantic import BaseModel
from typing import Optional
try:
    from backend.services import rules_registry as reg
    from backend.services import rules_catalog as _cat
except ImportError:
    from services import rules_registry as reg
    from services import rules_catalog as _cat

logger = logging.getLogger(__name__)
router = APIRouter()
from backend.api.admin_auth import verify_admin_session

FIELDS = ["invoice_number", "invoice_date", "seller_name", "buyer_name", "total_amount", "currency", "incoterms",
          "hs_code", "country_of_origin", "net_weight", "gross_weight", "number_of_packages", "cbm",
          "container_number", "seal_number", "vessel_name", "voyage_number", "port_of_loading",
          "port_of_discharge", "freight_terms", "mark_and_numbers", "goods_description", "notify_party",
          "quantity", "bl_number", "bl_date"]


def _user_id(authorization):
    if not authorization or not authorization.startswith("Bearer "):
        return None
    try:
        import re as _re
        from supabase import create_client
        raw_url = os.getenv("SUPABASE_URL") or ""
        raw_key = os.getenv("SUPABASE_ANON_KEY") or ""
        m = _re.search(r"https?://([a-z0-9-]+.supabase.co)", raw_url)
        url = f"https://{m.group(1)}" if m else raw_url.strip()
        key = _re.sub(r"[^A-Za-z0-9._-]", "", raw_key)
        u = create_client(url, key).auth.get_user(authorization[7:])
        if not u or not u.user or not getattr(u.user, "email_confirmed_at", None):
            return None
        return u.user.id
    except Exception:
        return None


def _master(request: Request):
    verify_admin_session(request)


@router.get("/fields")
async def field_options():
    return {"fields": FIELDS}


@router.get("")
async def list_rules(authorization: str = Header(None)):
    uid = _user_id(authorization) or "anon"
    disabled = reg.disabled_for(uid)
    rules = _cat.catalog_list(disabled)
    library = _cat.library_list()
    stats = {"total": len(rules), "active": sum(1 for r in rules if r["enabled"]),
             "disabled": sum(1 for r in rules if not r["enabled"]),
             "core": sum(1 for r in rules if r["core"]),
             "locked": sum(1 for r in rules if r.get("locked")),
             "critical": sum(1 for r in rules if r["severity"] == "critical"),
             "warning": sum(1 for r in rules if r["severity"] == "warning"),
             "custom": sum(1 for r in rules if r.get("custom")),
             "library": len(library)}
    return {"rules": rules, "library": library, "stats": stats}


@router.get("/library")
async def legal_library():
    return {"library": _cat.library_list()}


class ToggleReq(BaseModel):
    rule_id: str
    enabled: bool


class MasterToggleReq(BaseModel):
    user_id: str
    rule_id: str
    enabled: bool


@router.get("/master/{user_id}")
async def master_rules(user_id: str, request: Request):
    _master(request)
    disabled = reg.disabled_for(user_id)
    rules = _cat.catalog_list(disabled)
    return {"rules": rules, "stats": {
        "total": len(rules),
        "active": sum(1 for rule in rules if rule["enabled"]),
        "disabled": sum(1 for rule in rules if not rule["enabled"]),
    }}


@router.post("/master/toggle")
async def master_toggle(req: MasterToggleReq, request: Request):
    _master(request)
    catalog_ids = {rule["rule_id"] for rule in _cat.catalog_list([])}
    if req.rule_id not in catalog_ids:
        raise HTTPException(status_code=404, detail="Unknown compliance rule.")
    if not req.enabled and (
        req.rule_id in reg.CORE_RULES or req.rule_id in _cat.locked_master_ids()
    ):
        raise HTTPException(status_code=409, detail="This compliance rule is locked and cannot be disabled.")
    reg.set_rule(req.user_id, req.rule_id, req.enabled)
    return {"ok": True}


@router.post("/toggle")
async def toggle(req: ToggleReq, authorization: str = Header(None)):
    uid = _user_id(authorization)
    if not uid:
        raise HTTPException(status_code=401, detail="Login required to change rules.")
    if req.rule_id in reg.CORE_RULES:
        raise HTTPException(status_code=409, detail="Core integrity rule cannot be disabled.")
    # NEW: locked legal master rules (CRITICAL_FAIL in master) cannot be toggled off
    if req.enabled is False and req.rule_id in _cat.locked_master_ids():
        raise HTTPException(status_code=409, detail="Locked legal rule (penalty-bearing) cannot be disabled.")
    if req.enabled is False and req.rule_id in _cat.locked_master_ids():
        raise HTTPException(status_code=409, detail="Locked legal rule (penalty-bearing) cannot be disabled.")
    reg.set_rule(uid, req.rule_id, req.enabled)
    return {"ok": True}


@router.post("/reset")
async def reset_rules(authorization: str = Header(None)):
    """Delete all per-user rule_settings rows, returning user to defaults."""
    uid = _user_id(authorization)
    if not uid:
        raise HTTPException(status_code=401, detail="Login required to reset rules.")
    from supabase import create_client
    sb = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    sb.table("rule_settings").delete().eq("user_id", uid).execute()
    reg._cache.pop(uid, None)
    logger.info(f"rule_settings reset for user {uid}")
    return {"ok": True}


class CustomReq(BaseModel):
    title: str
    descr: Optional[str] = ""
    doc_a: str
    field_a: str
    doc_b: str
    field_b: str
    match_type: str = "exact"
    tolerance: float = 1.0
    severity: str = "WARNING"


@router.get("/custom")
async def custom_list(request: Request):
    _master(request)
    return {"rules": reg.load_custom_rules()}


@router.post("/custom")
async def custom_create(req: CustomReq, request: Request):
    _master(request)
    if not req.title.strip():
        raise HTTPException(status_code=422, detail="Title required.")
    if req.field_a not in FIELDS or req.field_b not in FIELDS:
        raise HTTPException(status_code=422, detail="Unknown field.")
    if req.match_type not in ("exact", "fuzzy", "numeric", "presence"):
        raise HTTPException(status_code=422, detail="Bad match_type.")
    row = {"id": str(uuid.uuid4()), "title": req.title.strip(), "descr": (req.descr or "").strip(),
           "doc_a": req.doc_a, "field_a": req.field_a, "doc_b": req.doc_b, "field_b": req.field_b,
           "match_type": req.match_type, "tolerance": req.tolerance,
           "severity": "CRITICAL_FAIL" if req.severity.upper().startswith("CRIT") else "WARNING",
           "enabled": True}
    from supabase import create_client
    sb = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    sb.table("custom_rules").insert(row).execute()
    reg._cache.pop("custom", None)
    logger.info(f"Master added custom rule: {row['title']}")
    return {"ok": True, "id": row["id"]}


class CustomToggle(BaseModel):
    id: str
    enabled: bool


@router.post("/custom/toggle")
async def custom_toggle(req: CustomToggle, request: Request):
    _master(request)
    from supabase import create_client
    sb = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    sb.table("custom_rules").update({"enabled": req.enabled}).eq("id", req.id).execute()
    reg._cache.pop("custom", None)
    return {"ok": True}


@router.delete("/custom/{rid}")
async def custom_delete(rid: str, request: Request):
    _master(request)
    from supabase import create_client
    sb = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    sb.table("custom_rules").delete().eq("id", rid).execute()
    reg._cache.pop("custom", None)
    return {"ok": True}