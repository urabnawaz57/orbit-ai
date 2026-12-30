"""FalcTrust — extraction_contracts.py (v2 FINAL: SINGLE SOURCE OF VOCABULARY).
ONE job: shared constants, canonical field names, per-type gating, confidence
bands, junk/fragment/pointer vocabularies, pure predicates and ISO 6346.
No I/O, no orchestration, no field regexes, no network. Imported by
text_normalizer, field_extractors, extraction_pipeline (and re-exported by the
pipeline for legacy callers). Dependency direction is ONE-WAY:
    extraction_contracts  <-  text_normalizer  <-  field_extractors  <-  pipeline

WHY THIS VERSION CANNOT REGRESS (structural fixes, not patches):
 C1  TRANSPORT-EXECUTION DATES ARE TYPE-GATED: `bl_date`, `clean_on_board`,
     `clean_on_board_date`, `charter_party`, `endorsement` are NO LONGER common.
     They belong to BILL_OF_LADING / AIR_WAYBILL only, so an invoice's
     "Shipping date" can never populate a B/L date field on the invoice itself.
 C2  TRANSPORT LOCATION FACTS ARE UNIVERSAL: `airport_of_departure`,
     `airport_of_destination`, `place_of_receipt`, `place_of_delivery`,
     `flight_number`, `awb_number`, `mawb_number`, `hawb_number`,
     `transport_doc_number`, `freight_terms`, `bl_number` are common, because an
     air/sea shipment legitimately prints them on the invoice and packing list
     too. Gating them away was the reason air-shipment invoices lost POL/POD.
 C3  UNKNOWN DOCUMENTS KEEP EVERYTHING: `_DOC_TYPE_SPECIFIC["UNKNOWN"]` is the
     broad union, so an unclassified document is never starved of its own
     fields (the pipeline reads exactly this key for UNKNOWN).
 C4  LC REFERENCES ARE UNIVERSAL: `lc_number`, `lc_date`, `expiry_date`,
     `partial_shipment`, `transshipment`, `presentation_date` survive on
     invoice / packing list / transport docs, which is what UCP/ISBP cross-doc
     rules actually read.
 C5  VOCABULARY IS COMPLETE AND SELF-CONSISTENT: every REQUIRED field, every
     type-specific field and every common field is a canonical field; the
     self-test asserts this so a future edit can never introduce an orphan.
 C6  PURE PREDICATES NEVER RAISE and never mutate: junk / fragment / pointer /
     company-like / ISO 6346 all coerce their input; single digits stay valid,
     punctuation-only stays junk, "C/NO." stays a legal marks token.
 C7  POINTER + ORIGINALS VOCABULARY EXTENDED (SEVEN..TEN, "AS PER ABOVE",
     "SEE ABOVE", "SAME AS CONSIGNEE ABOVE") so dereference and originals
     parsing cannot silently miss a real document wording.
 C8  TRANSPORT_ALIASES is published as DATA (airports->ports, MAWB/HAWB->
     transport number, executed/flight date->transport date) so the orchestrator
     can bridge any document type from one authoritative table instead of
     hard-coding AWB-only logic.

CONTRACT (unchanged names, all back-compatible):
  bands: _DIGITAL_CONF _OCR_MAX _OCR_UNKNOWN_CONF _REVIEW_BELOW _HUMAN_BELOW
         _DROP_BELOW
  queries: QUERIES_FEATURE_TYPES TEXTRACT_QUERIES
  vocab: _HEADER_JUNK _PARTY_VOYAGE_JUNK _JUNK_RE _NUM_WORD _CLAUSE_RE
         _CLAUSE_GUARDED _HEADER_FRAGMENTS _POINTER_PHRASES _TO_ORDER_PREFIX
         _PARTY_FIELDS _CARRIER_RE _COMPANY_SUFFIX_RE _MARKS_BAD_RE
         _DESC_BAD_RE _PKG_ONLY_RE _CNO_RE
  fields: _CANONICAL_FIELDS _CANON_SET _COMMON_FIELDS _DOC_TYPE_SPECIFIC
          REQUIRED _CORE_REQUIRED _META_KEYS _TABLE_KEYS
  helpers: norm_junk_key is_fragment is_pointer is_junk_value company_like
           iso6346_ok allowed_fields (+ underscore aliases)
ROLLBACK: keep extraction_contracts.py.bak; single-file swap restores v1.
"""
from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, List, Set, Tuple

# ------------------------------------------------------- confidence bands --
_DIGITAL_CONF = 0.97
_OCR_MAX = 0.96
_OCR_UNKNOWN_CONF = 0.70
_REVIEW_BELOW = 0.85
_HUMAN_BELOW = 0.70
_DROP_BELOW = 0.30

# ------------------------------------------------- Textract query contract --
QUERIES_FEATURE_TYPES: List[str] = ["TABLES", "QUERIES"]
TEXTRACT_QUERIES: Dict[str, List[Tuple[str, str]]] = {
    "INVOICE": [
        ("seller_name", "What is the seller, exporter or shipper name?"),
        ("buyer_name", "What is the buyer, applicant or receiver name?"),
        ("invoice_number", "What is the invoice number?"),
        ("invoice_date", "What is the invoice date?"),
        ("total_amount", "What is the total invoice amount and currency?"),
        ("currency", "What is the currency code?"),
        ("hs_code", "What is the HS code?"),
        ("incoterms", "What are the Incoterms and named place?"),
        ("country_of_origin", "What is the country of origin?"),
        ("port_of_loading", "What is the port or airport of loading/departure?"),
        ("port_of_discharge", "What is the port or airport of discharge/destination?"),
        ("airport_of_departure", "What is the airport of departure?"),
        ("airport_of_destination", "What is the airport of destination?"),
        ("gross_weight", "What is the total gross weight?"),
        ("net_weight", "What is the total net weight?"),
        ("number_of_packages", "What is the total number of packages?"),
        ("quantity", "What is the total quantity of units?"),
        ("cbm", "What is the total CBM or measurement?"),
        ("goods_description", "What is the description of goods?"),
        ("marks_and_numbers", "What are the marks and numbers?"),
        ("lc_number", "What is the letter of credit number?"),
        ("awb_number", "What is the air waybill or tracking number?"),
        ("bl_number", "What is the bill of lading number?"),
        ("freight_terms", "Are freight charges prepaid or collect?"),
    ],
    "PACKING_LIST": [
        ("seller_name", "What is the seller or exporter name?"),
        ("number_of_packages", "What is the total number of packages or cartons?"),
        ("number_of_units", "What is the total number of units?"),
        ("net_weight", "What is the total net weight?"),
        ("gross_weight", "What is the total gross weight?"),
        ("cbm", "What is the total CBM or measurement?"),
        ("marks_and_numbers", "What are the marks and numbers?"),
        ("package_type", "What is the package type?"),
        ("unit_of_measure", "What is the unit of measure?"),
        ("container_number", "What is the container number?"),
        ("seal_number", "What is the seal number?"),
        ("port_of_loading", "What is the port of loading?"),
        ("goods_description", "What is the description of goods?"),
        ("hs_code", "What is the HS code?"),
        ("invoice_number", "What invoice number does this packing list reference?"),
        ("awb_number", "What air waybill number does this packing list reference?"),
    ],
    "BILL_OF_LADING": [
        ("bl_number", "What is the B/L number?"),
        ("shipper", "Who is the shipper?"),
        ("consignee", "Who is the consignee?"),
        ("notify_party", "Who is the notify party?"),
        ("vessel_name", "What is the vessel name?"),
        ("voyage_number", "What is the voyage number?"),
        ("port_of_loading", "What is the port of loading?"),
        ("port_of_discharge", "What is the port of discharge?"),
        ("place_of_receipt", "What is the place of receipt?"),
        ("place_of_delivery", "What is the place of delivery?"),
        ("container_number", "What is the container number?"),
        ("seal_number", "What is the seal number?"),
        ("gross_weight", "What is the gross weight?"),
        ("cbm", "What is the measurement or CBM?"),
        ("bl_date", "What is the shipped/clean on board date?"),
        ("clean_on_board_date", "What is the clean on board date?"),
        ("freight_terms", "Are freight charges prepaid or collect?"),
        ("number_of_originals", "How many originals were issued?"),
        ("signed_by", "Who signed the bill of lading and in what capacity?"),
        ("goods_description", "What is the description of goods?"),
        ("marks_and_numbers", "What are the marks and numbers?"),
        ("lc_number", "What letter of credit number is referenced?"),
    ],
    "AIR_WAYBILL": [
        ("awb_number", "What is the air waybill number?"),
        ("mawb_number", "What is the master air waybill (MAWB) number?"),
        ("hawb_number", "What is the house air waybill (HAWB) number?"),
        ("shipper_name", "Who is the shipper or consignor?"),
        ("consignee", "Who is the consignee?"),
        ("airport_of_departure", "What is the airport of departure?"),
        ("airport_of_destination", "What is the airport of destination?"),
        ("flight_number", "What is the flight number?"),
        ("executed_date", "What is the execution or flight date?"),
        ("gross_weight", "What is the gross weight?"),
        ("chargeable_weight", "What is the chargeable weight?"),
        ("net_weight", "What is the net weight?"),
        ("cbm", "What is the volume or CBM?"),
        ("number_of_packages", "What is the number of pieces or packages?"),
        ("freight_terms", "Are freight charges prepaid or collect?"),
        ("number_of_originals", "How many originals were issued?"),
        ("goods_description", "What is the nature and quantity of goods?"),
        ("hs_code", "What is the HS code?"),
        ("signed_by", "Who signed the air waybill and in what capacity?"),
    ],
    "LETTER_OF_CREDIT": [
        ("lc_number", "What is the credit number in field 20?"),
        ("lc_date", "What is the date of issue in field 31C?"),
        ("expiry_date", "What is the date and place of expiry in field 31D?"),
        ("lc_amount", "What is the currency and amount in field 32B?"),
        ("currency", "What is the currency code in field 32B?"),
        ("applicant", "Who is the applicant in field 50?"),
        ("beneficiary", "Who is the beneficiary in field 59?"),
        ("goods_description", "What is the description of goods in field 45A?"),
        ("partial_shipment", "Are partial shipments allowed in field 43P?"),
        ("transshipment", "Is transhipment allowed in field 43T?"),
        ("port_of_loading", "What is the port of loading in field 44E?"),
        ("port_of_discharge", "What is the port of discharge in field 44F?"),
        ("latest_shipment_date", "What is the latest date of shipment in field 44C?"),
        ("presentation_period", "What is the period for presentation in field 48?"),
        ("issuing_bank", "Which bank issued this credit?"),
    ],
    "CUSTOMS_DECLARATION": [
        ("hs_code", "What is the declared HS or tariff code?"),
        ("customs_value", "What is the customs or assessed value?"),
        ("country_of_origin", "What is the declared country of origin?"),
        ("gross_weight", "What is the declared gross weight?"),
        ("net_weight", "What is the declared net weight?"),
        ("number_of_packages", "What is the declared number of packages?"),
        ("goods_description", "What is the declared goods description?"),
        ("currency", "What is the declared currency?"),
    ],
    "CERTIFICATE_OF_ORIGIN": [
        ("country_of_origin", "What is the certified country of origin?"),
        ("goods_description", "What is the description of goods?"),
        ("hs_code", "What is the HS or tariff code?"),
        ("invoice_number", "What is the referenced invoice number?"),
    ],
    "INSURANCE_CERTIFICATE": [
        ("insurance_policy_number", "What is the insurance policy or certificate number?"),
        ("insurer_name", "What is the insurer or underwriter name?"),
        ("coverage_amount", "What is the sum insured or coverage amount?"),
        ("currency", "What is the currency code?"),
        ("insurance_ratio", "What is the percentage of the insured amount?"),
        ("goods_description", "What is the description of insured goods?"),
        ("invoice_number", "What is the referenced invoice number?"),
        ("bl_number", "What is the referenced bill of lading number?"),
        ("awb_number", "What is the referenced air waybill number?"),
        ("country_of_origin", "What is the country of origin?"),
    ],
}

# ------------------------------------------------------------- vocabularies --
_HEADER_JUNK: Set[str] = {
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
    "net weight", "net weight (kgs)", "net weight (lbs/kgs)", "measurement",
    "measurement (cbm)", "volume (cbm)", "dimensions (cm)", "dimensions",
    "unit", "units", "total", "subtotal", "total invoice", "place of receipt",
    "place of delivery", "final destination", "number of originals",
    "freight & charges", "container no / seal no / marks", "credit number",
    "date of issue", "date and place of expiry", "period for presentation",
    "currency code, amount", "currency and amount", "documents required",
    "box nos", "packages", "pieces", "no. of packages", "no. of units",
    "no. of pieces", "unit of measure", "unit weight (kg)", "unit value",
    "total weight (kg)", "total value", "total pkgs", "total units", "total volume",
    "location of origin", "country/terr. of mfr", "chargeable weight",
    "nature and quantity of goods", "packages& description", "container/ seal",
    "sender details/ company", "receiver details/ company", "company name/address",
    "airport of departure", "airport of destination", "flight/ date",
    "executed on(date)", "originals", "package type", "ship date", "shipping date",
    "air waybill no./ tracking no.", "invoice number", "terms of sale(incoterms)",
    "packing list", "packing list and weight certificate", "weight certificate",
    "packing specification", "commercial invoice", "tax invoice", "proforma invoice",
    "invoice", "bill of lading", "ocean bill of lading", "sea waybill",
    "multimodal bill of lading", "air waybill", "airway bill", "house air waybill",
    "master air waybill", "letter of credit", "documentary credit",
    "swift mt700", "mt700",
}
_PARTY_VOYAGE_JUNK: FrozenSet[str] = frozenset({
    "EXPORTER", "SHIPPER", "CONSIGNEE", "REFERENCE", "VOYAGE", "MAERSK", "MV",
    "NOTIFY", "APPLICANT", "BENEFICIARY", "BUYER", "SELLER",
})
_JUNK_RE = re.compile(r"^(n/?a|na|null|none|unknown|nil|tbd|-+|\.+|:+|/+)$", re.I)
_NUM_WORD: Dict[str, str] = {
    "ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5",
    "SIX": "6", "SEVEN": "7", "EIGHT": "8", "NINE": "9", "TEN": "10",
    "ELEVEN": "11", "TWELVE": "12",
}
_CLAUSE_RE = re.compile(
    r"\b(must|shall|should|not\s+later\s+than|not\s+after|latest|within|stipulated|"
    r"required|requirement|clause|presentation\s+period|expir\w*|subject\s+to|"
    r"allowed|prohibited|per\s+ucp)\b", re.I)
_CLAUSE_GUARDED: FrozenSet[str] = frozenset({
    "bl_date", "invoice_date", "packing_date", "invoice_number", "lc_date",
    "expiry_date", "presentation_date", "lc_number", "executed_date", "flight_date",
    "latest_shipment_date",
})
_HEADER_FRAGMENTS: FrozenSet[str] = frozenset({
    "TO THE ORDER", "TO ORDER", "TO THE ORDER OF", "TO ORDER OF", "OR ORDER",
    "(OR ORDER)", "CONSIGNEE (OR ORDER)", "SHIPPER", "EXPORTER", "SHIPPER EXPORTER",
    "SHIPPER / EXPORTER", "APPLICANT", "APPLICANT / BUYER", "BUYER", "IMPORTER",
    "/ BUYER)", "BUYER)", "APPLICANT / BUYER)", "NOTIFY PARTY", "SELLER",
    "BENEFICIARY", "CONSIGNEE", "RECEIVER", "SENDER",
})
_POINTER_PHRASES: FrozenSet[str] = frozenset({
    "SAME AS CONSIGNEE", "AS PER CONSIGNEE", "SEE CONSIGNEE", "SAME AS ABOVE",
    "SAME AS ABOVE MENTIONED", "AS PER ABOVE", "SEE ABOVE",
    "SAME AS CONSIGNEE ABOVE", "SAME AS NOTIFY PARTY", "AS PER NOTIFY PARTY",
    "SEE NOTIFY PARTY", "SAME AS NOTIFY", "AS PER NOTIFY", "SAME AS SHIPPER",
    "AS PER SHIPPER", "SEE SHIPPER", "SAME AS APPLICANT", "AS PER APPLICANT",
})
_TO_ORDER_PREFIX: Tuple[str, ...] = ("TO THE ORDER OF", "TO ORDER OF")
_PARTY_FIELDS: FrozenSet[str] = frozenset({
    "seller_name", "shipper_name", "shipper", "buyer_name", "consignee",
    "notify_party", "applicant", "beneficiary",
})
_CARRIER_RE = re.compile(r"(?i)\b(?:MAERSK|MSC|LUFTHANSA|CARRIER|AGENT|SHIPPING|LINE|"
                         r"CARGO|HAPAG|COSCO|EVERGREEN|CMA)\b")
_COMPANY_SUFFIX_RE = re.compile(
    r"(?im)^[ \t]*([A-Z][A-Z0-9 .,&'\-]{2,80}?"
    r"(?:CO\.?,?\s*LTD\.?|INC\.?|LLC|GMBH|B\.V\.|PLC|S\.?A\.?|N\.?V\.?))[ \t]*$")
_MARKS_BAD_RE = re.compile(
    r"(?i)\b(?:vessel|voyage|container|seal|gross\s+weight|net\s+weight|measurement|"
    r"hs\s+code|description|qty|quantity|unit\s+price|total|marks?|numbers?)\b")
_DESC_BAD_RE = re.compile(
    r"(?i)(?:\bhs\s+code\b|\bdescription\s+of\s+goods\b|\bqty\b|\bquantity\b|"
    r"\bunit\s+price\b|\btotal\s+amount\b|\bgross\s+weight\b|\bnet\s+weight\b|"
    r"\bvolume\b|\bdimensions\b|\bmarks\s*(?:&|and)\s*numbers\b)")
_PKG_ONLY_RE = re.compile(
    r"(?i)\d+\s+(?:WOODEN\s+)?(?:CRATES?|CARTONS?|CTNS?|PACKAGES?|PALLETS?|BAGS?|"
    r"DRUMS?|BOXES?|UNITS?|PCS|PIECES)\s*")
_CNO_RE = re.compile(r"(?i)c\s*/\s*no")

# --------------------------------------------------------- canonical fields --
_CANONICAL_FIELDS: Tuple[str, ...] = (
    # references
    "invoice_number", "insurance_policy_number", "bl_number", "lc_number", "awb_number", "mawb_number",
    "hawb_number", "transport_doc_number", "bl_invoice_ref", "tracking_number",
    # dates
    "invoice_date", "packing_date", "bl_date", "clean_on_board_date", "lc_date",
    "expiry_date", "presentation_date", "executed_date", "flight_date",
    "latest_shipment_date",
    # money
    "total_amount", "lc_amount", "insurance_amount", "coverage_amount", "customs_value",
    "freight_amount", "currency",
    "unit_price", "line_amount",
    # parties
    "seller_name", "buyer_name", "seller_address", "buyer_address", "seller_contact",
    "consignee", "consignee_to_order", "notify_party", "shipper_name", "shipper",
    "applicant", "beneficiary", "issuing_bank", "to_order_of",
    # trade terms / origin
    "incoterms", "country_of_origin", "destination_country", "payment_terms",
    # locations
    "port_of_loading", "port_of_discharge", "airport_of_departure",
    "airport_of_destination", "place_of_receipt", "place_of_delivery",
    # cargo measures
    "gross_weight", "net_weight", "chargeable_weight", "weight_unit",
    "number_of_packages", "number_of_units", "package_type", "unit_of_measure",
    "cbm", "quantity", "dimensions", "carton_ranges",
    # cargo identity
    "marks_and_numbers", "hs_code", "goods_description", "model_code",
    "container_number", "seal_number",
    # transport execution
    "vessel_name", "voyage_number", "flight_number", "freight_terms",
    "number_of_originals", "signed_by", "clean_on_board", "charter_party",
    "endorsement", "amendments",
    # LC instructions
    "partial_shipment", "transshipment", "insurance_ratio", "insurer_name",
    "risks_covered", "presentation_period", "declarant", "importer_code",
    "exporter_code", "origin_criteria", "chamber_of_commerce",
    "form_of_credit", "applicable_rules", "charges",
    # certificates / tax
    "certificate_of_origin", "inspection_certificate", "tax_id", "vat_number",
)
_CANON_SET: FrozenSet[str] = frozenset(_CANONICAL_FIELDS)

# C2/C4: facts that legitimately appear on ANY document of the shipment.
_COMMON_FIELDS: Set[str] = {
    "invoice_number", "bl_number", "lc_number", "awb_number", "mawb_number",
    "hawb_number", "transport_doc_number", "bl_invoice_ref", "tracking_number",
    "invoice_date", "packing_date", "lc_date", "expiry_date", "presentation_date",
    "total_amount", "lc_amount", "currency", "unit_price", "line_amount",
    "seller_name", "buyer_name", "shipper_name", "consignee", "notify_party",
    "applicant", "beneficiary", "issuing_bank",
    "incoterms", "country_of_origin", "destination_country", "payment_terms",
    "port_of_loading", "port_of_discharge", "airport_of_departure",
    "airport_of_destination", "place_of_receipt", "place_of_delivery",
    "gross_weight", "net_weight", "weight_unit", "number_of_packages",
    "number_of_units", "package_type", "unit_of_measure", "cbm", "quantity",
    "marks_and_numbers", "hs_code", "goods_description", "model_code",
    "container_number", "seal_number", "vessel_name", "voyage_number",
    "flight_number", "freight_terms", "signed_by",
    "certificate_of_origin", "inspection_certificate", "tax_id", "vat_number",
    "partial_shipment", "transshipment",
}

# C1: execution facts stay with the transport document; C3: UNKNOWN keeps all.
_TRANSPORT_EXECUTION: Set[str] = {
    "bl_date", "clean_on_board_date", "clean_on_board", "charter_party",
    "endorsement", "number_of_originals", "consignee_to_order", "to_order_of",
    "shipper",
}
_DOC_TYPE_SPECIFIC: Dict[str, Set[str]] = {
    "INVOICE": {
        "seller_address", "buyer_address", "seller_contact", "dimensions",
        "carton_ranges", "freight_amount", "insurance_amount", "insurance_ratio",
        "customs_value", "amendments",
    },
    "PACKING_LIST": {
        "seller_address", "buyer_address", "dimensions", "carton_ranges",
    },
    "BILL_OF_LADING": set(_TRANSPORT_EXECUTION),
    "AIR_WAYBILL": set(_TRANSPORT_EXECUTION) | {"chargeable_weight", "executed_date",
                                               "flight_date"},
    "CUSTOMS_DECLARATION": {
        "customs_value", "importer_code", "exporter_code", "declarant",
    },
    "CERTIFICATE_OF_ORIGIN": {"origin_criteria", "chamber_of_commerce"},
    "LETTER_OF_CREDIT": {
        "latest_shipment_date", "presentation_period", "form_of_credit",
        "applicable_rules", "charges", "insurance_amount", "insurance_ratio",
        "amendments", "number_of_originals",
    },
    "INSURANCE_CERTIFICATE": {
        "insurance_policy_number", "insurer_name", "coverage_amount",
        "insurance_amount", "insurance_ratio", "risks_covered",
        "currency", "goods_description", "invoice_number",
        "bl_number", "awb_number", "country_of_origin",
    },
    # C3: an unclassified document must never lose its own fields.
    "UNKNOWN": set(_CANONICAL_FIELDS),
}

REQUIRED: Dict[str, List[str]] = {
    "INVOICE": ["invoice_number", "invoice_date", "seller_name", "buyer_name",
                "total_amount", "currency", "hs_code", "incoterms",
                "country_of_origin", "port_of_loading", "port_of_discharge"],
    "PACKING_LIST": ["number_of_packages", "gross_weight", "net_weight",
                     "marks_and_numbers", "cbm", "seller_name"],
    "BILL_OF_LADING": ["bl_number", "shipper", "consignee", "vessel_name",
                       "bl_date", "port_of_loading", "port_of_discharge",
                       "gross_weight", "freight_terms"],
    "AIR_WAYBILL": ["awb_number", "shipper_name", "consignee",
                    "airport_of_departure", "airport_of_destination",
                    "gross_weight", "executed_date"],
    "LETTER_OF_CREDIT": ["lc_number", "lc_date", "applicant", "beneficiary",
                         "issuing_bank", "lc_amount", "currency", "expiry_date"],
    "INSURANCE_CERTIFICATE": ["insurance_policy_number", "insurer_name",
                              "coverage_amount", "currency"],
    "CUSTOMS_DECLARATION": ["hs_code", "customs_value", "country_of_origin",
                            "gross_weight", "number_of_packages"],
    "CERTIFICATE_OF_ORIGIN": ["country_of_origin", "goods_description"],
}
_CORE_REQUIRED: List[str] = ["seller_name", "buyer_name", "total_amount", "currency",
                             "port_of_loading", "port_of_discharge", "gross_weight"]
_META_KEYS: FrozenSet[str] = frozenset({
    "document_type", "_document_type", "_slot_mismatch", "_review_fields", "_text",
    "_text_confidence", "_ocr_text", "textract_called", "_queries", "_forms",
    "_tables", "transport_mode", "_transport_mode",
})
_TABLE_KEYS: Tuple[str, ...] = ("line_items", "carton_rows", "carton_ranges")

# C8: one authoritative alias table (orchestrator bridges from this, not ad-hoc).
TRANSPORT_ALIASES: Dict[str, Tuple[Tuple[str, Tuple[str, ...]], ...]] = {
    "AIR_WAYBILL": (
        ("port_of_loading", ("airport_of_departure",)),
        ("port_of_discharge", ("airport_of_destination",)),
        ("transport_doc_number", ("mawb_number", "hawb_number", "awb_number")),
        ("bl_number", ("transport_doc_number",)),
        ("flight_date", ("executed_date",)),
        ("bl_date", ("executed_date", "flight_date")),
        ("seller_name", ("shipper_name",)),
        ("buyer_name", ("consignee",)),
    ),
    "BILL_OF_LADING": (
        ("shipper", ("shipper_name", "seller_name")),
        ("consignee", ("consignee_to_order",)),
        ("bl_date", ("clean_on_board_date",)),
    ),
    "INVOICE": (
        ("seller_name", ("beneficiary", "shipper_name")),
        ("port_of_loading", ("airport_of_departure",)),
        ("port_of_discharge", ("airport_of_destination",)),
    ),
    "PACKING_LIST": (
        ("seller_name", ("shipper_name",)),
        ("shipper_name", ("seller_name",)),
        ("port_of_loading", ("airport_of_departure",)),
        ("port_of_discharge", ("airport_of_destination",)),
    ),
}

_ISO6346_LETTER_VALUES: Dict[str, int] = {
    'A': 10, 'B': 12, 'C': 13, 'D': 14, 'E': 15, 'F': 16, 'G': 17, 'H': 18,
    'I': 19, 'J': 20, 'K': 21, 'L': 23, 'M': 24, 'N': 25, 'O': 26, 'P': 27,
    'Q': 28, 'R': 29, 'S': 30, 'T': 31, 'U': 32, 'V': 34, 'W': 35, 'X': 36,
    'Y': 37, 'Z': 38,
}


# --------------------------------------------------------- pure predicates --
def norm_junk_key(s: Any) -> str:
    """Lowercase alnum/&() key with single spaces (header-junk comparison)."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/&() ]", "", str(s or "").lower())).strip()


def is_fragment(val: Any) -> bool:
    """True when the value is a bare header fragment, never a real value."""
    up = re.sub(r"\s+", " ", str(val or "").strip().upper()).strip(" :")
    return up in _HEADER_FRAGMENTS


def is_pointer(val: Any) -> bool:
    """True for referential phrases that must be dereferenced upstream."""
    up = re.sub(r"\s+", " ", str(val or "").strip().upper()).strip(" .:;")
    return up in _POINTER_PHRASES


def is_junk_value(val: Any) -> bool:
    """Reject headers/boilerplate/empty/punctuation-only; keep valid digits."""
    s = str(val or "").strip()
    if not s:
        return True
    if re.search(r"(?i)(\.(html|htm|pdf|png|jpg|jpeg|txt|csv)\b|^file://|^[A-Z]:\\|"
                 r"/Users/|/tmp/|/var/folders/)", s):
        return True
    low = norm_junk_key(s)
    stripped = re.sub(r"\(.*?\)", "", low).strip()
    stripped = re.sub(r"\b(?:kgs|kg|lbs|lb|mt|cbm|cm|m|units?|pcs|pieces)\b", "", stripped).strip()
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


def company_like(v: Any) -> bool:
    """Clean company string gate for applicant -> buyer_name aliasing."""
    s = str(v or "").strip()
    if len(s) <= 3 or "/" in s:
        return False
    if norm_junk_key(s) in _HEADER_JUNK or is_fragment(s) or is_pointer(s):
        return False
    up = s.upper()
    if up.startswith(("TO THE ORDER", "TO ORDER")) or "BUYER)" in up:
        return False
    return True


def iso6346_ok(cn: Any) -> bool:
    """ISO 6346 shape + check digit (official letter table, multiples of 11 skipped)."""
    s = re.sub(r"[^A-Z0-9]", "", str(cn or "").upper())
    if len(s) != 11 or not re.fullmatch(r"[A-Z]{4}\d{7}", s):
        return False
    values = [int(ch) if ch.isdigit() else _ISO6346_LETTER_VALUES.get(ch, 0) for ch in s[:10]]
    return (sum(v * (2 ** i) for i, v in enumerate(values)) % 11 % 10) == int(s[10])


def allowed_fields(doc_type: Any) -> Set[str]:
    """Final per-type field gate (common + type-specific). Never raises."""
    key = str(doc_type or "UNKNOWN").strip().upper()
    return set(_COMMON_FIELDS) | set(_DOC_TYPE_SPECIFIC.get(key, _DOC_TYPE_SPECIFIC["UNKNOWN"]))


# back-compatible underscore aliases (older callers / tests)
_norm_junk_key = norm_junk_key
_is_fragment = is_fragment
_is_pointer = is_pointer
_is_junk_value = is_junk_value
_company_like = company_like
_iso6346_ok = iso6346_ok


# --------------------------------------------------------------- self-tests --
def _self_test() -> None:
    # C5: vocabulary is complete and self-consistent (no orphan fields).
    for name, fields in REQUIRED.items():
        for f in fields:
            assert f in _CANON_SET, (name, f)
    for f in _CORE_REQUIRED:
        assert f in _CANON_SET, f
    for f in _COMMON_FIELDS:
        assert f in _CANON_SET, f
    for dtype, fields in _DOC_TYPE_SPECIFIC.items():
        for f in fields:
            assert f in _CANON_SET, (dtype, f)
    for dtype, pairs in TRANSPORT_ALIASES.items():
        for dst, srcs in pairs:
            assert dst in _CANON_SET, (dtype, dst)
            for s in srcs:
                assert s in _CANON_SET, (dtype, s)
    assert set(_DOC_TYPE_SPECIFIC) >= {"INVOICE", "PACKING_LIST", "BILL_OF_LADING",
                                       "AIR_WAYBILL", "LETTER_OF_CREDIT", "UNKNOWN"}
    assert set(REQUIRED) == {"INVOICE", "PACKING_LIST", "BILL_OF_LADING",
                             "AIR_WAYBILL", "LETTER_OF_CREDIT",
                             "CUSTOMS_DECLARATION", "CERTIFICATE_OF_ORIGIN",
                             "INSURANCE_CERTIFICATE"}
    # C1: execution dates/flags never leak onto invoice / packing list / LC.
    for dtype in ("INVOICE", "PACKING_LIST", "LETTER_OF_CREDIT"):
        gate = allowed_fields(dtype)
        for f in ("bl_date", "clean_on_board", "clean_on_board_date",
                  "charter_party", "endorsement"):
            assert f not in gate, (dtype, f)
    for dtype in ("BILL_OF_LADING", "AIR_WAYBILL"):
        gate = allowed_fields(dtype)
        assert "bl_date" in gate and "number_of_originals" in gate, dtype
    assert "chargeable_weight" in allowed_fields("AIR_WAYBILL")
    assert "executed_date" in allowed_fields("AIR_WAYBILL")
    # C2: air/sea location + freight facts survive on EVERY document type.
    for dtype in ("INVOICE", "PACKING_LIST", "BILL_OF_LADING", "AIR_WAYBILL",
                  "LETTER_OF_CREDIT", "UNKNOWN"):
        gate = allowed_fields(dtype)
        for f in ("airport_of_departure", "airport_of_destination", "freight_terms",
                  "flight_number", "awb_number", "mawb_number", "bl_number",
                  "place_of_receipt", "place_of_delivery", "port_of_loading",
                  "port_of_discharge"):
            assert f in gate, (dtype, f)
    # C4: LC references survive on commercial + transport docs.
    for dtype in ("INVOICE", "PACKING_LIST", "BILL_OF_LADING", "AIR_WAYBILL"):
        gate = allowed_fields(dtype)
        for f in ("lc_number", "lc_date", "expiry_date", "partial_shipment",
                  "transshipment", "presentation_date"):
            assert f in gate, (dtype, f)
    # C3: UNKNOWN keeps everything (incl. execution fields).
    assert allowed_fields("UNKNOWN") == set(_CANONICAL_FIELDS)
    assert allowed_fields(None) == set(_CANONICAL_FIELDS)
    assert allowed_fields("garbage") == set(_CANONICAL_FIELDS)
    # C6: junk / fragment / pointer / company predicates.
    assert not is_junk_value("4") and not is_junk_value("1")
    assert is_junk_value("...") and is_junk_value("---") and is_junk_value("n/a")
    assert is_junk_value("01_Commercial_Invoice.html")
    assert is_junk_value("C:\\Users\\file.pdf") and is_junk_value("/tmp/x.pdf")
    assert is_junk_value("PACKING LIST") and is_junk_value("Packing List No")
    assert not is_junk_value("RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA")
    assert not is_junk_value("SHANGHAI APEX MACHINERY CO., LTD.")
    assert not is_junk_value("V.412W") and not is_junk_value("5 CRATES")
    assert not is_junk_value("150.00 KGS") and not is_junk_value("1.20 CBM")
    assert is_fragment("(OR ORDER)") and is_fragment("TO ORDER OF")
    assert not is_fragment("TO ORDER OF GULF EXAMPLE BANK, DUBAI")
    assert is_pointer("SAME AS CONSIGNEE") and is_pointer("AS PER ABOVE")
    assert is_pointer("SEE ABOVE") and not is_pointer("THAMES APPAREL LTD")
    assert company_like("ALPINE VALVE SA") and company_like("APEX MEDICAL DEVICES INC.")
    assert not company_like("SAME AS CONSIGNEE") and not company_like("TO ORDER OF X")
    assert not company_like("A/B TRADING") and not company_like("")
    # C7: originals words + ISO 6346 algorithm.
    assert _NUM_WORD["THREE"] == "3" and _NUM_WORD["SEVEN"] == "7" and _NUM_WORD["TEN"] == "10"
    assert iso6346_ok("MSKU7894566") is True
    assert iso6346_ok("MSCU5284710") is False       # real test-doc number is invalid
    assert iso6346_ok("MSKU7894562") is False
    assert iso6346_ok("") is False and iso6346_ok(None) is False
    assert iso6346_ok("msku7894566") is True        # case-insensitive
    # queries cover every gated type and only canonical fields.
    assert QUERIES_FEATURE_TYPES == ["TABLES", "QUERIES"]
    assert set(TEXTRACT_QUERIES) == {"INVOICE", "PACKING_LIST", "BILL_OF_LADING",
                                     "AIR_WAYBILL", "LETTER_OF_CREDIT",
                                     "CUSTOMS_DECLARATION", "CERTIFICATE_OF_ORIGIN",
                                     "INSURANCE_CERTIFICATE"}
    for dtype, pairs in TEXTRACT_QUERIES.items():
        assert pairs, dtype
        for field, question in pairs:
            assert field in _CANON_SET, (dtype, field)
            assert field in allowed_fields(dtype), (dtype, field)
            assert isinstance(question, str) and question.strip(), (dtype, field)
    # meta / table keys never collide with canonical fields.
    assert not (_META_KEYS & _CANON_SET)
    assert "carton_ranges" in _CANON_SET and "carton_ranges" in _TABLE_KEYS
    # C6: predicates never raise on any input type.
    for junk in (None, 123, 1.5, [], {}, b"x", "\x00"):
        assert isinstance(is_junk_value(junk), bool)
        assert isinstance(is_fragment(junk), bool)
        assert isinstance(is_pointer(junk), bool)
        assert isinstance(company_like(junk), bool)
        assert isinstance(iso6346_ok(junk), bool)
        assert isinstance(norm_junk_key(junk), str)
        assert isinstance(allowed_fields(junk), set)
    print("extraction_contracts self-test OK")


if __name__ == "__main__":
    _self_test()