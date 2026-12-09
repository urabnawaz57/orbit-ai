import os
import re
import json
import logging
import concurrent.futures
from typing import Dict, Any, List, Tuple
from dateutil import parser as date_parser

logger = logging.getLogger(__name__)

_ai_router = None
try:
    from services import api_router as _ai_router
except ImportError:
    try:
        from . import api_router as _ai_router
    except ImportError:
        pass

CRITICAL_FIELDS = ["total_amount", "gross_weight", "buyer_name", "seller_name"]
NUMBER_FIELDS = {"total_amount", "gross_weight", "net_weight", "quantity",
                 "number_of_packages", "insurance_amount"}
DATE_FIELDS = {"invoice_date", "bl_date"}

PATTERNS = {
    "invoice_number": [r"(?i)(?:Invoice|Inv|Facture|Factura)(?:\s*(?:No|Number|#).?)?[\s:.-#]+((?!INVOICE)[A-Z0-9][A-Z0-9-/]{2,24})\b"],
    # PL par invoice reference
    "pl_invoice_number": [r"(?i)(?:Invoice|Inv)(?:\s*(?:No|Number|#|Ref).?)?[\s:.-#]+((?!INVOICE)[A-Z0-9][A-Z0-9-/]{2,24})\b"],
    # FIXED: B/L ke andar Invoice Ref
    "bl_invoice_ref": [r"(?i)(?:Commercial\s+Invoice\s+Ref|Invoice\s+Ref)[\s:.-#]*(INV-[A-Z0-9-]+)\b"],
    "bl_invoice_number": [r"(?i)(?:Commercial\s+Invoice\s+Ref|Invoice\s+Ref|Invoice\s+No)[\s:.-#]*(INV-[A-Z0-9-]+)\b"],
    "bl_number": [r"(?i)(?:B/L|Bill\s+of\s+Lading)(?:\s*(?:No|Number|#).?)?[\s:.-#]+((?!BILL)[A-Z0-9][A-Z0-9-/]{5,25})\b"],
    "po_number": [r"(?i)(?:P.?O.?|Purchase\s+Order)(?:\s*(?:No|Number).?)?[\s:.-#]+((?!ORDER)[A-Z0-9][A-Z0-9-/]{3,20})\b"],
    "invoice_date": [r"(?i)(?:Invoice\s+Date|Date)[\s:.-]*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})\b"],
    "bl_date": [r"(?i)(?:B/L\s+Date|Shipped\s+on\s+Board|Date)[\s:.-]*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})\b"],
    # FIXED: GE label "Seller/Shipper Name and Address:" + next-line value
    "seller_name": [
        r"(?i)(?:Shipper|Seller|Exporter|Supplier)(?:\s*/\s*(?:Shipper|Seller))?(?:\s+(?:Name\s*(?:and|&)\s*Address|Name))?\s*[:#]?\s*\n?\s*([A-Za-z0-9][A-Za-z0-9\s&.,'()-]{2,60})(?=\n|$)",
        r"(?i)(?:Shipper|Seller|Exporter)[\s:.-]+(?:Name:?[\s]+)?([A-Za-z0-9][A-Za-z0-9\s&.,'()-]{2,60})(?=\n|$)"
    ],
    # FIXED: Ship To / Sold To = consignee (GE + Pfizer labels) + next-line value
    "buyer_name": [
        r"(?i)(?:Consignee|Buyer|Importer|Ship\s+To|Sold\s+To)(?:\s+(?:Party|Name\s*(?:and|&)\s*Address|Name))?\s*[:#]?\s*\n?\s*([A-Za-z0-9][A-Za-z0-9\s&.,'()-]{2,60})(?=\n|$)",
        r"(?i)(?:Consignee|Buyer|Importer)[\s:.-]+(?:Name:?[\s]+)?([A-Za-z0-9][A-Za-z0-9\s&.,'()-]{2,60})(?=\n|$)"
    ],
    "consignee": [r"(?i)(?:Consignee|Ship\s+To)(?:\s+(?:Party|Name\s*(?:and|&)\s*Address))?\s*[:#]?\s*\n?\s*([A-Za-z0-9][A-Za-z0-9\s&.,'()-]{2,60})(?=\n|$)"],
    "shipper_name": [r"(?i)(?:Shipper|Seller/Shipper|Exporter)(?:\s+(?:Name\s*(?:and|&)\s*Address))?\s*[:#]?\s*\n?\s*([A-Za-z0-9][A-Za-z0-9\s&.,'()-]{2,60})(?=\n|$)"],
    # FIXED: Total Amount ab "Total Value: USD 19,955.00" bhi pakray ga
    "total_amount": [
        r"(?i)(?:Total\s+Value|Total\s+Amount|Total|Grand\s+Total)[\s:.-]*(?:USD|EUR|GBP|AED|SAR|PKR)?[\s$€£]*([\d,]+(?:\.\d{1,2})?)\b",
        r"(?i)Total\s+Invoice\s+Value\s*(?:USD|EUR|GBP)?[\s$€£]*([\d,]+(?:\.\d{1,2})?)"
    ],
    # FIXED: "Total Gross Weight(KG):" paren format
    "gross_weight": [r"(?i)(?:Total\s+Gross\s+Weight|Gross\s+Weight|Gross\s+Wt\.?)(?:\s*\((?:KG|KGS)\))?\s*[:#]?\s*([\d,]+(?:\.\d{1,3})?)\s*(?:KGS|KG)?\b"],
    # FIXED: "Total Net Weight(KG):" paren format
    "net_weight": [r"(?i)(?:Total\s+Net\s+Weight|Net\s+Weight|Net\s+Wt\.?|N\.W\.)(?:\s*\((?:KG|KGS)\))?\s*[:#]?\s*([\d,]+(?:\.\d{1,3})?)\s*(?:KGS|KG)?\b"],
    # FIXED: Foreign Port of Export = POL
    "port_of_loading": [
        r"(?i)(?:Foreign\s+Port\s+of\s+Export|Port\s+of\s+Export|Port\s+of\s+Loading|Port\s+of\s+Shipment|Loading\s+Port|POL)[\s:.-]+([A-Za-z][A-Za-z\s,.-]{2,40})(?=\n|$)"
    ],
    # FIXED: Port of Entry = POD
    "port_of_discharge": [
        r"(?i)(?:Port\s+of\s+Entry|Port\s+of\s+Discharge|Port\s+of\s+Destination|Discharge\s+Port|Unloading\s+Port|POD)[\s:.-]+([A-Za-z][A-Za-z\s,.-]{2,40})(?=\n|$)"
    ],
    # FIXED: vessel name "/" se pehle kat-ta hai
    "vessel_name": [
        r"(?i)(?:Vessel\s*(?:Name)?\s*/\s*Voy(?:age)?\.?\s*(?:No\.?|Number)?|Vessel\s*(?:Name)?|Carrier\s+Vessel)\s*[:#]?\s*([A-Za-z][A-Za-z0-9 .\-]{2,40}?)(?=\s*/|\n|$)"
    ],
    # FIXED: voyage alag (026E / 099W)
    "voyage_number": [
        r"(?i)Voy(?:age)?\.?\s*(?:No\.?|Number)?\s*[:#]?\s*([0-9]{2,4}[A-Z]?)\b",
        r"/\s*(\d{3,4}[A-Z])\b"
    ],
    "incoterms": [
        r"(?i)Incoterms\s*(?:Rule\s*(?:and\s+Place)?)?\s*[:#]?\s*\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b",
        r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b"
    ],
    "country_of_origin": [r"(?i)(?:Country\s+of\s+Origin|Made\s+In(?:\s*\([^)]*\))?)\s*[:#]?\s*([A-Za-z][A-Za-z\s]{2,40})(?=\n|$)"],
    "container_number": [r"\b([A-Z]{4}\d{7})\b"],
    # FIXED: seal - container token skip hota hai loop mein
    "seal_number": [r"(?i)Seal\s*(?:No\.?|Number|Num|#)?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-]{3,20})\b"],
    "freight_terms": [
        r"(?i)(?:Freight\s*(?:Terms)?|Freight\s*&?\s*Charges?)\s*[:#]?\s*(PREPAID|COLLECT)\b",
        r"\bFREIGHT\s+(PREPAID|COLLECT)\b"
    ],
    "notify_party": [r"(?i)Notify\s+Party\s*[:#]?\s*\n?\s*([A-Za-z0-9][A-Za-z0-9\s&.,'()-]{3,80})(?=\n|$)"],
    "mark_and_numbers": [r"(?i)(?:Shipping\s+)?Marks?\s*(?:&|And)?\s*(?:Numbers?|Nos?\.?)?\s*[:#]?\s*([A-Z0-9][A-Z0-9 /\-.]{3,80})"],
    "number_of_packages": [
        r"(?i)(?:Total\s+(?:Outer\s+)?(?:Packages|Cartons|Ctns|Boxes)|No\.?\s*of\s+Packages|Total\s+Packages)\s*[:#]?\s*(\d[\d,]{0,6})",
        r"(?i)(\d[\d,]{0,6})\s*(?:Cartons|Ctns|Packages|Pkgs|Boxes|Cases)\b"
    ],
    "hs_code": [r"(?i)(?:HS\s+(?:Tariff\s+)?Code|HTS\s+Code|Tariff\s+Code|HS\s+Code)\s*[:#]?\s*(\d{4}\.\d{2}(?:\.\d{2,6})?|\d{6,10})"],
    "currency": [r"(?i)Currency\s*[:#]?\s*(USD|EUR|GBP|AED|SAR|PKR|JPY|CNY|CHF|CAD|AUD)\b"],
    "goods_description": [r"(?i)(?:Description\s+of\s+(?:Goods|Merchandise)|Cargo\s+Description|Commodity|Description)\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\s,.\-()]{5,120})(?=\n|$)"],
    "payment_terms": [r"(?i)(?:Terms\s+of\s+Payment|Payment\s+Terms|Terms)\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\s,.\-]{2,40})(?=\n|$)"],
    "vat_number": [r"(?i)(?:VAT|Tax\s+ID|Exporter\s+ID)\s*(?:No\.?|Number|#)?\s*[:#]?\s*([A-Z]{0,2}[A-Z0-9]{6,15})\b"],
    "eori": [r"(?i)\bEORI\s*(?:No\.?|Number)?\s*[:#]?\s*([A-Z]{2}[A-Z0-9]{13})\b"],
    "eccn": [r"(?i)\bECCN\s*[:#]?\s*([0-9][A-Z][0-9A-Z]{2,5})\b"],
    "lc_number": [r"(?i)(?:L/C|Letter\s+of\s+Credit|LC)\s*(?:No\.?|Number)?\s*[:#]?\s*([A-Z0-9\-/]{4,20})\b"],
    "bank_name": [r"(?i)(?:Bank|Beneficiary\s+Bank|Remit\s+To)\s*[:#]?\s*([A-Za-z][A-Za-z\s&.,'-]{3,60})(?=\n|$)"],
    "insurance_amount": [r"(?i)(?:Insurance\s+(?:Amount|Value)|Insured\s+Amount)\s*[:#]?\s*([\d,]+(?:\.\d{1,2})?)"],
    "isf_reference": [r"(?i)(?:ISF|Importer\s+Security\s+Filing)\s*(?:Ref|No\.?|Number)?\s*[:#]?\s*([A-Z0-9\-/]{4,20})\b"],
    "packaging_type": [r"(?i)(?:Packaging|Package\s+Type|Packed\s+In)\s*[:#]?\s*([A-Za-z][A-Za-z\s]{2,30})(?=\n|$)"],
    "place_of_delivery": [r"(?i)(?:Place\s+of\s+Delivery|Final\s+Destination|Delivery\s+Site)\s*[:#]?\s*([A-Za-z][A-Za-z\s,.-]{2,40})(?=\n|$)"],
    "quantity": [r"(?i)(?:Total\s+(?:Qty|Quantity)|Quantity|Qty)\s*[:#]?\s*(\d[\d,]{0,9})"],
    "arabic_description": [r"([\u0600-\u06FF][\u0600-\u06FF\s]{3,120})"]
}

def clean_number(val: Any) -> str:
    if val is None: return ""
    s = str(val).strip().replace(",", "").replace(" ", "")
    s = re.sub(r"[^\d.-]", "", s)
    return s

def clean_value(field: str, val: Any) -> str:
    if val is None: return ""
    s = str(val).strip().strip(".,;:")
    if field in NUMBER_FIELDS: return clean_number(s)
    if field in DATE_FIELDS:
        try: return date_parser.parse(s, fuzzy=False).strftime("%Y-%m-%d")
        except Exception: return s
    return s

def extract_fields(text: str, use_llm: bool = True) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if not text or not isinstance(text, str): return out
    for field, patterns in PATTERNS.items():
        for pat in patterns:
            try:
                m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
                if not m: continue
                raw_val = m.group(1) if m.lastindex else m.group(0)
                val = clean_value(field, raw_val)
                if not val: continue
                # Seal ke andar container token (ISO 6346) skip karo
                if field == "seal_number" and re.fullmatch(r"[A-Z]{4}\d{7}", val.upper().replace("-", "")):
                    continue
                # BL Invoice Ref ko invoice_number maan lein agar invoice number missing ho
                if field == "bl_invoice_ref":
                    out["bl_invoice_number"] = {"value": val, "source": "BL Reference", "confidence": 0.95}
                    if "invoice_number" not in out or not out["invoice_number"].get("value"):
                        out["invoice_number"] = {"value": val, "source": "BL Reference", "confidence": 0.95}
                    continue
                out[field] = {"value": val, "source": text[max(0, m.start()-30):m.end()+30].replace("\n", " "), "confidence": 0.95}
                break
            except Exception:
                continue
    for f in CRITICAL_FIELDS:
        if f not in out: out[f] = {"value": "MISSING", "source": "", "confidence": 0.0}
    return out