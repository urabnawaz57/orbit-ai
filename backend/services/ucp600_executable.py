# File: backend/services/ucp600_executable.py
# Purpose: UCP 600 executable logic - Articles 14, 18, 20, 28, 30, 31, 33 core rules with real validation
# Version: 1.0.0
# Dependencies: logging, re, typing, datetime

import re
import logging
from datetime import date, datetime
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

def _parse_iso(s: Optional[str]) -> Optional[date]:
    try:
        if not s or not isinstance(s, str): return None
        y, m, d = s.split("-")[:3]
        return date(int(y), int(m), int(d))
    except Exception:
        return None

def _safe_int(v) -> int:
    try:
        if v is None: return 0
        if isinstance(v, int): return v
        if isinstance(v, float): return int(v)
        if isinstance(v, str):
            cleaned = re.sub(r"[^\d-]", "", v)
            return int(cleaned) if cleaned else 0
        return 0
    except Exception:
        return 0

# ============ ARTICLE 14 - Standard for Examination ============
def article_14_standard_examination(presentation: Dict[str, Any], credit: Dict[str, Any]) -> Dict[str, Any]:
    """
    Article 14: Banks examine presentation on the basis of documents alone, within 5 banking days.
    14(a) Documents examined on their face
    14(b) 5 banking days to determine compliance
    14(c) Presentation within 21 calendar days of shipment, before expiry
    14(d) Data need not be identical but must not conflict
    14(e) Description need not be identical but must not conflict
    14(f) If credit does not specify issuer, any issuer acceptable
    14(g) If credit does not specify language, any language acceptable
    14(h) If credit does not specify signatory, any signatory acceptable
    """
    try:
        issues: List[Dict[str, str]] = []
        warnings: List[Dict[str, str]] = []

        # 14(a): all docs presented
        required = credit.get("documents_required") or []
        presented = presentation.get("documents") or {}
        missing = [d for d in required if d.lower() not in [k.lower() for k in presented.keys()]]
        if missing:
            issues.append({"rule": "14(a)", "msg": f"Missing required documents: {missing}", "severity": "CRITICAL"})

        # 14(c): 21-day rule
        ship_date = _parse_iso(presentation.get("shipment_date"))
        pres_date = _parse_iso(presentation.get("presentation_date"))
        expiry = _parse_iso(credit.get("expiry_date"))
        if ship_date and pres_date:
            days = (pres_date - ship_date).days
            if days > 21:
                issues.append({"rule": "14(c)", "msg": f"Presented {days} days after shipment (max 21)", "severity": "CRITICAL"})
        if expiry and pres_date and pres_date > expiry:
            issues.append({"rule": "14(c)", "msg": "Presentation after expiry", "severity": "CRITICAL"})

        # 14(d): data must not conflict
        for d in ["buyer_name", "seller_name", "currency", "amount", "goods_description"]:
            vals = []
            for doc_name, doc_data in presented.items():
                if isinstance(doc_data, dict) and d in doc_data:
                    vals.append((doc_name, str(doc_data[d]).lower().strip()))
            uniq = set(v for _, v in vals)
            if len(uniq) > 1:
                warnings.append({"rule": "14(d)", "msg": f"Data conflict on {d}: {[v for _,v in vals]}", "severity": "HIGH"})

        return {
            "article": "14",
            "title": "Standard for Examination of Documents",
            "compliant": len(issues) == 0,
            "critical_issues": issues,
            "warnings": warnings,
            "banking_days_allowed": 5,
        }
    except Exception as e:
        logger.error("article_14 failed: %s", e, exc_info=True)
        return {"article": "14", "error": str(e), "compliant": False}

# ============ ARTICLE 18 - Commercial Invoice ============
def article_18_commercial_invoice(invoice: Dict[str, Any], credit: Dict[str, Any]) -> Dict[str, Any]:
    """
    18(a) Invoice must be made out in name of applicant (buyer = LC applicant)
    18(b) Invoice made out to order of applicant if not stated
    18(c) Goods description must correspond with credit
    18(d) No extra charges unless permitted
    """
    try:
        issues, warnings = [], []

        # 18(a): invoice buyer must match LC applicant
        applicant = (credit.get("applicant") or "").strip().lower()
        buyer = (invoice.get("buyer_name") or "").strip().lower()
        if applicant and buyer:
            if applicant != buyer:
                issues.append({"rule": "18(a)", "msg": f"Invoice buyer '{buyer}' != LC applicant '{applicant}'", "severity": "CRITICAL"})

        # 18(c): goods description
        credit_goods = (credit.get("goods_description") or "").strip().lower()
        inv_goods = (invoice.get("goods_description") or "").strip().lower()
        if credit_goods and inv_goods:
            # Goods description must not conflict; need not be identical
            credit_tokens = set(re.findall(r"\w+", credit_goods))
            inv_tokens = set(re.findall(r"\w+", inv_goods))
            if credit_tokens and inv_tokens:
                overlap = len(credit_tokens & inv_tokens) / len(credit_tokens | inv_tokens)
                if overlap < 0.3:
                    warnings.append({"rule": "18(c)", "msg": f"Goods description overlap {overlap:.0%} — potential mismatch", "severity": "HIGH"})

        # 18(d): extra charges
        extras = invoice.get("extra_charges") or []
        credit_allows_extras = credit.get("extras_allowed", False)
        if extras and not credit_allows_extras:
            issues.append({"rule": "18(d)", "msg": f"Extra charges not permitted: {extras}", "severity": "HIGH"})

        # Invoice must be by beneficiary
        beneficiary = (credit.get("beneficiary") or "").strip().lower()
        seller = (invoice.get("seller_name") or "").strip().lower()
        if beneficiary and seller and beneficiary != seller:
            issues.append({"rule": "18(a)", "msg": "Invoice not made by LC beneficiary", "severity": "CRITICAL"})

        return {
            "article": "18",
            "title": "Commercial Invoice",
            "compliant": len(issues) == 0,
            "critical_issues": issues,
            "warnings": warnings,
        }
    except Exception as e:
        logger.error("article_18 failed: %s", e, exc_info=True)
        return {"article": "18", "error": str(e), "compliant": False}

# ============ ARTICLE 20 - Bill of Lading ============
def article_20_bill_of_lading(bl: Dict[str, Any], credit: Dict[str, Any]) -> Dict[str, Any]:
    """
    20(a) B/L must indicate carrier name, be signed
    20(a)(ii) Indicate goods shipped on board
    20(a)(iii) Indicate port of loading and port of discharge
    20(a)(iv) Sole original B/L or full set
    """
    try:
        issues, warnings = [], []

        # Carrier + signature
        if not bl.get("carrier_name"):
            issues.append({"rule": "20(a)(i)", "msg": "B/L carrier name missing", "severity": "CRITICAL"})
        if not bl.get("signed", True):
            issues.append({"rule": "20(a)(i)", "msg": "B/L not signed", "severity": "CRITICAL"})

        # On board notation
        if not bl.get("on_board_date"):
            warnings.append({"rule": "20(a)(ii)", "msg": "On-board notation/date missing", "severity": "HIGH"})

        # Ports
        pol = (bl.get("port_of_loading") or "").strip()
        pod = (bl.get("port_of_discharge") or "").strip()
        if not pol:
            issues.append({"rule": "20(a)(iii)", "msg": "Port of loading missing", "severity": "CRITICAL"})
        if not pod:
            issues.append({"rule": "20(a)(iii)", "msg": "Port of discharge missing", "severity": "CRITICAL"})

        # Credit-specified ports must match
        credit_pol = (credit.get("port_of_loading") or "").strip().lower()
        credit_pod = (credit.get("port_of_discharge") or "").strip().lower()
        if credit_pol and pol.lower() != credit_pol:
            warnings.append({"rule": "20(a)(iii)", "msg": f"POL '{pol}' != credit '{credit_pol}'", "severity": "HIGH"})
        if credit_pod and pod.lower() != credit_pod:
            warnings.append({"rule": "20(a)(iii)", "msg": f"POD '{pod}' != credit '{credit_pod}'", "severity": "HIGH"})

        # Original count
        originals = _safe_int(bl.get("number_of_originals"))
        if originals < 1:
            issues.append({"rule": "20(a)(iv)", "msg": "B/L original count must be >= 1", "severity": "CRITICAL"})

        return {
            "article": "20",
            "title": "Bill of Lading",
            "compliant": len(issues) == 0,
            "critical_issues": issues,
            "warnings": warnings,
        }
    except Exception as e:
        logger.error("article_20 failed: %s", e, exc_info=True)
        return {"article": "20", "error": str(e), "compliant": False}

# ============ ARTICLE 28 - Insurance ============
def article_28_insurance(insurance: Dict[str, Any], credit: Dict[str, Any], invoice: Dict[str, Any]) -> Dict[str, Any]:
    """
    28(a) Insurance must be issued by insurance company/underwriter
    28(f)(ii) Minimum coverage 110% of CIF value (or invoice value if CIF not stated)
    Currency must match credit currency
    """
    try:
        issues, warnings = [], []

        # Issuer
        if not insurance.get("insurer_name"):
            issues.append({"rule": "28(a)", "msg": "Insurance issuer name missing", "severity": "CRITICAL"})

        # 28(f)(ii): 110% rule
        total = _safe_int(invoice.get("total_amount"))
        coverage = _safe_int(insurance.get("coverage_amount"))
        if total > 0:
            required_min = int(total * 1.1)
            if coverage < required_min:
                issues.append({"rule": "28(f)(ii)", "msg": f"Coverage {coverage} < 110% of invoice ({required_min})", "severity": "CRITICAL"})

        # Currency match
        credit_cur = (credit.get("currency") or "").upper()
        ins_cur = (insurance.get("currency") or "").upper()
        if credit_cur and ins_cur and credit_cur != ins_cur:
            issues.append({"rule": "28(f)(ii)", "msg": f"Insurance currency {ins_cur} != credit {credit_cur}", "severity": "CRITICAL"})

        # Risks covered
        if not insurance.get("risks_covered"):
            warnings.append({"rule": "28", "msg": "Risks covered not specified", "severity": "HIGH"})

        return {
            "article": "28",
            "title": "Insurance Document and Coverage",
            "compliant": len(issues) == 0,
            "critical_issues": issues,
            "warnings": warnings,
            "min_coverage_percent": 110,
        }
    except Exception as e:
        logger.error("article_28 failed: %s", e, exc_info=True)
        return {"article": "28", "error": str(e), "compliant": False}

# ============ ARTICLE 30 - Tolerance ============
def article_30_tolerance(credit: Dict[str, Any], presentation: Dict[str, Any]) -> Dict[str, Any]:
    """
    30(a) "About"/"approximately" = ±10%
    30(b) When credit doesn't state tolerance, allow ±5% (if quantity is fixed)
    30(c) Quantity tolerance ±10% only when "about" used
    """
    try:
        credit_amount = _safe_int(credit.get("amount"))
        pres_amount = _safe_int(presentation.get("total_amount"))
        if credit_amount <= 0 or pres_amount <= 0:
            return {"article": "30", "compliant": True, "note": "amounts_not_specified"}

        word = (credit.get("tolerance_word") or "").lower()
        if "about" in word or "approximately" in word or "circa" in word:
            pct = 10
        else:
            pct = 5
        lo = int(credit_amount * (100 - pct) / 100)
        hi = int(credit_amount * (100 + pct) / 100)
        ok = lo <= pres_amount <= hi
        return {
            "article": "30",
            "title": "Tolerance in Amount",
            "compliant": ok,
            "tolerance_percent": pct,
            "allowed_range": [lo, hi],
            "presented": pres_amount,
            "credit_amount": credit_amount,
        }
    except Exception as e:
        logger.error("article_30 failed: %s", e, exc_info=True)
        return {"article": "30", "error": str(e), "compliant": False}

# ============ ARTICLE 31 - Partial Shipment ============
def article_31_partial_shipment(credit: Dict[str, Any], presentation: Dict[str, Any]) -> Dict[str, Any]:
    """31(a) Partial drawings/shipments allowed unless prohibited."""
    try:
        prohibited = (credit.get("partial_shipment") or "").lower().strip()
        shipments = presentation.get("shipments") or []
        if prohibited in ("prohibited", "not allowed", "not permitted"):
            if len(shipments) > 1:
                return {
                    "article": "31",
                    "compliant": False,
                    "critical_issues": [{"rule": "31(a)", "msg": f"Partial shipment prohibited but {len(shipments)} shipments presented", "severity": "CRITICAL"}],
                }
        return {"article": "31", "compliant": True}
    except Exception as e:
        logger.error("article_31 failed: %s", e, exc_info=True)
        return {"article": "31", "error": str(e), "compliant": False}

# ============ ARTICLE 33 - Hours of Presentation ============
def article_33_expiry_extension(expiry_iso: str, last_day_type: str) -> Dict[str, Any]:
    """33(a) If expiry/presentation falls on non-banking day, extend to next banking day."""
    try:
        from datetime import timedelta
        exp = _parse_iso(expiry_iso)
        if not exp: return {"article": "33", "error": "invalid_date"}
        if last_day_type in ("saturday", "sunday", "bank_holiday"):
            # Extend to next Monday/working day
            days = 1
            if last_day_type == "saturday": days = 2
            new_exp = exp + timedelta(days=days)
            return {"article": "33", "compliant": True, "original": expiry_iso, "extended": new_exp.isoformat(), "reason": last_day_type}
        return {"article": "33", "compliant": True, "note": "expiry on banking day"}
    except Exception as e:
        logger.error("article_33 failed: %s", e, exc_info=True)
        return {"article": "33", "error": str(e)}

# ============ MASTER - Run all executable articles ============
def run_all_executable(docs: Dict[str, Any], credit: Dict[str, Any]) -> Dict[str, Any]:
    """Run all executable UCP 600 articles."""
    try:
        results = []
        checks = [
            ("14", article_14_standard_examination(docs, credit)),
            ("18", article_18_commercial_invoice(docs.get("invoice", {}), credit)),
            ("20", article_20_bill_of_lading(docs.get("bill_of_lading", {}), credit)),
            ("28", article_28_insurance(docs.get("insurance", {}), credit, docs.get("invoice", {}))),
            ("30", article_30_tolerance(credit, docs.get("invoice", {}))),
            ("31", article_31_partial_shipment(credit, docs)),
        ]
        total_critical = 0
        total_warnings = 0
        for art_id, r in checks:
            results.append(r)
            total_critical += len(r.get("critical_issues", []))
            total_warnings += len(r.get("warnings", []))
        overall = "PASS" if total_critical == 0 else "FAIL"
        return {
            "overall": overall,
            "articles_run": len(checks),
            "total_critical_issues": total_critical,
            "total_warnings": total_warnings,
            "results": results,
        }
    except Exception as e:
        logger.error("run_all_executable failed: %s", e, exc_info=True)
        return {"overall": "ERROR", "error": str(e)}

def list_executable_articles() -> List[Dict[str, str]]:
    return [
        {"article": "14", "title": "Standard for Examination"},
        {"article": "18", "title": "Commercial Invoice"},
        {"article": "20", "title": "Bill of Lading"},
        {"article": "28", "title": "Insurance Document"},
        {"article": "30", "title": "Tolerance in Amount"},
        {"article": "31", "title": "Partial Shipment"},
        {"article": "33", "title": "Hours of Presentation"},
    ]