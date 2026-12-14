import os, logging, uuid
from fastapi import APIRouter, HTTPException, Request, Header
from pydantic import BaseModel
from typing import Optional
try:
    from backend.services import rules_registry as reg
except ImportError:
    from services import rules_registry as reg
logger = logging.getLogger(__name__)
router = APIRouter()
ADMIN_PASSWORD = os.getenv("ORBIT_ADMIN_PASSWORD", "OrbitMaster@2026!")
FIELDS = ["invoice_number","invoice_date","seller_name","buyer_name","total_amount","currency","incoterms",
          "hs_code","country_of_origin","net_weight","gross_weight","number_of_packages","cbm",
          "container_number","seal_number","vessel_name","voyage_number","port_of_loading",
          "port_of_discharge","freight_terms","mark_and_numbers","goods_description","notify_party",
          "quantity","bl_number","bl_date"]

def _user_id(authorization):
    if not authorization or not authorization.startswith("Bearer "): return None
    try:
        import re as _re
        from supabase import create_client
        raw_url = os.getenv("SUPABASE_URL") or ""
        raw_key = os.getenv("SUPABASE_ANON_KEY") or ""
        m = _re.search(r"https?://([a-z0-9-]+\.supabase\.co)", raw_url)
        url = f"https://{m.group(1)}" if m else raw_url.strip()
        key = _re.sub(r"[^A-Za-z0-9._-]", "", raw_key)
        u = create_client(url, key).auth.get_user(authorization[7:])
        return u.user.id if u and u.user else None
    except Exception:
        return None

def _master(x_admin_key):
    if x_admin_key != ADMIN_PASSWORD: raise HTTPException(status_code=403, detail="Master key required.")

@router.get("/fields")
async def field_options():
    return {"fields": FIELDS}

@router.get("")
async def list_rules(authorization: str = Header(None)):
    uid = _user_id(authorization) or "anon"
    disabled = reg.disabled_for(uid)
    try:
        from backend.services import rules_catalog as _cat
    except ImportError:
        from services import rules_catalog as _cat
    rules = _cat.catalog_list(disabled)
    for r in rules:
        if "enabled" not in r:
            r["enabled"] = True if r["core"] else (r["rule_id"] not in disabled)
    stats = {"total": len(rules), "active": sum(1 for r in rules if r["enabled"]),
             "disabled": sum(1 for r in rules if not r["enabled"]),
             "core": sum(1 for r in rules if r["core"]),
             "critical": sum(1 for r in rules if r["severity"] == "critical"),
             "warning": sum(1 for r in rules if r["severity"] == "warning"),
             "custom": sum(1 for r in rules if r.get("custom"))}
    return {"rules": rules, "stats": stats}

class ToggleReq(BaseModel):
    rule_id: str
    enabled: bool

@router.post("/toggle")
async def toggle(req: ToggleReq, authorization: str = Header(None)):
    uid = _user_id(authorization)
    if not uid: raise HTTPException(status_code=401, detail="Login required to change rules.")
    if req.rule_id in reg.CORE_RULES: raise HTTPException(status_code=409, detail="Core rule cannot be disabled.")
    if req.rule_id.startswith("RULE_") and req.rule_id not in _cat.EXECUTABLE_MASTER: raise HTTPException(status_code=409, detail="Catalog rule - gate not executable yet.")
    if req.rule_id.startswith("CUSTOM_"):
        cr = [c for c in reg.load_custom_rules() if ("CUSTOM_" + str(c.get("id",""))[:8]) == req.rule_id]
        if not cr: raise HTTPException(status_code=404, detail="Unknown custom rule.")
    reg.set_rule(uid, req.rule_id, req.enabled)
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
async def custom_list(x_admin_key: str = Header(None)):
    _master(x_admin_key)
    return {"rules": reg.load_custom_rules()}

@router.post("/custom")
async def custom_create(req: CustomReq, x_admin_key: str = Header(None)):
    _master(x_admin_key)
    if not req.title.strip(): raise HTTPException(status_code=422, detail="Title required.")
    if req.field_a not in FIELDS or req.field_b not in FIELDS: raise HTTPException(status_code=422, detail="Unknown field.")
    if req.match_type not in ("exact","fuzzy","numeric","presence"): raise HTTPException(status_code=422, detail="Bad match_type.")
    row = {"id": str(uuid.uuid4()), "title": req.title.strip(), "descr": (req.descr or "").strip(),
           "doc_a": req.doc_a, "field_a": req.field_a, "doc_b": req.doc_b, "field_b": req.field_b,
           "match_type": req.match_type, "tolerance": req.tolerance,
           "severity": "CRITICAL_FAIL" if req.severity.upper().startswith("CRIT") else "WARNING",
           "enabled": True}
    from supabase import create_client
    sb = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    sb.table("custom_rules").insert(row).execute()
    reg._cache.pop("__custom__", None)
    logger.info(f"Master added custom rule: {row['title']}")
    return {"ok": True, "id": row["id"]}

class CustomToggle(BaseModel):
    id: str
    enabled: bool

@router.post("/custom/toggle")
async def custom_toggle(req: CustomToggle, x_admin_key: str = Header(None)):
    _master(x_admin_key)
    from supabase import create_client
    sb = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    sb.table("custom_rules").update({"enabled": req.enabled}).eq("id", req.id).execute()
    reg._cache.pop("__custom__", None)
    return {"ok": True}

@router.delete("/custom/{rid}")
async def custom_delete(rid: str, x_admin_key: str = Header(None)):
    _master(x_admin_key)
    from supabase import create_client
    sb = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
    sb.table("custom_rules").delete().eq("id", rid).execute()
    reg._cache.pop("__custom__", None)
    return {"ok": True}
