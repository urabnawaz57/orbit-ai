import os, time, logging
logger = logging.getLogger(__name__)
try:
    from backend.services.rule_citations import cite_for
except ImportError:
    from services.rule_citations import cite_for
# (id, title, docs, severity, core, desc)  - ALL TEXT IN PROPER ENGLISH
RULES = [
 ("DOCUMENTS_PRESENT","All 3 documents present","INV+PL+BL","critical",True,"All three documents must be uploaded"),
 ("PRESENCE_INVOICE","Invoice mandatory fields","INV","critical",True,"Mandatory invoice elements (number, date, parties, value, currency, HS)"),
 ("PRESENCE_INVOICE_SECONDARY","Invoice secondary fields","INV","warning",False,"Customs/LC dependent fields (incoterms, origin, ports)"),
 ("PRESENCE_PACKING_LIST","Packing List mandatory fields","PL","critical",True,"Packages, gross & net weight are mandatory"),
 ("PRESENCE_PACKING_LIST_SECONDARY","Packing List secondary fields","PL","warning",False,"Marks, CBM, parties, ports"),
 ("PRESENCE_BILL_OF_LADING","B/L mandatory fields","BL","critical",True,"B/L number, date, parties, vessel, ports, weight, freight"),
 ("PRESENCE_BILL_OF_LADING_SECONDARY","B/L secondary fields","BL","warning",False,"Notify party, voyage, CBM, container/seal"),
 ("DATE_HIERARCHY","Date hierarchy","INV+PL+BL","critical",True,"B/L date must not precede Invoice/PL date"),
 ("X05_DATE_HIERARCHY","Date hierarchy","INV+PL+BL","critical",True,"B/L date must not precede Invoice/PL date"),
 ("X05_PRESENTATION_PERIOD","21-day presentation (UCP 14c)","BL","warning",False,"B/L older than 21 days = stale presentation risk"),
 ("WEIGHT_MATCH","Gross weight match","PL+BL","critical",True,"Gross weight must match across documents (1% tolerance)"),
 ("X08_GROSS_WEIGHT","Gross weight match (unit-aware)","INV+PL+BL","critical",True,"KG/MT/LBS normalised, 1% tolerance"),
 ("NET_WEIGHT","Net weight match","INV+PL","critical",True,"Net weight must match; net must not exceed gross"),
 ("X09_NET_WEIGHT","Net weight match + sanity","INV+PL","critical",True,"Net weight must match; net must not exceed gross"),
 ("INVOICE_REFERENCE","Invoice reference exact","INV+PL+BL","critical",True,"Invoice number must be identical on every document"),
 ("X04_INVOICE_REF","Invoice reference exact","INV+PL+BL","critical",True,"Invoice number must be identical on every document"),
 ("SEAL_NUMBER","Seal number match","PL+BL","critical",True,"Seal must match exactly - tamper risk"),
 ("X13_SEAL","Seal number match (label-anchored)","PL+BL","critical",True,"Seal read only from Seal No: labels; must match exactly"),
 ("CONTAINER_NUMBER","Container number match","PL+BL","critical",True,"ISO 6346 container must match exactly"),
 ("X12_CONTAINER","Container number match","PL+BL","critical",True,"ISO 6346 container must match exactly"),
 ("HS_CODE","HS code first-6 match","INV+PL+BL","critical",True,"First 6 HS digits must match everywhere"),
 ("X16_HS_CODE","HS code first-6 match","INV+PL+BL","critical",True,"First 6 HS digits must match everywhere"),
 ("FREIGHT_TERMS","Incoterms vs Freight","INV+BL","critical",True,"CIF/CFR/CPT/CIP/DAP/DPU/DDP = Prepaid; FOB/EXW/FCA/FAS = Collect"),
 ("X18_INCOTERMS_FREIGHT","Incoterms vs Freight","INV+BL","critical",True,"CIF/CFR/CPT/CIP/DAP/DPU/DDP = Prepaid; FOB/EXW/FCA/FAS = Collect"),
 ("LINE_VALUE_MATH","Invoice line math","INV","critical",True,"qty x price = extended value; line sum = invoice total"),
 ("X21_LINE_MATH","Invoice line math","INV","critical",True,"qty x price = extended value; line sum = invoice total"),
 ("SHIPPER_MATCH","Shipper name match","INV+PL+BL","critical",False,"Shipper must not conflict; spelling variance = warning"),
 ("X01_SHIPPER","Shipper name match","INV+PL+BL","critical",False,"Conflict = CRITICAL, spelling variance = WARNING"),
 ("CONSIGNEE_MATCH","Consignee name match","INV+PL+BL","critical",False,"Consignee must not conflict"),
 ("X02_CONSIGNEE","Consignee match (+To-Order LC)","INV+PL+BL","critical",False,"To-Order L/C consignee = warning, not failure"),
 ("NOTIFY_PARTY","Notify Party match","INV+BL","warning",False,"Must match when stated (L/C dependent)"),
 ("X03_NOTIFY","Notify Party match","INV+BL","warning",False,"Must match when stated (L/C dependent)"),
 ("POL_MATCH","Port of Loading match","INV+PL+BL","critical",False,"Loading port must not conflict"),
 ("X06_POL","Port of Loading match","INV+PL+BL","critical",False,"Country suffix tolerant comparison"),
 ("POD_MATCH","Port of Discharge match","INV+PL+BL","critical",False,"Discharge port must not conflict"),
 ("X07_POD","Port of Discharge match","INV+PL+BL","critical",False,"Country suffix tolerant comparison"),
 ("CARTON_COUNT","Package count match","INV+PL+BL","critical",False,"Carton count and unit must match"),
 ("X10_PACKAGE_COUNT","Package count + unit match","INV+PL+BL","critical",False,"Count conflict = CRITICAL, unit difference = WARNING"),
 ("CBM_VOLUME","CBM match","PL+BL","warning",False,"Volume is the freight basis"),
 ("X11_CBM","CBM match","PL+BL","warning",False,"<=1% PASS, 1-10% WARNING, >10% CRITICAL"),
 ("X11_CBM_INTERNAL","PL internal CBM sum","PL","warning",False,"Sum of per-carton CBM must equal stated total"),
 ("VESSEL_VOYAGE","Vessel & voyage match","PL+BL","critical",False,"Wrong vessel = wrong shipment"),
 ("X14_VESSEL","Vessel name match","INV+PL+BL","critical",False,"Vessel name must match where stated"),
 ("X14_VOYAGE","Voyage number match","INV+PL+BL","critical",False,"Voyage number must match where stated"),
 ("MARKS_NUMBERS","Shipping marks match","PL+BL","warning",False,"Terminal identification marks"),
 ("X17_MARKS","Shipping marks match (>=2 docs)","PL+BL","warning",False,"Marks required in at least two documents"),
 ("CARGO_DESCRIPTION","Cargo description non-conflict","INV+PL+BL","critical",False,"Material contradiction = CRITICAL"),
 ("X15_DESCRIPTION","Cargo description non-conflict","INV+PL+BL","critical",False,"Material contradiction = CRITICAL, wording variance = WARNING"),
 ("QUANTITY_CONSISTENCY","Quantity consistency","INV+PL","critical",False,"Line quantities must sum to stated total"),
 ("X19_SHIPPER_ADDRESS","Shipper address tolerance","INV+PL+BL","warning",False,"Minor address differences are acceptable"),
 ("X19_CONSIGNEE_ADDRESS","Consignee address tolerance","INV+PL+BL","warning",False,"Minor address differences are acceptable"),
 ("PARTY_ADDRESS","Party address tolerance","INV+PL+BL","warning",False,"Minor address differences are acceptable"),
 ("PARTY_CONTACT","Party contact tolerance","INV+PL+BL","warning",False,"Phone/email differences produce warning only"),
 ("X20_PARTY_CONTACT","Party contact tolerance","INV+PL+BL","warning",False,"Phone/email differences produce warning only"),
 ("X22_CARTON_RANGES","PL carton ranges sum","PL","warning",False,"Carton range sums must equal stated total"),
 ("X23_DIMENSIONS_CBM","Dimensions to CBM","PL","warning",False,"Dimension-derived CBM must tally with stated CBM"),
]
CORE_RULES = {r[0] for r in RULES if r[4]}
_cache = {}
def _sb():
    from supabase import create_client
    return create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))
def registry_list():
    return [{"rule_id": r[0], "title": r[1], "docs": r[2], "severity": r[3], "core": r[4], "desc": r[5], "cite": cite_for(r[0])} for r in RULES]
def disabled_for(user_id):
    key = user_id or "anon"
    now = time.time()
    c = _cache.get(key)
    if c and now - c[0] < 60: return c[1]
    try:
        rows = _sb().table("rule_settings").select("rule_id").eq("user_id", key).eq("enabled", False).execute()
        d = {r["rule_id"] for r in (rows.data or [])}
    except Exception as e:
        logger.error(f"rule_settings read failed: {e}"); d = set()
    _cache[key] = (now, d)
    return d
def set_rule(user_id, rule_id, enabled):
    _sb().table("rule_settings").upsert({"user_id": user_id, "rule_id": rule_id, "enabled": enabled}, on_conflict="user_id,rule_id").execute()
    _cache.pop(user_id or "anon", None)
def load_custom_rules():
    now = time.time()
    c = _cache.get("__custom__")
    if c and now - c[0] < 60: return c[1]
    try:
        rows = _sb().table("custom_rules").select("*").execute()
        data = rows.data or []
    except Exception as e:
        logger.error(f"custom_rules read failed: {e}"); data = []
    _cache["__custom__"] = (now, data)
    return data
_orig_registry_list = registry_list
def registry_list():
    out = _orig_registry_list()
    for cr in load_custom_rules():
        sev = (cr.get("severity") or "WARNING").upper()
        out.append({"rule_id": "CUSTOM_" + str(cr.get("id",""))[:8], "title": cr.get("title","Custom rule"),
                    "docs": f"{cr.get('doc_a')} vs {cr.get('doc_b')}",
                    "severity": "critical" if sev.startswith("CRIT") else "warning",
                    "core": False, "custom": True, "custom_id": cr.get("id"),
                    "enabled": bool(cr.get("enabled", True)),
                    "desc": cr.get("descr") or f"{cr.get('field_a')} {cr.get('match_type')} vs {cr.get('field_b')}"})
    return out
