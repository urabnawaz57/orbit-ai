"""FalcTrust — extraction_contracts.py (v1: SINGLE SOURCE OF VOCABULARY).
One job only: shared constants, canonical field names, type gates, confidence
bands, junk/fragment/pointer vocabularies and pure predicates + ISO 6346.
No I/O, no orchestration, no regex field extraction here.
Imported by: text_normalizer, field_extractors, extraction_pipeline,
(and re-exported by extraction_pipeline for legacy callers).
"""
from __future__ import annotations
import re
from typing import Any, Dict, List, Tuple

# ---- confidence bands (UNCHANGED semantics) ----
_DIGITAL_CONF = 0.97
_OCR_MAX = 0.96
_OCR_UNKNOWN_CONF = 0.70
_REVIEW_BELOW = 0.85
_HUMAN_BELOW = 0.70
_DROP_BELOW = 0.30

# ---- Textract query contract (adapter imports via pipeline re-export) ----
QUERIES_FEATURE_TYPES: List[str] = ["TABLES", "QUERIES"]
TEXTRACT_QUERIES: Dict[str, List[Tuple[str, str]]] = {
    "INVOICE": [("buyer_name", "What is the buyer or applicant name?"),
                ("seller_name", "What is the seller or shipper name?"),
                ("invoice_number", "What is the invoice number?"),
                ("invoice_date", "What is the invoice date?"),
                ("port_of_loading", "What is the port of loading?"),
                ("port_of_discharge", "What is the port of discharge?"),
                ("total_amount", "What is the total amount and currency?"),
                ("incoterms", "What are the incoterms?"),
                ("marks_and_numbers", "What are the marks and numbers?"),
                ("hs_code", "What is the HS code?"),
                ("gross_weight", "What is the total gross weight?"),
                ("net_weight", "What is the total net weight?"),
                ("number_of_packages", "What is the total number of packages?"),
                ("cbm", "What is the total CBM or measurement?"),
                ("goods_description", "What is the description of goods?")],
    "PACKING_LIST": [("net_weight", "What is the total net weight?"),
                     ("gross_weight", "What is the total gross weight?"),
                     ("cbm", "What is the total CBM or measurement?"),
                     ("number_of_packages", "What is the total number of packages or cartons?"),
                     ("marks_and_numbers", "What are the marks and numbers?"),
                     ("seller_name", "What is the seller or exporter name?"),
                     ("port_of_loading", "What is the port of loading?"),
                     ("container_number", "What is the container number?"),
                     ("seal_number", "What is the seal number?")],
    "BILL_OF_LADING": [("bl_number", "What is the B/L number?"),
                       ("shipper", "Who is the shipper?"),
                       ("consignee", "Who is the consignee?"),
                       ("notify_party", "Who is the notify party?"),
                       ("port_of_loading", "What is the port of loading?"),
                       ("port_of_discharge", "What is the port of discharge?"),
                       ("vessel_name", "What is the vessel and voyage?"),
                       ("container_number", "What is the container number?"),
                       ("seal_number", "What is the seal number?"),
                       ("gross_weight", "What is the gross weight?"),
                       ("cbm", "What is the measurement or CBM?"),
                       ("bl_date", "What is the shipped on board date?"),
                       ("freight_terms", "What are the freight terms?"),
                       ("number_of_originals", "How many originals were issued?")],
    "LETTER_OF_CREDIT": [("lc_number", "What is the credit number in field 20?"),
                         ("lc_date", "What is the date of issue in field 31C?"),
                         ("expiry_date", "What is the date and place of expiry in field 31D?"),
                         ("lc_amount", "What is the currency and amount in field 32B?"),
                         ("goods_description", "What is the description of goods in field 45A?"),
                         ("applicant", "Who is the applicant in field 50?"),
                         ("beneficiary", "Who is the beneficiary in field 59?"),
                         ("partial_shipment", "Are partial shipments allowed in field 43P?"),
                         ("transshipment", "Is transhipment allowed in field 43T?")],
    "AIR_WAYBILL": [("awb_number", "What is the air waybill number?"),
                    ("shipper_name", "Who is the shipper or consignor?"),
                    ("consignee", "Who is the consignee?"),
                    ("airport_of_departure", "What is the airport of departure?"),
                    ("airport_of_destination", "What is the airport of destination?"),
                    ("gross_weight", "What is the gross weight?"),
                    ("flight_number", "What is the flight number?")],
}

_HEADER_JUNK = {
    "exporter", "shipper", "shipper exporter", "shipper / exporter", "consignee",
    "consignee (or order)", "or order", "(or order)", "notify party",
    "notify party / address", "reference", "reference / l/c no", "voyage",
    "vessel", "vessel / voyage", "vessel voyage", "and packages",
    "description of goods and packages", "description of goods", "goods description",
    "packing list no", "packing details", "banking details", "total amount",
    "total packages", "total gross weight", "total net weight", "total measurement",
    "invoice details", "trade terms & payment", "trade terms and payment",
    "marks & numbers", "marks and numbers", "marks & nos", "marks& nos", "hs code",
    "qty", "quantity", "unit price", "date", "invoice no", "invoice date",
    "l/c no", "lc no", "l/c date", "issuing bank", "payment terms",
    "country of origin", "country of destination", "pol", "pod",
    "port of loading", "port of discharge", "beneficiary", "applicant",
    "applicant / buyer", "to applicant buyer", "to (applicant / buyer)", "buyer",
    "model", "serial nos", "voltage", "packed in", "made in", "container no",
    "seal no", "marks", "pages", "page", "gross weight", "gross weight (kgs)",
    "net weight", "net weight (kgs)", "measurement", "measurement (cbm)",
    "volume (cbm)", "dimensions (cm)", "dimensions", "unit", "units", "total",
    "subtotal", "total invoice", "place of receipt", "place of delivery",
    "final destination", "number of originals", "freight & charges",
    "container no / seal no / marks", "credit number", "date of issue",
    "date and place of expiry", "period for presentation", "currency code, amount",
    "documents required", "box nos", "packages", "pieces",
}
_PARTY_VOYAGE_JUNK = {"EXPORTER", "SHIPPER", "CONSIGNEE", "REFERENCE", "VOYAGE", "MAERSK", "MV"}
_JUNK_RE = re.compile(r"^(n/?a|na|null|none|unknown|nil|-+|\.+)$", re.I)
_NUM_WORD = {"ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5", "SIX": "6"}
_CLAUSE_RE = re.compile(
    r"\b(must|shall|should|not\s+later\s+than|not\s+after|latest|within|stipulated|"
    r"required|requirement|clause|presentation\s+period|expir\w*|subject\s+to|"
    r"allowed|prohibited|per\s+ucp)\b", re.I)
_CLAUSE_GUARDED = {"bl_date", "invoice_date", "packing_date", "invoice_number",
                   "lc_date", "expiry_date", "presentation_date", "lc_number"}
_HEADER_FRAGMENTS = frozenset({
    "TO THE ORDER", "TO ORDER", "TO THE ORDER OF", "TO ORDER OF", "OR ORDER",
    "(OR ORDER)", "CONSIGNEE (OR ORDER)", "SHIPPER", "EXPORTER", "SHIPPER EXPORTER",
    "SHIPPER / EXPORTER", "APPLICANT", "APPLICANT / BUYER", "BUYER", "IMPORTER",
    "/ BUYER)", "BUYER)", "APPLICANT / BUYER)",
})
_POINTER_PHRASES = frozenset({
    "SAME AS CONSIGNEE", "AS PER CONSIGNEE", "SEE CONSIGNEE", "SAME AS ABOVE",
    "SAME AS NOTIFY PARTY", "AS PER NOTIFY PARTY", "SEE NOTIFY PARTY",
    "SAME AS SHIPPER", "AS PER SHIPPER", "SEE SHIPPER",
})
_TO_ORDER_PREFIX = ("TO THE ORDER OF", "TO ORDER OF")
_PARTY_FIELDS = frozenset({"seller_name", "shipper_name", "shipper", "buyer_name",
                           "consignee", "notify_party", "applicant", "beneficiary"})
_CARRIER_RE = re.compile(r"(?i)\b(?:MAERSK|LINE|SHIPPING|CARRIER|AGENT)\b")
_COMPANY_SUFFIX_RE = re.compile(
    r"(?im)^[ \t]*([A-Z][A-Z0-9 .,&'\-]{2,80}?"
    r"(?:CO\.?,?\s*LTD\.?|INC\.?|LLC|GMBH|B\.V\.|PLC))[ \t]*$")
_MARKS_BAD_RE = re.compile(
    r"(?i)\b(?:vessel|voyage|container|seal|gross\s+weight|net\s+weight|measurement|"
    r"hs\s+code|description|qty|quantity|unit\s+price|total|marks?|numbers?)\b")
_DESC_BAD_RE = re.compile(
    r"(?i)(?:\bhs\s+code\b|\bdescription\s+of\s+goods\b|\bqty\b|\bquantity\b|"
    r"\bunit\s+price\b|\btotal\s+amount\b|\bgross\s+weight\b|\bnet\s+weight\b|"
    r"\bvolume\b|\bdimensions\b|\bmarks\s*(?:&|and)\s*numbers\b)")
_PKG_ONLY_RE = re.compile(
    r"(?i)\d+\s+(?:WOODEN\s+)?(?:CRATES?|CARTONS?|CTNS?|PACKAGES?|PALLETS?|BAGS?|"
    r"DRUMS?|BOXES?|UNITS?|PCS)\s*")
_CNO_RE = re.compile(r"(?i)c\s*/\s*no")

_CANONICAL_FIELDS = (
    "invoice_number", "invoice_date", "packing_date", "bl_date", "lc_date", "expiry_date",
    "total_amount", "lc_amount", "insurance_amount", "freight_amount", "currency",
    "seller_name", "buyer_name", "seller_address", "buyer_address", "seller_contact",
    "consignee", "notify_party", "shipper_name", "shipper", "applicant", "beneficiary",
    "issuing_bank", "incoterms", "country_of_origin", "port_of_loading", "port_of_discharge",
    "airport_of_departure", "airport_of_destination", "gross_weight", "net_weight",
    "weight_unit", "number_of_packages", "cbm", "marks_and_numbers", "hs_code",
    "goods_description", "model_code", "vessel_name", "voyage_number", "flight_number",
    "container_number", "seal_number", "freight_terms", "bl_number", "bl_invoice_ref",
    "awb_number", "lc_number", "presentation_date", "number_of_originals",
    "partial_shipment", "transshipment", "quantity", "unit_price", "line_amount",
    "carton_ranges", "dimensions", "destination_country", "insurance_ratio",
    "charter_party", "clean_on_board", "clean_on_board_date", "signed_by", "to_order_of",
    "endorsement", "amendments", "certificate_of_origin", "inspection_certificate",
    "consignee_to_order", "place_of_receipt", "place_of_delivery", "chargeable_weight",
    "mawb_number", "hawb_number", "transport_doc_number", "executed_date", "flight_date",
)
_CANON_SET = frozenset(_CANONICAL_FIELDS)
_COMMON_FIELDS = {
    "invoice_number", "invoice_date", "packing_date", "bl_date", "total_amount",
    "currency", "seller_name", "buyer_name", "shipper_name", "consignee",
    "gross_weight", "net_weight", "weight_unit", "hs_code", "port_of_loading",
    "port_of_discharge", "vessel_name", "voyage_number", "goods_description",
    "quantity", "unit_price", "line_amount", "country_of_origin", "incoterms",
    "number_of_packages", "marks_and_numbers", "cbm", "destination_country",
    "certificate_of_origin", "inspection_certificate", "notify_party",
}
_DOC_TYPE_SPECIFIC: Dict[str, set] = {
    "INVOICE": {"seller_address", "buyer_address", "seller_contact", "model_code",
                "dimensions", "carton_ranges", "freight_amount", "insurance_amount",
                "signed_by", "applicant", "beneficiary", "issuing_bank", "lc_number",
                "lc_date", "expiry_date"},
    "BILL_OF_LADING": {"bl_number", "bl_invoice_ref", "container_number", "seal_number",
                       "freight_terms", "to_order_of", "consignee_to_order", "issuing_bank",
                       "clean_on_board", "clean_on_board_date", "endorsement", "charter_party",
                       "signed_by", "shipper", "number_of_originals",
                       "place_of_receipt", "place_of_delivery"},
    "AIR_WAYBILL": {"awb_number", "flight_number", "airport_of_departure",
                    "airport_of_destination", "number_of_originals", "signed_by",
                    "mawb_number", "hawb_number", "transport_doc_number",
                    "executed_date", "flight_date", "chargeable_weight", "clean_on_board_date"},
    "LETTER_OF_CREDIT": {"lc_number", "lc_amount", "lc_date", "applicant", "beneficiary",
                         "issuing_bank", "expiry_date", "presentation_date",
                         "number_of_originals", "partial_shipment", "transshipment",
                         "amendments", "insurance_ratio", "insurance_amount"},
    "PACKING_LIST": {"carton_ranges", "dimensions", "container_number", "seal_number",
                     "vessel_name", "voyage_number", "marks_and_numbers", "signed_by",
                     "place_of_receipt", "place_of_delivery"},
}
REQUIRED: Dict[str, List[str]] = {
    "INVOICE": ["invoice_number", "invoice_date", "seller_name", "buyer_name",
                "total_amount", "currency", "hs_code", "incoterms",
                "country_of_origin", "port_of_loading", "port_of_discharge"],
    "PACKING_LIST": ["number_of_packages", "gross_weight", "net_weight",
                     "marks_and_numbers", "cbm", "seller_name", "port_of_loading"],
    "BILL_OF_LADING": ["shipper", "consignee", "notify_party", "vessel_name",
                       "voyage_number", "bl_date", "port_of_loading",
                       "port_of_discharge", "gross_weight", "freight_terms",
                       "container_number", "seal_number"],
    "AIR_WAYBILL": ["awb_number", "flight_number", "shipper_name", "consignee",
                    "airport_of_departure", "airport_of_destination", "gross_weight"],
    "LETTER_OF_CREDIT": ["lc_number", "lc_date", "applicant", "beneficiary",
                         "issuing_bank", "lc_amount", "currency", "expiry_date"],
}
_CORE_REQUIRED = ["seller_name", "buyer_name", "total_amount", "currency",
                  "port_of_loading", "port_of_discharge", "gross_weight"]
_META_KEYS = {"document_type", "_slot_mismatch", "_review_fields", "_text",
              "_text_confidence", "textract_called"}
_TABLE_KEYS = ("line_items", "carton_rows", "carton_ranges")

_ISO6346_LETTER_VALUES = {
    'A': 10, 'B': 12, 'C': 13, 'D': 14, 'E': 15, 'F': 16, 'G': 17, 'H': 18,
    'I': 19, 'J': 20, 'K': 21, 'L': 23, 'M': 24, 'N': 25, 'O': 26, 'P': 27,
    'Q': 28, 'R': 29, 'S': 30, 'T': 31, 'U': 32, 'V': 34, 'W': 35, 'X': 36,
    'Y': 37, 'Z': 38,
}


def norm_junk_key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/&() ]", "", str(s or "").lower())).strip()


def is_fragment(val: Any) -> bool:
    up = re.sub(r"\s+", " ", str(val or "").strip().upper()).strip(" :")
    return up in _HEADER_FRAGMENTS


def is_pointer(val: Any) -> bool:
    up = re.sub(r"\s+", " ", str(val or "").strip().upper()).strip(" .:;")
    return up in _POINTER_PHRASES


def is_junk_value(val: Any) -> bool:
    s = str(val or "").strip()
    if not s:
        return True
    if re.search(r"(?i)(\.(html|htm|pdf|png|jpg|jpeg|txt|csv)|^file://|^[A-Z]:\\|/Users/|/tmp/)", s):
        return True
    low = norm_junk_key(s)
    stripped = re.sub(r"\(.*?\)", "", low).strip()
    stripped = re.sub(r"\b(?:kgs|kg|lbs|mt|cbm|cm|m)\b", "", stripped).strip()
    if low in _HEADER_JUNK or stripped in _HEADER_JUNK:
        return True
    alnum = re.sub(r"[^A-Za-z0-9]", "", s)
    if not alnum:
        return True
    if alnum.isdigit():
        return False
    if len(alnum) < 2:
        return True
    if _JUNK_RE.match(s):
        return True
    if not _CNO_RE.search(s):
        if re.search(r"(?i)\b(?:No|No\.|Number|Details|Packages)$", s) \
                and len(alnum) <= 8 and not re.search(r"\d", s):
            return True
    if s.upper() in _PARTY_VOYAGE_JUNK:
        return True
    return False


def company_like(v: str) -> bool:
    v = (v or "").strip()
    if len(v) <= 3 or "/" in v:
        return False
    if norm_junk_key(v) in _HEADER_JUNK or is_fragment(v) or is_pointer(v):
        return False
    up = v.upper()
    if up.startswith(("TO THE ORDER", "TO ORDER")) or "BUYER)" in up:
        return False
    return True


def iso6346_ok(cn: str) -> bool:
    cn = re.sub(r"[^A-Z0-9]", "", (cn or "").upper())
    if len(cn) != 11 or not re.fullmatch(r"[A-Z]{4}\d{7}", cn):
        return False
    vals = [int(ch) if ch.isdigit() else _ISO6346_LETTER_VALUES.get(ch, 0) for ch in cn[:10]]
    return (sum(v * (2 ** i) for i, v in enumerate(vals)) % 11 % 10) == int(cn[10])


def _self_test() -> None:
    assert is_junk_value("...") and is_junk_value("---") and not is_junk_value("4")
    assert not is_junk_value("RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA")
    assert is_fragment("(OR ORDER)") and not is_fragment("TO THE ORDER OF ING BANK")
    assert is_pointer("SAME AS CONSIGNEE") and not is_pointer("THAMES APPAREL LTD")
    assert company_like("ALPINE VALVE SA") and not company_like("SAME AS CONSIGNEE")
    assert iso6346_ok("MSKU7894566") and not iso6346_ok("MSCU5284710")
    assert QUERIES_FEATURE_TYPES == ["TABLES", "QUERIES"]
    print("extraction_contracts self-test OK")


if __name__ == "__main__":
    _self_test()