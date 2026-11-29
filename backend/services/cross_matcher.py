# File: backend/services/cross_matcher.py
# Purpose: Zero-Tolerance Fail-Safe Cross Matcher (Anchor Verified)
# Version: 10.0.0 (Enterprise Grade â€” 6 Flaws Patched)
# Author: Senior Enterprise Python Developer

import logging
import re
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from dateutil import parser as date_parser
from rapidfuzz import fuzz

logger = logging.getLogger(__name__)

CRITICAL_RULE_IDS = {"R01", "R02", "R04", "R05", "R06", "R08", "R10", "R12", "R19", "R20"}

# ============================================================
# DEFAULT CONFIG (External overrides supported via self.config)
# ============================================================
DEFAULT_CONFIG = {
    "fatf_blacklist": ["IR", "KP", "MM", "SY"],
    "gcc_countries": ["AE", "SA", "QA", "KW", "BH", "OM"],
    "sanctions_blacklist": ["BANNED COMPANY", "TERROR CORP", "SANCTIONED LTD"],
    "pep_titles": ["minister", "president", "sheikh", "senator", "ambassador"],
    "pep_threshold": 85,
    "sanctions_threshold": 85,
}

class OrbitCrossMatcher:
    """20-Rule Deterministic Compliance Engine (UCP 600 Aware)."""

    def __init__(self, extracted: Dict[str, Any], destination_country: str = "US", config: Optional[Dict] = None):
        self.extracted = extracted
        self.destination = (destination_country or "US").upper()
        self.config = config or DEFAULT_CONFIG

        self.inv = extracted.get("invoice", {})
        self.pl = extracted.get("packing_list", {})
        self.bl = extracted.get("bill_of_lading", {})

        self.errors: List[Dict[str, str]] = []
        self.checks: List[Dict[str, str]] = []
        self.risk_score = 0
        self.passed = 0
        self.warnings = 0
        self.failures = 0
        self.disabled_rule_ids = set()

    # ---------------- SAFE ACCESSORS ----------------
    def _get_val(self, doc: Dict, key: str) -> str:
        try:
            v = doc.get(key, {})
            val = v.get("value") if isinstance(v, dict) else v
            return str(val).strip() if val else ""
        except Exception:
            return ""

    def _parse_weight_to_kg(self, val: str) -> Optional[float]:
        """FLAW #1 FIX: Detects unit (LBS/KG/G/TON) and normalizes to KG."""
        if not val:
            return None
        try:
            s = str(val).lower().strip()
            clean = re.sub(r"[^\d.-]", "", s.replace(",", ""))
            if not clean:
                return None
            num = float(clean)
            if re.search(r"\blbs?\b|\bpounds?\b", s):
                return round(num * 0.45359237, 3)
            if re.search(r"\bkg\b|\bkilos?\b|\bkilograms?\b", s):
                return num
            if re.search(r"\btons?\b|\bmt\b", s):
                return round(num * 1000.0, 3)
            if re.search(r"\bgrams?\b|\bg\b", s) and "kg" not in s:
                return round(num / 1000.0, 3)
            return num  # assume KG by default
        except (ValueError, TypeError):
            return None


    def _extract_any_weight(self, doc: Dict) -> Optional[float]:
        if not isinstance(doc, dict): return None
        
        # 1. Direct Match (Agar value direct mojood ho)
        for k in ["gross_weight", "total_weight", "weight", "net_weight"]:
            obj = doc.get(k)
            if obj:
                val = str(obj.get("value", "") if isinstance(obj, dict) else obj).strip()
                if val and val.lower() not in ("", "none", "n/a", "null", "0"):
                    parsed = self._parse_weight_to_kg(val)
                    if parsed is not None: return parsed

        # 2. Deep Regex Search (Agar value khali ho, to 'source' text mein dhoondo)
        for k, v in doc.items():
            if isinstance(v, dict):
                # Concatenate source and value text
                src = str(v.get("source", "")) + " " + str(v.get("value", ""))
                
                # Dynamic Regex: Looks for 'weight' followed by numbers and ANY letters as unit
                # e.g., "weight 2000 kg", "weight: 500 lbs", "weight 10tons"
                match = re.search(r"(?i)weight[:\s]*([\d.,]+)\s*([a-zA-Z]*)", src)
                if match:
                    num = match.group(1)
                    unit = match.group(2) if match.group(2) else "kg" # fallback to kg if no unit
                    weight_str = f"{num} {unit}".strip()
                    print(f"[WEIGHT DEBUG] Found in source of '{k}': {weight_str}")
                    return self._parse_weight_to_kg(weight_str)
        return None

    def _get_val_multi(self, doc: Dict, keys: list) -> str:
        """Bulletproof: Checks multiple keys and returns the first non-empty value."""
        for k in keys:
            val = self._get_val(doc, k)
            if val: return val
        return ""

    def _parse_float(self, val: str) -> Optional[float]:
        if not val:
            return None
        try:
            clean = re.sub(r"[^\d.-]", "", str(val).replace(",", ""))
            return float(clean)
        except ValueError:
            return None

    def _parse_date(self, val: str) -> Optional[datetime]:
        """FLAW #4 FIX: Returns UTC-aware datetime."""
        if not val:
            return None
        try:
            dt = date_parser.parse(val, fuzzy=False)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            return None

    def _normalize_text(self, val: str) -> str:
        return val.lower().strip() if val else ""

    def _add_check(self, rule_id: str, status: str, message: str):
        self.checks.append({"rule_id": rule_id, "status": status, "message": message})
        if status == "CRITICAL_FAIL":
            self.failures += 1
            self.risk_score += 30
            self.errors.append({"type": status, "rule": rule_id, "message": message})
        elif status in ("WARNING", "INFO"):
            self.warnings += 1
            self.risk_score += 5
            self.errors.append({"type": status, "rule": rule_id, "message": message})
        elif status == "PASS":
            self.passed += 1


    def _run_rule(self, rule_name: str, method: callable, r_id: str):
        """Executes a rule unless disabled by user (CRITICAL rules cannot be disabled)."""
        if r_id.upper() in self.disabled_rule_ids or rule_name.upper() in self.disabled_rule_ids:
            if r_id.upper() in CRITICAL_RULE_IDS:
                logger.warning(f"CRITICAL Rule {r_id} ({rule_name}) cannot be disabled. Forcing execution.")
            else:
                logger.info(f"Rule {r_id} ({rule_name}) disabled by user. Skipping.")
                return
        
        try:
            method()
        except Exception as e:
            logger.error(f"Error in {rule_name}: {e}")
            self._add_check(rule_name, "WARNING", f"Rule execution failed: {e}")

    def run(self) -> Dict[str, Any]:
        try:
            self._run_rule("WEIGHT_MATCH", self._rule_1_weight_match, "R01")
            self._run_rule("DATE_HIERARCHY", self._rule_2_date_hierarchy, "R02")
            self._run_rule("PRESENTATION_PERIOD", self._rule_3_presentation_period, "R03")
            self._run_rule("SEAL_NUMBER", self._rule_4_seal_number, "R04")
            self._run_rule("FREIGHT_TERMS", self._rule_5_freight_terms, "R05")
            self._run_rule("TRANSSHIPMENT_TRAP", self._rule_6_transshipment_trap, "R06")
            self._run_rule("MATERIAL_TRAP", self._rule_7_material_trap, "R07")
            self._run_rule("HS_CODE_FORMAT", self._rule_8_hs_code_format, "R08")
            self._run_rule("SANCTIONS", self._rule_9_sanctions, "R09")
            self._run_rule("PEP_CHECK", self._rule_10_pep_check, "R10")
            self._run_rule("FATF_BLACKLIST", self._rule_11_fatf_country, "R11")
            self._run_rule("GCC_ARABIC", self._rule_12_gcc_arabic, "R12")
            self._run_rule("EU_VAT_FORMAT", self._rule_13_eu_vat, "R13")
            self._run_rule("EU_EORI_FORMAT", self._rule_14_eu_eori, "R14")
            self._run_rule("US_CURRENCY", self._rule_15_us_currency, "R15")
            self._run_rule("US_DE_MINIMIS", self._rule_16_us_de_minimis, "R16")
            self._run_rule("US_ISF", self._rule_17_us_isf, "R17")
            self._run_rule("CIF_INSURANCE", self._rule_18_cif_insurance, "R18")
            self._run_rule("DOC_TYPE_MISMATCH", self._rule_19_document_type_flag, "R19")
        except Exception as e:
            logger.error(f"Cross Matcher Engine Error: {str(e)}")
            self._add_check("SYSTEM_ERROR", "WARNING",
                            "Cross-matcher encountered a critical error. Manual review needed.")

        final_status = "PASS"
        if self.failures > 0:
            final_status = "CRITICAL_FAIL"
        elif self.warnings > 0:
            final_status = "WARNING"

        return {
            "status": final_status,
            "risk_score": min(100, self.risk_score),
            "executive_summary": {
                "passed": self.passed,
                "warnings": self.warnings,
                "failures": self.failures,
            },
            "errors": self.errors,
            "checks": self.checks,
        }

    # ============================================================
    # RULES 1-4
    # ============================================================
    def _rule_1_weight_match(self):
        # FLAW #1 FIXED: Unit-aware conversion (LBS -> KG, etc.)
        i_w = self._extract_any_weight(self.inv)
        p_w = self._extract_any_weight(self.pl)
        b_w = self._extract_any_weight(self.bl)

        weights = [w for w in (i_w, p_w, b_w) if w is not None]
        if len(weights) >= 2:
            max_w, min_w = max(weights), min(weights)
            if max_w > 0:
                diff = ((max_w - min_w) / max_w) * 100
                if diff > 1.0:
                    self._add_check("WEIGHT_MATCH", "CRITICAL_FAIL",
                        f"Weight mismatch (normalized to KG): Inv={i_w}kg, PL={p_w}kg, B/L={b_w}kg. "
                        f"Diff {round(diff, 2)}% exceeds 1% tolerance.")
                else:
                    self._add_check("WEIGHT_MATCH", "PASS",
                        f"Weights within 1% (Inv={i_w}kg, PL={p_w}kg, B/L={b_w}kg).")
        else:
            self._add_check("WEIGHT_MATCH", "WARNING",
                "Insufficient weight data across documents to cross-match.")

    def _rule_2_date_hierarchy(self):
        inv_raw = self._get_val_multi(self.inv, ["invoice_date", "date", "issue_date"])
        bl_raw = self._get_val_multi(self.bl, ["bl_date", "date", "shipped_on_board_date"])
        
        inv_date = self._parse_date(inv_raw)
        bl_date = self._parse_date(bl_raw)

        if inv_date and bl_date:
            if bl_date < inv_date:
                self._add_check("DATE_HIERARCHY", "CRITICAL_FAIL", "B/L date cannot be before Invoice date.")
            else:
                self._add_check("DATE_HIERARCHY", "PASS", "Date hierarchy is valid.")

    def _rule_3_presentation_period(self):
        # FLAW #4 FIXED: UTC-aware comparison
        bl_date = self._parse_date(self._get_val(self.bl, "bl_date"))
        if bl_date:
            now_utc = datetime.now(timezone.utc)
            if bl_date.tzinfo is None:
                bl_date = bl_date.replace(tzinfo=timezone.utc)
            days_diff = (now_utc - bl_date).days
            if days_diff < 0:
                self._add_check("PRESENTATION_PERIOD", "CRITICAL_FAIL",
                    f"Future B/L Date detected: {bl_date.date()}. This is physically impossible (tamper/fraud signal).")
            elif days_diff > 21:
                self._add_check("PRESENTATION_PERIOD", "WARNING",
                    f"B/L Date is {days_diff} days old (UTC). Exceeds UCP 600 21-day presentation period.")
            else:
                self._add_check("PRESENTATION_PERIOD", "PASS",
                    f"Within presentation period ({days_diff} days).")

    def _rule_4_seal_number(self):
        pl_seal = self._normalize_text(self._get_val(self.pl, "seal_number"))
        bl_seal = self._normalize_text(self._get_val(self.bl, "seal_number"))
        if pl_seal and bl_seal:
            if pl_seal != bl_seal:
                self._add_check("SEAL_NUMBER", "CRITICAL_FAIL",
                    f"Tamper Risk: Packing List Seal ({pl_seal}) != B/L Seal ({bl_seal}).")
            else:
                self._add_check("SEAL_NUMBER", "PASS", "Seal numbers match.")

    # ============================================================
    # RULES 5-9
    # ============================================================
    def _rule_5_freight_terms(self):
        incoterm = self._get_val_multi(self.inv, ["incoterms", "incoterm"]).upper()
        freight = self._get_val_multi(self.bl, ["freight_terms", "freight", "freight_payment"]).lower()

        if incoterm == "CIF" and "collect" in freight:
            self._add_check("FREIGHT_TERMS", "CRITICAL_FAIL", "Incoterm CIF requires Prepaid freight, but B/L shows Collect.")
        elif incoterm == "FOB" and "prepaid" in freight:
            self._add_check("FREIGHT_TERMS", "CRITICAL_FAIL", "Incoterm FOB requires Collect freight, but B/L shows Prepaid.")
        elif incoterm in ("CIF", "FOB"):
            self._add_check("FREIGHT_TERMS", "PASS", f"Incoterm {incoterm} matches freight terms.")

    def _rule_6_transshipment_trap(self):
        route = self._normalize_text(
            f"{self._get_val(self.bl, 'port_of_discharge')} {self._get_val(self.bl, 'vessel_name')}"
        )
        sanctioned_routes = ["iran", "north korea", "syria"]
        hit = False
        for sr in sanctioned_routes:
            if re.search(rf"\b{re.escape(sr)}\b", route):
                self._add_check("TRANSSHIPMENT_TRAP", "CRITICAL_FAIL",
                    f"Sanctions Violation: Route contains '{sr.title()}'.")
                hit = True
        if not hit:
            self._add_check("TRANSSHIPMENT_TRAP", "PASS", "No sanctioned transit route detected.")

    def _rule_7_material_trap(self):
        # FLAW #2 FIXED: Word boundaries with negative lookbehind for 'non-', 'non ', 'not '
        inv_desc = self._normalize_text(self._get_val(self.inv, "goods_description"))
        pl_desc = self._normalize_text(self._get_val(self.pl, "goods_description"))
        materials = ["cotton", "polyester", "silk", "wool", "leather", "nylon", "linen"]

        def find_material(text: str) -> Optional[str]:
            for m in materials:
                # Negative lookbehind blocks "non-cotton", "non cotton", "not cotton"
                pattern = rf"(?<!non-)(?<!non )(?<!not )\b{re.escape(m)}\b"
                if re.search(pattern, text):
                    return m
            return None

        inv_mat = find_material(inv_desc)
        pl_mat = find_material(pl_desc)
        if inv_mat and pl_mat and inv_mat != pl_mat:
            self._add_check("MATERIAL_TRAP", "CRITICAL_FAIL",
                f"Material mismatch: Invoice='{inv_mat}' vs Packing List='{pl_mat}'.")
        elif inv_mat or pl_mat:
            self._add_check("MATERIAL_TRAP", "PASS",
                f"Material consistently detected: {inv_mat or pl_mat}.")

    def _rule_8_hs_code_format(self):
        hs = self._get_val(self.inv, "hs_code")
        if hs:
            digits = re.sub(r"\D", "", hs)
            if len(digits) < 6:
                self._add_check("HS_CODE_FORMAT", "WARNING",
                    f"HS Code '{hs}' has only {len(digits)} digits. International minimum is 6.")
            else:
                self._add_check("HS_CODE_FORMAT", "PASS",
                    f"HS Code '{hs}' has valid format ({len(digits)} digits).")

    def _rule_9_sanctions(self):
        # FLAW #3 FIXED: RapidFuzz against configurable blacklist (threshold 85)
        blacklist = self.config.get("sanctions_blacklist", [])
        threshold = int(self.config.get("sanctions_threshold", 85))
        targets = {
            "buyer": self._get_val(self.inv, "buyer_name"),
            "seller": self._get_val(self.inv, "seller_name"),
            "consignee": self._get_val(self.bl, "consignee"),
            "shipper": self._get_val(self.bl, "shipper_name"),
        }
        hit = False
        for role, name in targets.items():
            if not name:
                continue
            for banned in blacklist:
                score = fuzz.token_sort_ratio(name.upper(), banned.upper())
                if score >= threshold:
                    self._add_check("SANCTIONS", "CRITICAL_FAIL",
                        f"Sanctions Match ({round(score,1)}%): {role.title()} '{name}' ~ '{banned}'.")
                    hit = True
                    break
            if hit:
                break
        if not hit:
            self._add_check("SANCTIONS", "PASS",
                "No sanctions match against configured blacklist.")

    # ============================================================
    # RULES 10-19
    # ============================================================
    def _rule_10_pep_check(self):
        names = [
            self._normalize_text(self._get_val(self.inv, "seller_name")),
            self._normalize_text(self._get_val(self.inv, "buyer_name")),
            self._normalize_text(self._get_val(self.bl, "shipper_name")),
        ]
        pep_titles = self.config.get("pep_titles", ["minister", "president"])
        for name in names:
            if not name:
                continue
            for title in pep_titles:
                if re.search(rf"\b{re.escape(title)}\b", name):
                    self._add_check("PEP_CHECK", "WARNING",
                        f"PEP Match: '{name}' contains title '{title}'. Enhanced Due Diligence required.")
                    return
        self._add_check("PEP_CHECK", "PASS", "No PEP indicators found.")

    def _rule_11_fatf_country(self):
        # FLAW #5 FIXED: Loaded from self.config
        fatf = set(self.config.get("fatf_blacklist", []))
        if self.destination in fatf:
            self._add_check("FATF_BLACKLIST", "CRITICAL_FAIL",
                f"FATF Blacklist: Destination '{self.destination}' is high-risk. Transaction blocked.")
        else:
            self._add_check("FATF_BLACKLIST", "PASS",
                f"Destination '{self.destination}' not on FATF blacklist.")

    def _rule_12_gcc_arabic(self):
        # FLAW #5 FIXED: Loaded from self.config
        gcc = set(self.config.get("gcc_countries", []))
        if self.destination in gcc:
            arabic = self._get_val(self.inv, "arabic_description")
            if not arabic or not re.search(r"[\u0600-\u06FF]", arabic):
                self._add_check("GCC_ARABIC", "WARNING",
                    "GCC Rule: Arabic description is mandatory for this destination.")
            else:
                self._add_check("GCC_ARABIC", "PASS", "Arabic description present.")

    def _rule_13_eu_vat(self):
        vat = self._get_val(self.inv, "vat_number")
        if vat:
            if not re.match(r"^[A-Z]{2}[0-9]{9}$", vat.upper()):
                self._add_check("EU_VAT_FORMAT", "WARNING",
                    f"Invalid EU VAT format: '{vat}'. Expected 2 letters + 9 digits.")
            else:
                self._add_check("EU_VAT_FORMAT", "PASS", "EU VAT format valid.")

    def _rule_14_eu_eori(self):
        eori = self._get_val(self.inv, "eori")
        if eori:
            if len(eori.strip()) != 15:
                self._add_check("EU_EORI_FORMAT", "WARNING",
                    f"Invalid EU EORI: '{eori}'. Must be exactly 15 characters.")
            else:
                self._add_check("EU_EORI_FORMAT", "PASS", "EU EORI format valid.")

    def _rule_15_us_currency(self):
        if self.destination == "US":
            currency = self._normalize_text(self._get_val(self.inv, "currency")).upper()
            if currency and currency != "USD":
                self._add_check("US_CURRENCY", "CRITICAL_FAIL",
                    f"US Customs requires USD for valuation. Found: {currency}.")
            else:
                self._add_check("US_CURRENCY", "PASS", "Currency compliant for US.")

    def _rule_16_us_de_minimis(self):
        if self.destination == "US":
            val = self._parse_float(self._get_val(self.inv, "total_amount"))
            if val is not None and val < 800.0:
                self._add_check("US_DE_MINIMIS", "INFO",
                    f"De Minimis: ${val} is under $800. Duty-free clearance may apply.")

    def _rule_17_us_isf(self):
        if self.destination == "US":
            isf = self._get_val(self.inv, "isf_reference")
            if not isf:
                self._add_check("US_ISF", "WARNING",
                    "US ISF Reference missing. CBP requires ISF (10+2) filing 24h prior to loading.")
            else:
                self._add_check("US_ISF", "PASS", "US ISF reference present.")

    def _rule_18_cif_insurance(self):
        incoterm = self._normalize_text(self._get_val(self.inv, "incoterms")).upper()
        insurance = self._parse_float(self._get_val(self.inv, "insurance_amount"))
        if incoterm == "CIF":
            if insurance is None or insurance <= 0:
                self._add_check("CIF_INSURANCE", "CRITICAL_FAIL",
                    "Incoterm CIF requires Insurance Amount. Missing or zero.")
            else:
                self._add_check("CIF_INSURANCE", "PASS", "CIF insurance present.")

    def _rule_19_document_type_flag(self):
        is_mismatch = self._get_val(self.inv, "doc_type_mismatch").lower() == "true"
        if is_mismatch:
            self._add_check("DOC_TYPE_MISMATCH", "WARNING",
                "AI flagged potential document type mismatch (e.g., Invoice uploaded as B/L).")
        else:
            self._add_check("DOC_TYPE_MISMATCH", "PASS", "Document types look correct.")

    # ============================================================
    # RULES 10-19
    # ============================================================
    def _rule_10_pep_check(self):
        names = [
            self._normalize_text(self._get_val(self.inv, "seller_name")),
            self._normalize_text(self._get_val(self.inv, "buyer_name")),
            self._normalize_text(self._get_val(self.bl, "shipper_name")),
        ]
        pep_titles = self.config.get("pep_titles", ["minister", "president"])
        for name in names:
            if not name:
                continue
            for title in pep_titles:
                if re.search(rf"\b{re.escape(title)}\b", name):
                    self._add_check("PEP_CHECK", "WARNING",
                        f"PEP Match: '{name}' contains title '{title}'. Enhanced Due Diligence required.")
                    return
        self._add_check("PEP_CHECK", "PASS", "No PEP indicators found.")

    def _rule_11_fatf_country(self):
        # FLAW #5 FIXED: Loaded from self.config
        fatf = set(self.config.get("fatf_blacklist", []))
        if self.destination in fatf:
            self._add_check("FATF_BLACKLIST", "CRITICAL_FAIL",
                f"FATF Blacklist: Destination '{self.destination}' is high-risk. Transaction blocked.")
        else:
            self._add_check("FATF_BLACKLIST", "PASS",
                f"Destination '{self.destination}' not on FATF blacklist.")

    def _rule_12_gcc_arabic(self):
        # FLAW #5 FIXED: Loaded from self.config
        gcc = set(self.config.get("gcc_countries", []))
        if self.destination in gcc:
            arabic = self._get_val(self.inv, "arabic_description")
            if not arabic or not re.search(r"[\u0600-\u06FF]", arabic):
                self._add_check("GCC_ARABIC", "WARNING",
                    "GCC Rule: Arabic description is mandatory for this destination.")
            else:
                self._add_check("GCC_ARABIC", "PASS", "Arabic description present.")

    def _rule_13_eu_vat(self):
        vat = self._get_val(self.inv, "vat_number")
        if vat:
            if not re.match(r"^[A-Z]{2}[0-9]{9}$", vat.upper()):
                self._add_check("EU_VAT_FORMAT", "WARNING",
                    f"Invalid EU VAT format: '{vat}'. Expected 2 letters + 9 digits.")
            else:
                self._add_check("EU_VAT_FORMAT", "PASS", "EU VAT format valid.")

    def _rule_14_eu_eori(self):
        eori = self._get_val(self.inv, "eori")
        if eori:
            if len(eori.strip()) != 15:
                self._add_check("EU_EORI_FORMAT", "WARNING",
                    f"Invalid EU EORI: '{eori}'. Must be exactly 15 characters.")
            else:
                self._add_check("EU_EORI_FORMAT", "PASS", "EU EORI format valid.")

    def _rule_15_us_currency(self):
        if self.destination == "US":
            currency = self._normalize_text(self._get_val(self.inv, "currency")).upper()
            if currency and currency != "USD":
                self._add_check("US_CURRENCY", "WARNING",
                    f"US Customs requires USD for valuation. Found: {currency}.")
            else:
                self._add_check("US_CURRENCY", "PASS", "Currency compliant for US.")

    def _rule_16_us_de_minimis(self):
        if self.destination == "US":
            val = self._parse_float(self._get_val(self.inv, "total_amount"))
            if val is not None and val < 800.0:
                self._add_check("US_DE_MINIMIS", "INFO",
                    f"De Minimis: ${val} is under $800. Duty-free clearance may apply.")

    def _rule_17_us_isf(self):
        if self.destination == "US":
            isf = self._get_val(self.inv, "isf_reference")
            if not isf:
                self._add_check("US_ISF", "WARNING",
                    "US ISF Reference missing. CBP requires ISF (10+2) filing 24h prior to loading.")
            else:
                self._add_check("US_ISF", "PASS", "US ISF reference present.")

    def _rule_18_cif_insurance(self):
        incoterm = self._normalize_text(self._get_val(self.inv, "incoterms")).upper()
        insurance = self._parse_float(self._get_val(self.inv, "insurance_amount"))
        if incoterm == "CIF":
            if insurance is None or insurance <= 0:
                self._add_check("CIF_INSURANCE", "CRITICAL_FAIL",
                    "Incoterm CIF requires Insurance Amount. Missing or zero.")
            else:
                self._add_check("CIF_INSURANCE", "PASS", "CIF insurance present.")

    def _rule_19_document_type_flag(self):
        is_mismatch = self._get_val(self.inv, "doc_type_mismatch").lower() == "true"
        if is_mismatch:
            self._add_check("DOC_TYPE_MISMATCH", "WARNING",
                "AI flagged potential document type mismatch (e.g., Invoice uploaded as B/L).")
        else:
            self._add_check("DOC_TYPE_MISMATCH", "PASS", "Document types look correct.")


def run_cross_match(extracted: Dict[str, Any], full_text: str = "", destination_country: str = "US", config: Optional[Dict] = None) -> Dict[str, Any]:
    """Public entry point used by combined_analysis_service.py."""
    engine = OrbitCrossMatcher(extracted, destination_country, config)
    return engine.run()


# ============================================================
# SELF-TEST BLOCK (FLAW #6 FIXED: 2 Intentional Errors)
# ============================================================
if __name__ == "__main__":
    import json

    mock_data = {
        "invoice": {
            "invoice_date": {"value": "2026-10-25"},
            "gross_weight": {"value": "500 kg"},
            "seller_name": {"value": "Acme Exports Pvt Ltd"},
            "buyer_name": {"value": "BANNED COMPANY"},
            "currency": {"value": "USD"},
            "total_amount": {"value": "5000"},
            "incoterms": {"value": "CIF"},
            "insurance_amount": {"value": "150"},
            "goods_description": {"value": "Cotton Bed Sheets"},
            "hs_code": {"value": "63022100"},
            "isf_reference": {"value": "ISF-12345"},
        },
        "packing_list": {
            "gross_weight": {"value": "500 LBS"},
            "seal_number": {"value": "SEAL123"},
            "goods_description": {"value": "Cotton Bed Sheets"},
        },
        "bill_of_lading": {
            "bl_date": {"value": "2026-10-15"},
            "gross_weight": {"value": "500 kg"},
            "seal_number": {"value": "SEAL123"},
            "freight_terms": {"value": "Prepaid"},
            "consignee": {"value": "Acme Imports"},
            "port_of_discharge": {"value": "Shanghai"},
        },
    }

    print("\n" + "=" * 62)
    print("  ORBIT AI  â€”  CROSS MATCHER SELF-TEST (v10.0.0)")
    print("=" * 62)
    print("  Expected Errors:")
    print("    1) DATE_HIERARCHY  -> B/L (2026-10-15) < Invoice (2026-10-25)")
    print("    2) WEIGHT_MATCH    -> 500 kg vs 500 LBS (226.8 kg) diff > 1%")
    print("    Bonus) SANCTIONS   -> Buyer = 'BANNED COMPANY' (RapidFuzz 100%)")
    print("=" * 62 + "\n")

    result = run_cross_match(mock_data, destination_country="US")
    print(json.dumps(result, indent=4, default=str))

    print("=" * 62)
    print(f"  FINAL STATUS : {result['status']}")
    print(f"  RISK SCORE   : {result['risk_score']}/100")
    print(f"  SUMMARY      : Passed={result['executive_summary']['passed']} | "
          f"Warnings={result['executive_summary']['warnings']} | "
          f"Failures={result['executive_summary']['failures']}")
    print("=" * 62 + "\n")
