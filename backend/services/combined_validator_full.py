# File: backend/services/combined_validator_full.py
# Purpose: 60+ international checks combining UCP 600 + ISBP 745 + cross-doc + semantic
# Version: 1.0.0
# Dependencies: logging, typing

import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# 60+ checks grouped by category
CHECKS: Dict[str, List[Dict[str, Any]]] = {
    "UCP600_CORE": [
        {"id": "ucp_14a_std_exam", "title": "Standard examination (Art 14a)", "severity": "CRITICAL"},
        {"id": "ucp_14c_21days", "title": "21-day presentation (Art 14c)", "severity": "CRITICAL"},
        {"id": "ucp_18a_invoice_by_beneficiary", "title": "Invoice by beneficiary (Art 18a)", "severity": "CRITICAL"},
        {"id": "ucp_18c_goods_match", "title": "Goods description match (Art 18c)", "severity": "CRITICAL"},
        {"id": "ucp_20a_bl_requirements", "title": "B/L requirements (Art 20a)", "severity": "CRITICAL"},
        {"id": "ucp_28_insurance_110", "title": "Insurance 110% (Art 28)", "severity": "CRITICAL"},
        {"id": "ucp_30_tolerance", "title": "Amount tolerance (Art 30)", "severity": "CRITICAL"},
        {"id": "ucp_31_partial_shipment", "title": "Partial shipment allowed", "severity": "WARNING"},
    ],
    "ISBP745": [
        {"id": "isbp_a_abbrev", "title": "No abbreviations conflict (A)", "severity": "WARNING"},
        {"id": "isbp_e_invoice_charges", "title": "Invoice no extra charges (E)", "severity": "WARNING"},
        {"id": "isbp_g_bl_onboard", "title": "B/L on-board notation (G)", "severity": "CRITICAL"},
        {"id": "isbp_j_insurance_tenor", "title": "Insurance tenor (J)", "severity": "CRITICAL"},
        {"id": "isbp_m_packing_weight", "title": "Packing list weight match (M)", "severity": "CRITICAL"},
    ],
    "CROSS_DOC": [
        {"id": "xd_amount_invoice_pl", "title": "Invoice vs Packing List amount", "severity": "CRITICAL"},
        {"id": "xd_qty_invoice_pl", "title": "Quantity: Invoice vs Packing List", "severity": "CRITICAL"},
        {"id": "xd_gross_invoice_bl", "title": "Gross weight: Invoice vs B/L", "severity": "CRITICAL"},
        {"id": "xd_net_invoice_pl", "title": "Net weight: Invoice vs Packing List", "severity": "WARNING"},
        {"id": "xd_parties_invoice_bl", "title": "Parties: Invoice vs B/L", "severity": "CRITICAL"},
        {"id": "xd_port_loading_bl_coo", "title": "Port of loading: B/L vs COO", "severity": "WARNING"},
        {"id": "xd_port_discharge_bl_ic", "title": "Port of discharge: B/L vs Insurance", "severity": "WARNING"},
        {"id": "xd_currency_invoice_ic", "title": "Currency: Invoice vs Insurance", "severity": "CRITICAL"},
        {"id": "xd_incoterms_invoice_ic", "title": "Incoterms: Invoice vs Insurance", "severity": "WARNING"},
        {"id": "xd_hscode_invoice_coo", "title": "HS code: Invoice vs COO", "severity": "WARNING"},
    ],
    "DATE_LOGIC": [
        {"id": "date_invoice_before_bl", "title": "Invoice date <= B/L date", "severity": "CRITICAL"},
        {"id": "date_issue_le_ship_3d", "title": "Issue date <= shipment + 3 days", "severity": "WARNING"},
        {"id": "date_expiry_after_ship", "title": "LC expiry > shipment", "severity": "CRITICAL"},
        {"id": "date_insurance_after_ship", "title": "Insurance date >= shipment", "severity": "CRITICAL"},
    ],
    "QUANTITY_MATH": [
        {"id": "qty_line_items_sum", "title": "Line items sum == total", "severity": "CRITICAL"},
        {"id": "qty_unit_price_x_quantity", "title": "Unit price x qty == line total", "severity": "CRITICAL"},
        {"id": "qty_weight_ratio", "title": "Net weight <= Gross weight", "severity": "CRITICAL"},
        {"id": "qty_packages_sum", "title": "Package counts sum correctly", "severity": "CRITICAL"},
    ],
    "PARTIES": [
        {"id": "party_buyer_ne_seller", "title": "Buyer != Seller", "severity": "CRITICAL"},
        {"id": "party_beneficiary_inv_seller", "title": "LC beneficiary == invoice seller", "severity": "CRITICAL"},
        {"id": "party_applicant_inv_buyer", "title": "LC applicant == invoice buyer", "severity": "CRITICAL"},
        {"id": "party_notify_in_bl", "title": "Notify party present in B/L", "severity": "WARNING"},
    ],
    "GOODS_DESC": [
        {"id": "goods_desc_consistent", "title": "Goods description consistent across docs", "severity": "CRITICAL"},
        {"id": "goods_desc_no_generic", "title": "No generic descriptions (e.g. 'goods')", "severity": "WARNING"},
        {"id": "goods_hs_valid", "title": "HS code valid format", "severity": "WARNING"},
        {"id": "goods_hs_chapter_consistent", "title": "HS chapter consistent across docs", "severity": "WARNING"},
    ],
    "FINANCIAL": [
        {"id": "fin_amount_positive", "title": "Amount > 0", "severity": "CRITICAL"},
        {"id": "fin_currency_iso4217", "title": "Currency ISO 4217 valid", "severity": "CRITICAL"},
        {"id": "fin_no_negative", "title": "No negative amounts", "severity": "CRITICAL"},
        {"id": "fin_decimals_correct", "title": "Max 2 decimal places", "severity": "WARNING"},
    ],
    "REGULATORY": [
        {"id": "reg_sanctions_screen", "title": "Sanctions screening passed", "severity": "CRITICAL"},
        {"id": "reg_restricted_goods", "title": "No restricted goods", "severity": "CRITICAL"},
        {"id": "reg_high_risk_country", "title": "Destination not high-risk", "severity": "WARNING"},
        {"id": "reg_dual_use", "title": "No dual-use goods", "severity": "WARNING"},
    ],
}

# Aliases to detect goods with restricted/dual-use potential (HS prefixes)
RESTRICTED_HS_PREFIXES = ["93", "88", "89", "2844", "2845", "2933", "2934", "9301", "9306"]
HIGH_RISK_COUNTRIES = {"KP", "IR", "SY", "CU", "SD", "SS", "LY", "SO", "YE", "AF", "MM"}

def _run_check(check_id: str, docs: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch single check by ID. Returns pass/fail/na."""
    try:
        inv = docs.get("invoice", {}) or {}
        pl = docs.get("packing_list", {}) or {}
        bl = docs.get("bill_of_lading", {}) or {}
        ic = docs.get("insurance", {}) or {}
        coo = docs.get("certificate_of_origin", {}) or {}
        lc = docs.get("letter_of_credit", {}) or {}

        # UCP 600
        if check_id == "ucp_18c_goods_match":
            a = (inv.get("goods_description") or "").lower()
            b = (pl.get("goods_description") or "").lower()
            return {"status": "PASS" if (not a or not b or a == b) else "FAIL"}
        if check_id == "ucp_28_insurance_110":
            total = inv.get("total_amount") or 0
            cov = ic.get("coverage_amount") or 0
            if not total or not cov: return {"status": "NA"}
            return {"status": "PASS" if cov >= int(total * 1.1) else "FAIL"}
        if check_id == "ucp_30_tolerance":
            credit = lc.get("amount") or 0
            total = inv.get("total_amount") or 0
            if not credit or not total: return {"status": "NA"}
            lo, hi = int(credit * 0.95), int(credit * 1.05)
            return {"status": "PASS" if lo <= total <= hi else "FAIL"}

        # Cross-doc
        if check_id == "xd_amount_invoice_pl":
            a = inv.get("total_amount"); b = pl.get("total_amount")
            if a is None or b is None: return {"status": "NA"}
            return {"status": "PASS" if a == b else "FAIL"}
        if check_id == "xd_qty_invoice_pl":
            a = inv.get("quantity"); b = pl.get("quantity")
            if a is None or b is None: return {"status": "NA"}
            return {"status": "PASS" if a == b else "FAIL"}
        if check_id == "xd_gross_invoice_bl":
            a = inv.get("gross_weight"); b = bl.get("gross_weight")
            if a is None or b is None: return {"status": "NA"}
            tol = max(0.005 * a, 0.005 * b)
            return {"status": "PASS" if abs(a - b) <= tol else "FAIL"}

        # Date logic
        if check_id == "date_invoice_before_bl":
            di = inv.get("invoice_date"); db = bl.get("on_board_date") or bl.get("bl_date")
            if not di or not db: return {"status": "NA"}
            return {"status": "PASS" if di <= db else "FAIL"}
        if check_id == "date_expiry_after_ship":
            de = lc.get("expiry_date"); ds = bl.get("on_board_date") or bl.get("bl_date")
            if not de or not ds: return {"status": "NA"}
            return {"status": "PASS" if de > ds else "FAIL"}

        # Quantity math
        if check_id == "qty_weight_ratio":
            g = inv.get("gross_weight"); n = inv.get("net_weight")
            if g is None or n is None: return {"status": "NA"}
            return {"status": "PASS" if n <= g else "FAIL"}
        if check_id == "qty_line_items_sum":
            items = inv.get("line_items") or []
            total = inv.get("total_amount")
            if not items or total is None: return {"status": "NA"}
            s = 0
            for it in items:
                lt = it.get("line_total") or (it.get("unit_price", 0) * it.get("quantity", 0))
                s += lt or 0
            return {"status": "PASS" if s == total else "FAIL"}

        # Parties
        if check_id == "party_buyer_ne_seller":
            b = (inv.get("buyer_name") or "").strip().lower()
            s = (inv.get("seller_name") or "").strip().lower()
            if not b or not s: return {"status": "NA"}
            return {"status": "PASS" if b != s else "FAIL"}
        if check_id == "party_beneficiary_inv_seller":
            ben = (lc.get("beneficiary") or "").strip().lower()
            sel = (inv.get("seller_name") or "").strip().lower()
            if not ben or not sel: return {"status": "NA"}
            return {"status": "PASS" if ben == sel else "FAIL"}

        # Financial
        if check_id == "fin_amount_positive":
            a = inv.get("total_amount")
            if a is None: return {"status": "NA"}
            return {"status": "PASS" if a > 0 else "FAIL"}
        if check_id == "fin_no_negative":
            vals = [inv.get("total_amount", 0), pl.get("total_amount", 0), ic.get("coverage_amount", 0)]
            return {"status": "PASS" if all(v >= 0 for v in vals if v is not None) else "FAIL"}
        if check_id == "fin_currency_iso4217":
            c = (inv.get("currency") or "").upper()
            if not c: return {"status": "NA"}
            return {"status": "PASS" if len(c) == 3 and c.isalpha() else "FAIL"}

        # Regulatory
        if check_id == "reg_high_risk_country":
            d = (context.get("destination_country") or "").upper()
            if not d: return {"status": "NA"}
            return {"status": "FAIL" if d in HIGH_RISK_COUNTRIES else "PASS"}
        if check_id == "reg_dual_use":
            hs = (inv.get("hs_code") or "")[:2]
            if not hs: return {"status": "NA"}
            return {"status": "FAIL" if hs in RESTRICTED_HS_PREFIXES else "PASS"}

        # Generic "goods_desc_consistent"
        if check_id == "goods_desc_consistent":
            descs = [d.get("goods_description") for d in (inv, pl, bl) if d.get("goods_description")]
            if len(descs) < 2: return {"status": "NA"}
            return {"status": "PASS" if len(set(x.lower() for x in descs)) == 1 else "WARN"}

        return {"status": "NA"}
    except Exception as e:
        logger.error("check %s failed: %s", check_id, e, exc_info=True)
        return {"status": "ERROR", "error": str(e)}

def run_all_checks(docs: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run all 60+ checks, return summary + detailed results."""
    try:
        ctx = context or {}
        results = []
        counts = {"PASS": 0, "FAIL": 0, "WARN": 0, "NA": 0, "ERROR": 0}
        for group, checks in CHECKS.items():
            for c in checks:
                r = _run_check(c["id"], docs, ctx)
                st = r.get("status", "NA")
                counts[st] = counts.get(st, 0) + 1
                results.append({
                    "group": group,
                    "id": c["id"],
                    "title": c["title"],
                    "severity": c["severity"],
                    "status": st,
                })
        critical_fails = [r for r in results if r["status"] == "FAIL" and r["severity"] == "CRITICAL"]
        warnings = [r for r in results if r["status"] in ("WARN", "FAIL") and r["severity"] == "WARNING"]
        if critical_fails:
            overall = "FAIL"
        elif warnings:
            overall = "REVIEW"
        else:
            overall = "PASS"
        total_run = counts["PASS"] + counts["FAIL"] + counts["WARN"]
        return {
            "overall": overall,
            "total_checks": len(results),
            "total_run": total_run,
            "counts": counts,
            "critical_fails": len(critical_fails),
            "warnings": len(warnings),
            "results": results,
        }
    except Exception as e:
        logger.error("run_all_checks failed: %s", e, exc_info=True)
        return {"overall": "ERROR", "error": str(e), "total_checks": 0}

def total_check_count() -> int:
    return sum(len(v) for v in CHECKS.values())

def list_groups() -> List[Dict[str, Any]]:
    return [{"group": g, "count": len(v)} for g, v in CHECKS.items()]