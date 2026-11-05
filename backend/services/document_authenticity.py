# File: backend/services/document_authenticity.py
# Purpose: Authenticity for Invoice, PL, BL
# Version: 2.0.0
import logging
logger = logging.getLogger(__name__)

def verify_authenticity(text: str, doc_type: str, extracted: dict) -> dict:
    score = 100
    issues = []
    validations = {"math": "PASS", "mandatory": "PASS"}

    # 1. Math Checks
    try:
        if doc_type == "invoice":
            amt = float(str(extracted.get("amount", {}).get("value", "0")).replace(",", ""))
            qty = float(str(extracted.get("quantity", {}).get("value", "0")).replace(",", ""))
            unit = float(str(extracted.get("unit_price", {}).get("value", "0")).replace(",", ""))
            if qty > 0 and unit > 0 and amt > 0 and abs((qty*unit) - amt) > 2.0:
                validations["math"] = "FAIL"
                score -= 30
                issues.append(f"Invoice Math Error: {qty}x{unit} != {amt}")
                
        elif doc_type == "packing_list":
            gross = float(str(extracted.get("gross_weight", {}).get("value", "0")).replace(",", ""))
            net = float(str(extracted.get("net_weight", {}).get("value", "0")).replace(",", ""))
            if gross > 0 and net > 0 and net > gross:
                validations["math"] = "FAIL"
                score -= 30
                issues.append(f"PL Weight Error: Net ({net}) > Gross ({gross})")
    except Exception:
        pass

    # 2. Mandatory Fields
    if doc_type == "invoice" and ("hs_code" not in extracted or "incoterms" not in extracted):
        validations["mandatory"] = "WARNING"
        score -= 10
        issues.append("Missing HS Code or Incoterms")
        
    if doc_type == "packing_list" and ("gross_weight" not in extracted):
        validations["mandatory"] = "WARNING"
        score -= 10
        issues.append("Missing Gross Weight")
        
    if doc_type == "bill_of_lading" and ("vessel_name" not in extracted or "port_of_loading" not in extracted):
        validations["mandatory"] = "WARNING"
        score -= 10
        issues.append("Missing Vessel or Port of Loading")

    return {
        "is_authentic": score >= 70 and validations["math"] == "PASS",
        "authenticity_score": max(0, score),
        "validations": validations,
        "issues": issues
    }
