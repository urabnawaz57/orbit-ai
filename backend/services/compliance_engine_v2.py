# File: backend/services/compliance_engine_v2.py
# Version: 2.2.0 (Bug Fixed + Graceful Fallback)
import logging
import json
from pathlib import Path
from rapidfuzz import fuzz

# Safe Import for Data Loader (Handles missing files gracefully)
try:
    from services import international_data_loader as idl
except ImportError:
    from backend.services import international_data_loader as idl

logger = logging.getLogger(__name__)

def resolve_country_rule(country_code: str) -> dict:
    """Dynamically loads country rules from JSON."""
    try:
        db_path = Path(__file__).parent / "rules_db.json"
        if not db_path.exists():
            return {}
        with open(db_path, "r", encoding="utf-8") as f:
            db = json.load(f)
        
        code = (country_code or "").strip().upper()
        EU_CODES = {"AT","BE","BG","HR","CY","CZ","DK","EE","FI","FR","DE","GR","HU","IE","IT","LV","LT","LU","MT","NL","PL","PT","RO","SK","SI","ES","SE"}
        GCC_CODES = {"AE","SA","QA","KW","BH","OM"}

        if code in ("GB", "UK"):
            return db.get("UK", db.get("DEFAULT", {}))
        if code in db and code not in ("export_origin_rules",):
            return db[code]
        if code in EU_CODES:
            return db.get("EU", db.get("DEFAULT", {}))
        if code in GCC_CODES:
            return db.get("GCC", db.get("DEFAULT", {}))
        return db.get("DEFAULT", {})
    except Exception as e:
        logger.error(f"Error resolving country rule: {e}")
        return {}

def check_origin_rules(extracted_data: dict, origin_country: str) -> list:
    """Checks export-side rules (e.g., PK E-Form + NTN)."""
    try:
        db_path = Path(__file__).parent / "rules_db.json"
        if not db_path.exists():
            return []
        with open(db_path, "r", encoding="utf-8") as f:
            db = json.load(f)
        
        export_rules = db.get("export_origin_rules", {})
        origin = (origin_country or "").strip().upper()
        if not origin:
            return []

        rules = export_rules.get(origin) or export_rules.get("DEFAULT", {})
        mandatory = rules.get("mandatory_fields", [])
        if not mandatory:
            return []

        flat = {}
        for doc_name, fields in extracted_data.items():
            if not isinstance(fields, dict): continue
            for k, v in fields.items():
                flat[k] = str(v.get("value", "") if isinstance(v, dict) else v or "").strip()

        strictness = rules.get("strictness", "HIGH")
        fail_status = "CRITICAL_FAIL" if strictness == "HIGH" else "WARNING"
        results = []

        for field in mandatory:
            if flat.get(field):
                results.append({"name": f"Origin_{field.upper()}", "status": "PASS", "message": f"Origin '{origin}' requirement '{field}' satisfied."})
            else:
                results.append({"name": f"Origin_{field.upper()}", "status": fail_status, "message": f"Origin '{origin}' requires '{field}' for export. Missing."})
        return results
    except Exception as e:
        logger.error(f"Error checking origin rules: {e}")
        return []

def run_full_screening(extracted_data: dict, destination_country: str, all_text: str = "") -> dict:
    checks = []
    if not isinstance(extracted_data, dict):
        extracted_data = {}

    # 1. Sanctions Check (Two-Tier: 85% - 91.99% Warning, 92%+ Critical)
    sanctions_list = idl.load_sanctions() # Safe load (no open() bug)
    inv = extracted_data.get("invoice", {})
    names_to_check = []
    
    if isinstance(inv, dict):
        buyer = inv.get("buyer_name", {})
        seller = inv.get("seller_name", {})
        if isinstance(buyer, dict) and buyer.get("value"): names_to_check.append(("Buyer", buyer["value"]))
        if isinstance(seller, dict) and seller.get("value"): names_to_check.append(("Seller", seller["value"]))

    for role, name in names_to_check:
        name_str = str(name).strip().upper()
        if not name_str: continue
        
        best_score = 0
        best_match = ""
        for sanctioned in sanctions_list:
            score = fuzz.token_sort_ratio(name_str, str(sanctioned).upper())
            if score > best_score:
                best_score = score
                best_match = sanctioned

        if best_score >= 92:
            checks.append({"name": "Sanctions", "status": "CRITICAL_FAIL", "message": f"Sanctions Match ({round(best_score,1)}%): {role} '{name}' ~ '{best_match}'."})
        elif best_score >= 85:
            checks.append({"name": "Sanctions", "status": "WARNING", "message": f"Potential Sanctions Match ({round(best_score,1)}%): {role} '{name}' ~ '{best_match}'. Review required."})

    # 2. FATF Check
    fatf = idl.load_fatf_blacklist()
    dest = str(destination_country).strip().upper()
    if dest in fatf:
        checks.append({"name": "FATF_Blacklist", "status": "CRITICAL_FAIL", "message": f"Destination '{dest}' is on FATF blacklist."})

    # 3. PEP Check
    pep_list = idl.load_pep()
    for role, name in names_to_check:
        name_str = str(name).strip().upper()
        for pep in pep_list:
            if fuzz.token_sort_ratio(name_str, str(pep).upper()) >= 90:
                checks.append({"name": "PEP_Check", "status": "WARNING", "message": f"PEP Match: {role} '{name}' ~ '{pep}'."})
                break

    # 4. Dynamic Country Rules (JSON)
    rules = resolve_country_rule(dest)
    mandatory = rules.get("mandatory_fields", [])
    
    flat = {}
    for doc_type, fields in extracted_data.items():
        if isinstance(fields, dict):
            for k, v in fields.items():
                flat[k] = str(v.get("value", "") if isinstance(v, dict) else v or "").strip()

    for field in mandatory:
        if flat.get(field):
            checks.append({"name": f"JSON_{field.upper()}", "status": "PASS", "message": f"Field '{field}' present for {dest}."})
        else:
            checks.append({"name": f"JSON_{field.upper()}", "status": "CRITICAL_FAIL", "message": f"Missing mandatory field '{field}' for {dest}."})

    # Determine overall
    overall = "PASS"
    for c in checks:
        if c["status"] == "CRITICAL_FAIL":
            overall = "BLOCK"
            break
        elif c["status"] == "WARNING" and overall == "PASS":
            overall = "REVIEW"

    return {"checks": checks, "overall": overall}
