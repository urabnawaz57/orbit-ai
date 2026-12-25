"""FalcTrust — extraction_pipeline.py (v13: ZERO CROSS-FIELD COLLISION).
Extraction-only engine. Pure CPU, ZERO network/AI/OCR calls, never-raise.
NO compliance / cross-match / UCP / sanctions rules here (cross_matcher.py and
rules_catalog.py own them and are UNTOUCHED). Only step-6 math sanity is done.

v13 FIXES (the six reported cross-field collisions, over v12):
 B1 DATE THEFT: the bare `|DATE` alternative is REMOVED from invoice_date /
    packing_date labels. A standalone `DATE:` is now only honoured as a
    LINE-START fallback (`^[ \t]*DATE`), so "BL DATE: 22 NOV 2026" can never
    fill invoice_date/packing_date. `BL\s+DATE` added to bl_date labels so the
    B/L's own date is captured instead of being lost.
 B2 BENEFICIARY/EXPORTER LABEL CLASH: combined label
    `BENEFICIARY\s*/?\s*EXPORTER` added BEFORE the standalone alternatives for
    both seller_name and beneficiary, so the value no longer starts with
    "/ EXPORTER:".
 B3 SWIFT :45A: PROTECTED: goods_description from _grab no longer overwrites a
    SWIFT-pre-seeded value (`if cleaned and "goods_description" not in raw`).
 B4 SWIFT TAG INDENT: _SWIFT_TAG_RE now tolerates leading spaces/tabs
    (`^[ \t]*:(..):`), so OCR-indented ":20:" lines still parse (YYMMDD dates).
 B5 LC INCOTERMS FROM :45A:: _clean_incoterms falls back to the SWIFT
    goods_description when the expanded text carries no Incoterm.
 B6 LC ISSUING BANK FROM HEADER: a "<BANK> — ISSUE OF A DOCUMENTARY CREDIT"
    header line now populates issuing_bank when no explicit label exists.

RETAINED FROM v12 (unchanged): pipe/table splitter (_expand_pipes), SWIFT MT700
parser (_parse_mt700/_swift_to_canonical), single canonicalizer
(_canonicalize_value) for scanned=digital parity, alnum-boundary labels,
whole-span header rejection, multiline stops, marks keep "/" and "C/NO.",
consignee To-Order join 1->4, ports primary-first + 5-letter strip, merge
confidence bands, type gating, clause guard, slot short-circuit, LC-count rule,
20s budget, never-raise, ISO 6346 official table.

CONTRACT (UNCHANGED signature + legacy keys):
extract_document(file_bytes=b"", path="", mime_type="", local_text="",
is_scanned=False, expected_doc_type="INVOICE", slot="invoice",
parsed=None, lc_active=None, present_types=None) -> dict
ROLLBACK: keep extraction_pipeline.py.bak; single-file swap restores v12.
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import document_parser_v2 as _parser
except Exception:  # pragma: no cover
    try:
        import document_parser_v2 as _parser  # type: ignore
    except Exception:
        _parser = None  # type: ignore

try:
    from .doc_type_detector import detect as _detect_type
except Exception:  # pragma: no cover
    try:
        from doc_type_detector import detect as _detect_type  # type: ignore
    except Exception:
        _detect_type = None  # type: ignore

logger = logging.getLogger(__name__)

TOTAL_BUDGET = 20.0
_DIGITAL_CONF = 0.97
_OCR_MAX = 0.96
_OCR_UNKNOWN_CONF = 0.70
_REVIEW_BELOW = 0.85
_HUMAN_BELOW = 0.70
_DROP_BELOW = 0.30

_HEADER_JUNK = {
    "exporter", "shipper", "shipper exporter", "shipper / exporter", "consignee",
    "consignee (or order)", "or order", "(or order)", "notify party",
    "notify party / address", "reference", "reference / l/c no", "voyage",
    "vessel", "vessel / voyage", "vessel voyage", "and packages",
    "description of goods and packages", "description of goods",
    "goods description", "packing list no", "packing details", "banking details",
    "total amount", "total packages", "total gross weight", "total net weight",
    "total measurement", "invoice details", "trade terms & payment",
    "trade terms and payment", "marks & numbers", "marks and numbers", "hs code",
    "qty", "quantity", "unit price", "date", "invoice no", "invoice date",
    "l/c no", "lc no", "l/c date", "issuing bank", "payment terms",
    "country of origin", "country of destination", "pol", "pod",
    "port of loading", "port of discharge", "beneficiary", "applicant",
    "applicant / buyer", "to applicant buyer", "to (applicant / buyer)", "buyer",
    "model", "serial nos", "voltage", "packed in", "made in", "container no",
    "seal no", "marks", "pages", "page",
    "gross weight", "gross weight (kgs)", "net weight", "net weight (kgs)",
    "measurement", "measurement (cbm)", "volume (cbm)", "dimensions (cm)",
    "dimensions", "unit", "units", "total", "subtotal", "total invoice",
    "place of receipt", "place of delivery", "final destination",
    "number of originals", "freight & charges", "container no / seal no / marks",
    "credit number", "date of issue", "date and place of expiry",
    "period for presentation", "currency code, amount", "documents required",
}
_PARTY_VOYAGE_JUNK = {"EXPORTER", "SHIPPER", "CONSIGNEE", "REFERENCE", "VOYAGE",
                      "MAERSK", "MV"}
_JUNK_RE = re.compile(r"^(n/?a|na|null|none|unknown|nil|-+|\.+)$", re.I)
_NUM_WORD = {"ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5", "SIX": "6"}
_CLAUSE_RE = re.compile(
    r"\b(must|shall|should|not\s+later\s+than|not\s+after|latest|within|stipulated|"
    r"required|requirement|clause|presentation\s+period|expir\w*|subject\s+to|"
    r"allowed|prohibited|per\s+ucp)\b", re.I)
_CLAUSE_GUARDED = {"bl_date", "invoice_date", "packing_date", "invoice_number",
                   "lc_date", "expiry_date", "presentation_date", "lc_number"}
_LINE_HEADER_RE = re.compile(r"(?i)(unit\s*price|price\s*per|qty|quantity)")
_DATE = (r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
         r"|[A-Za-z]+ \d{1,2}[.,]?\s*\d{4}"
         r"|\d{1,2}[\s\-/.][A-Za-z]{3,9}[\s\-/.]?\d{4})")
_ISO_CONT_RE = re.compile(r"\b([A-Z]{4}\d{7})\b")
_VOY_TOKEN_RE = re.compile(r"(?i)\bV[.\-\s]?(\d{3,}[A-Z0-9]*)\b")
_PKG_IN_DESC_RE = re.compile(
    r"(?i)\b(\d+)\s+(WOODEN\s+CRATES|CRATES|CARTONS|CTNS|PACKAGES|PALLETS|BAGS|DRUMS|BOXES)\b")
_PKG_TOTAL_RE = re.compile(
    r"(?i)(?:TOTAL|NUMBER|NO)\s+(?:OF\s+)?(?:PACKAGES|CARTONS|CRATES|CTNS|PALLETS|BAGS|DRUMS|BOXES)[^|\d\n]{0,10}(\d+)")
_WEIGHT_UNIT_RE = re.compile(r"(?i)\b(?:KGS?|KILOGRAMS?|MT|TONS?|TONNES?|LBS?|POUNDS?)\b")
_LABELISH_RE = re.compile(r"(?i)^[A-Z][A-Za-z0-9 /&()#.,'\-]{0,48}:\s*\S")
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
_PARTY_FIELDS = frozenset({"seller_name", "shipper_name", "shipper", "buyer_name",
                           "consignee", "notify_party", "applicant", "beneficiary"})
_HEADER_FRAGMENTS = frozenset({
    "TO THE ORDER", "TO ORDER", "TO THE ORDER OF", "TO ORDER OF",
    "OR ORDER", "(OR ORDER)", "CONSIGNEE (OR ORDER)", "SHIPPER", "EXPORTER",
    "SHIPPER EXPORTER", "SHIPPER / EXPORTER", "APPLICANT", "APPLICANT / BUYER",
    "BUYER", "IMPORTER", "/ BUYER)", "BUYER)", "APPLICANT / BUYER)",
})
_TO_ORDER_PREFIX = ("TO THE ORDER OF", "TO ORDER OF")
_CARRIER_RE = re.compile(r"(?i)\b(?:MAERSK|LINE|SHIPPING|CARRIER|AGENT)\b")
_COMPANY_SUFFIX_RE = re.compile(
    r"(?im)^[ \t]*([A-Z][A-Z0-9 .,&'\-]{2,80}?"
    r"(?:CO\.?,?\s*LTD\.?|INC\.?|LLC|GMBH|B\.V\.|PLC))[ \t]*$")
_PORT_CODE_RE = re.compile(r"\s*\([A-Z]{5}\)\s*")
_CNO_RE = re.compile(r"(?i)c\s*/\s*no")
_CLAUSE_PAREN_RE = re.compile(r"\([^)]*(?:clause|terms|subject\s+to|see)[^)]*\)", re.I)
_TOTAL_ROW_RE = re.compile(r"(?i)^(?:sub)?total\b")
_MARKS_RESIDUE_RE = re.compile(
    r"(?i)^(?:marks?|numbers?|marks?\s*(?:&|and)\s*(?:nos?\.?|numbers?)|&\s*nos?\.?)+[\s:;,-]*")

# v12 pipe/table splitter vocabulary
_LABEL_CELL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 /&()#.,'\-]{1,48}:?$")
_COL_RE = re.compile(
    r"(?i)(weight|cbm|measurement|volume|qty|quantity|price|amount|marks|numbers|"
    r"description|packages|cartons|crates|dimensions?|origin|port|date|container|seal)")
_NUMERIC_HEADER_RE = re.compile(r"(?i)(weight|cbm|measurement|volume|qty|quantity|price|amount)")
_NUMERIC_CELL_RE = re.compile(r"^\s*[0-9][0-9,\.]*\s*(?:KGS?|KG|MT|TONS?|TONNES?|LBS?|POUNDS?|CBM)?\s*$", re.I)
_VALUE_WORDS = {"ALLOWED", "PROHIBITED", "NOT ALLOWED", "PREPAID", "COLLECT",
                "NA", "N/A", "YES", "NO"}
_NUMERIC_FIELDS = frozenset({"gross_weight", "net_weight", "cbm", "total_amount",
                             "lc_amount", "unit_price", "line_amount", "quantity",
                             "number_of_packages", "insurance_amount", "chargeable_weight"})

# v12 SWIFT MT700 (B4: leading indent now tolerated)
_SWIFT_TAG_RE = re.compile(r"(?m)^[ \t]*:(\d{2}[A-Z]?):[ \t]*(.*)$")
_SWIFT_FIELD_MAP = {
    "20": "lc_number", "31C": "lc_date", "31D": "expiry_date", "32B": "lc_amount",
    "43P": "partial_shipment", "43T": "transshipment", "44E": "port_of_loading",
    "44F": "port_of_discharge", "45A": "goods_description", "50": "applicant",
    "59": "beneficiary",
}
_SWIFT_LABEL_CELLS = re.compile(
    r"(?i)^(credit\s+number|transshipment|partial\s+shipments?|date\s+and\s+place\s+of\s+"
    r"expiry|date\s+of\s+issue|period\s+for\s+presentation|applicant|beneficiary|"
    r"description\s+of\s+goods|documents\s+required|port\s+of\s+loading|port\s+of\s+"
    r"discharge|amount|currency\s+code,?\s*amount)$")
# B6: "<BANK> — ISSUE OF A DOCUMENTARY CREDIT" header line.
_LC_ISSUER_HEADER_RE = re.compile(
    r"(?im)^[ \t]*([A-Z][A-Z0-9 .,&'\-]{3,60}?BANK[A-Z0-9 .,&'\-]{0,40}?)[ \t]*"
    r"[—–\-]+\s*ISSUE\s+OF")

_ISO6346_LETTER_VALUES = {
    'A': 10, 'B': 12, 'C': 13, 'D': 14, 'E': 15, 'F': 16, 'G': 17, 'H': 18,
    'I': 19, 'J': 20, 'K': 21, 'L': 23, 'M': 24, 'N': 25, 'O': 26, 'P': 27,
    'Q': 28, 'R': 29, 'S': 30, 'T': 31, 'U': 32, 'V': 34, 'W': 35, 'X': 36,
    'Y': 37, 'Z': 38,
}

# B1: date labels WITHOUT a bare `DATE` alternative (line-start fallback only).
_DATE_LABELS: Tuple[Tuple[str, str], ...] = (
    ("invoice_date", r"INVOICE\s+DATE|DATE\s+OF\s+INVOICE"),
    ("packing_date", r"PACKING\s+(?:LIST\s+)?DATE"),
    ("bl_date", r"CLEAN\s+ON\s+BOARD\s+DATE|SHIPPED\s+ON\s+BOARD\s+DATE|"
                r"ON\s+BOARD\s+DATE|DATE\s+OF\s+SHIPPING|SHIPPING\s+DATE|"
                r"DATE\s+OF\s+ISSUE|B/L\s+DATE|BL\s+DATE|ON\s+BOARD"),
    ("lc_date", r"(?:LC|L/C|CREDIT)\s+DATE|DATE\s+OF\s+ISSUE"),
    ("expiry_date", r"EXPIRY\s+DATE|DATE\s+OF\s+EXPIRY"),
    ("presentation_date", r"PRESENTATION\s+DATE"),
)
_DATE_LINE_FALLBACK = re.compile(r"(?im)^[ \t]*DATE(?![A-Za-z0-9])[.:\s]*" )


def _norm_junk_key(s: str) -> str:
    """Lowercase alnum/&() key with single spaces (header-junk comparison)."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/&() ]", "", str(s or "").lower())).strip()


def _is_fragment(val: Any) -> bool:
    """True when the value is a bare header fragment, never a real field value."""
    up = re.sub(r"\s+", " ", str(val or "").strip().upper()).strip(" :")
    return up in _HEADER_FRAGMENTS


def _is_junk_value(val: Any) -> bool:
    """A: reject headers/boilerplate/empty/punctuation-only; keep valid digits."""
    s = str(val or "").strip()
    if not s:
        return True
    if re.search(r"(?i)(\.(html|htm|pdf|png|jpg|jpeg|txt|csv)|^file://|^[A-Z]:\\|/Users/|/tmp/)", s):
        return True
    low = _norm_junk_key(s)
    stripped_low = re.sub(r"\(.*?\)", "", low).strip()
    stripped_low = re.sub(r"\b(?:kgs|kg|lbs|mt|cbm|cm|m)\b", "", stripped_low).strip()
    if low in _HEADER_JUNK or stripped_low in _HEADER_JUNK:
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


def _clause_ok(line: str) -> bool:
    """Clause guard: value line must not carry LC/UCP clause wording."""
    return not _CLAUSE_RE.search(line or "")


def _clean(t: str) -> str:
    """NFKC-normalise and collapse horizontal whitespace."""
    return re.sub(r"[ \t]+", " ", unicodedata.normalize("NFKC", str(t or "")))


def _num(v: Any) -> Optional[float]:
    """Safe float parse; None on garbage."""
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _to_kg_str(val: str) -> Optional[str]:
    """First numeric token -> 'NNNN.NN'; MT/LB converted to KG."""
    s = str(val or "").strip()
    m = re.search(r"(-?[0-9][0-9,]*\.?[0-9]*)", s)
    if not m:
        return None
    n = _num(m.group(1))
    if n is None:
        return None
    up = s.upper()
    if re.search(r"\b(?:MT|TONS?|TONNES?)\b", up):
        n *= 1000.0
    elif re.search(r"\b(?:LBS?|POUNDS?)\b", up):
        n *= 0.4536
    return f"{n:.2f}"


def _clean_port(val: Optional[str]) -> Optional[str]:
    """Split residual pipe, strip 5-letter UN/LOCODE, collapse whitespace."""
    if not val:
        return None
    v = str(val).split("|", 1)[0]
    v = _PORT_CODE_RE.sub(" ", v)
    v = re.sub(r"\s{2,}", " ", v).strip(" .:;|,-")
    return v or None


def _swift_date(val: str) -> Optional[str]:
    """YYMMDD (261102) -> 2026-11-02; falls back to generic date scan."""
    m = re.search(r"\b(\d{6})\b", str(val or ""))
    if m:
        s = m.group(1)
        yy, mm, dd = int(s[0:2]), int(s[2:4]), int(s[4:6])
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            year = 2000 + yy if yy <= 50 else 1900 + yy
            return f"{year:04d}-{mm:02d}-{dd:02d}"
        return None
    m = re.search(_DATE, str(val or ""))
    return m.group(1) if m else None


def _parse_mt700(text: str) -> Tuple[Dict[str, str], str]:
    """v12: extract SWIFT MT700 tag blocks; return (raw_tags, text_without_tags)."""
    fields: Dict[str, str] = {}
    if not text or not _SWIFT_TAG_RE.search(text):
        return fields, text
    out_lines: List[str] = []
    cur: Optional[str] = None
    buf: List[str] = []

    def flush() -> None:
        nonlocal cur, buf
        if cur is None:
            return
        content = "\n".join(buf).strip()
        cells = [c.strip() for c in content.split("|") if c.strip()]
        while len(cells) > 1 and _SWIFT_LABEL_CELLS.match(cells[0]):
            cells.pop(0)
        val = " ".join(cells).strip()
        val = re.sub(r"(?i)^(credit\s+number|transshipment|partial\s+shipments?|"
                     r"date\s+and\s+place\s+of\s+expiry|date\s+of\s+issue|"
                     r"period\s+for\s+presentation|currency\s+code,?\s*amount)\s*[:\-]?\s*",
                     "", val).strip()
        if val:
            fields[cur] = val
        cur, buf = None, []

    for ln in (text or "").splitlines():
        m = _SWIFT_TAG_RE.match(ln)
        if m:
            flush()
            cur = m.group(1)
            rest = m.group(2).strip()
            buf = [rest] if rest else []
        elif cur is not None:
            buf.append(ln)
        else:
            out_lines.append(ln)
    flush()
    return fields, "\n".join(out_lines)


def _swift_to_canonical(fields: Dict[str, str]) -> Dict[str, str]:
    """Map raw SWIFT tags to canonical fields (YYMMDD converted, 32B split)."""
    out: Dict[str, str] = {}
    for tag, val in (fields or {}).items():
        if tag == "31C":
            d = _swift_date(val)
            if d:
                out["lc_date"] = d
            continue
        if tag == "31D":
            d = _swift_date(val)
            if d:
                out["expiry_date"] = d
            continue
        if tag == "32B":
            m = re.match(r"(?i)^([A-Z]{3})\s*([0-9][0-9,\.]*)", val)
            if m:
                out["currency"] = m.group(1).upper()
                out["lc_amount"] = m.group(2).replace(",", "")
            continue
        if tag == "48":
            d = _swift_date(val)
            if d:
                out["presentation_date"] = d
            continue
        if tag == "46A":
            up = val.upper()
            if "CERTIFICATE OF ORIGIN" in up:
                out["certificate_of_origin"] = "CERTIFICATE OF ORIGIN"
            if "INSPECTION" in up:
                out["inspection_certificate"] = "INSPECTION CERTIFICATE"
            continue
        if tag == "44C":
            continue  # latest-shipment date: intentionally unmapped
        f = _SWIFT_FIELD_MAP.get(tag)
        if f:
            out[f] = val
    return out


def _is_valueish(cell: str) -> bool:
    """A cell that carries data (digits / enum words / inner label:value)."""
    c = (cell or "").strip()
    if not c:
        return False
    if re.search(r"\d", c):
        return True
    if c.upper() in _VALUE_WORDS:
        return True
    if c.upper().startswith(("TO ORDER", "TO THE ORDER")):
        return True
    if ":" in c and not c.endswith(":"):
        return True
    return False


def _pair_ok(header: str, cell: str) -> bool:
    """Column->cell validity; numeric columns require a numeric+unit cell."""
    if not cell or not _is_valueish(cell):
        return False
    if _NUMERIC_HEADER_RE.search(header or ""):
        return bool(_NUMERIC_CELL_RE.match(cell))
    return True


def _expand_pipes(lines: List[str]) -> List[str]:
    """v12: convert every pipe row into clean LABEL: VALUE lines BEFORE regex."""
    out: List[str] = []
    header: List[str] = []
    for ln in lines:
        if "|" not in ln:
            out.append(ln)
            if ln.strip():
                header = []
            continue
        cells = [c.strip() for c in ln.split("|")]
        cells = [c for c in cells if c]
        if not cells:
            continue
        if all(":" in c for c in cells):
            out.extend(cells)
            header = []
            continue
        if len(cells) == 2:
            a, b = cells
            if _LABEL_CELL_RE.match(a.rstrip(":")) and (_is_valueish(b) or not _LABEL_CELL_RE.match(b)):
                out.append(f"{a.rstrip(':')}: {b}")
                header = []
                continue
        if (len(cells) == 3 and _LABEL_CELL_RE.match(cells[0].rstrip(":"))
                and not _is_valueish(cells[1]) and _is_valueish(cells[2])):
            out.append(f"{cells[0].rstrip(':')}: {cells[2]}")
            header = []
            continue
        if (len(cells) >= 2
                and all(_LABEL_CELL_RE.match(c.rstrip(":")) and not _is_valueish(c) for c in cells)
                and any(_COL_RE.search(c) for c in cells)):
            header = [c.rstrip(":") for c in cells]
            continue
        if header and len(cells) == len(header) + 1:
            pairs = [(h, v) for h, v in zip(header, cells[1:]) if _pair_ok(h, v)]
            if pairs:
                out.append(cells[0])
                out.extend(f"{h}: {v}" for h, v in pairs)
                continue
        if header and len(cells) == len(header):
            pairs = [(h, v) for h, v in zip(header, cells) if _pair_ok(h, v)]
            if pairs:
                out.extend(f"{h}: {v}" for h, v in pairs)
                continue
        for c in cells:
            out.append(c)
        header = []
    return out


def _normalize_text(text: str) -> Tuple[str, Dict[str, str]]:
    """SWIFT parse first (tags removed), then pipe/table expansion."""
    swift_raw, rest = _parse_mt700(text or "")
    lines = _expand_pipes((rest or "").splitlines())
    return "\n".join(lines), _swift_to_canonical(swift_raw)


def _canonicalize_value(field: str, val: Any) -> Optional[str]:
    """v12: SINGLE normalization path for deterministic AND Textract values."""
    if val is None:
        return None
    v = str(val).strip()
    if not v:
        return None
    if "|" in v:
        cells = [c.strip() for c in v.split("|") if c.strip()]
        pick: Optional[str] = None
        if field in _NUMERIC_FIELDS:
            for c in cells:
                if re.search(r"\d", c):
                    pick = c
                    break
        v = (pick or (cells[0] if cells else "")).strip()
    if not v or _is_junk_value(v):
        return None
    if field == "hs_code":
        v = _clean_hs(v) or v
    elif field == "container_number":
        v = _clean_container(v) or v
    elif field in ("gross_weight", "net_weight", "chargeable_weight"):
        v = _to_kg_str(v) or v
    elif field == "voyage_number":
        m = _VOY_TOKEN_RE.search(v)
        v = m.group(0).strip() if m else v
    elif field in ("port_of_loading", "port_of_discharge", "place_of_receipt",
                   "place_of_delivery", "airport_of_departure", "airport_of_destination"):
        v = _clean_port(v) or v
    elif field == "incoterms":
        v = re.sub(r"\s{2,}", " ", re.sub(r"[\u00AE\u00A9@]", " ", v)).strip()
    elif field in ("vessel_name",):
        v = _CLAUSE_PAREN_RE.sub(" ", v).strip(" ,;")
    return v or None


def _grab(text: str, label_re: str, join: int = 1, max_scan: int = 3,
          stop_after_re: Optional[str] = None) -> Optional[str]:
    """B: inline value after label, else value on following non-junk line(s)."""
    guarded = r"(?<![A-Za-z0-9])(?:" + label_re + r")(?![A-Za-z0-9])"
    m = re.search(r"(?i)" + guarded + r"[^|\n]{0,20}?[:.\- \t]+([^|\n]{2,160})", text)
    if m:
        v = re.sub(r"(?<![A-Z])\.$", "", m.group(1).strip().lstrip(" .:;|").rstrip(" :;|")).rstrip()
        whole = _norm_junk_key(m.group(0))
        if (v and whole not in _HEADER_JUNK and not _is_junk_value(v)
                and not _is_fragment(v) and not _LABELISH_RE.match(v)):
            return v
    lines = (text or "").splitlines()
    label_line = r"(?im)^[ \t]*" + guarded + r"[ \t]*(?:\([^)\n]*\))?[ \t:]*$"
    for m in re.finditer(label_line, text):
        idx = text.count("\n", 0, m.start()) + 1
        picked: List[str] = []
        for ln in lines[idx: idx + max_scan + 1]:
            s = ln.strip()
            if not s:
                break
            if "|" in s:
                break
            if s.endswith(":") or _norm_junk_key(s) in _HEADER_JUNK:
                break
            if _LABELISH_RE.match(s):
                break
            if _TOTAL_ROW_RE.match(s):
                continue
            if _is_junk_value(s) or (_is_fragment(s)
                                     and not s.upper().startswith(("TO THE ORDER", "TO ORDER"))):
                continue
            picked.append(s)
            if stop_after_re and re.search(stop_after_re, " ".join(picked)):
                break
            if len(picked) >= join:
                break
        if picked:
            return " ".join(picked)
    return None


def _grab_consignee(text: str) -> Optional[str]:
    """To-Order consignee: join 1->4 retry; never return '(OR ORDER)'."""
    lab = r"CONSIGNEE\s*\(?\s*OR\s*ORDER\s*\)?|CONSIGNEE"
    stop = r"(?i)^TO\s+(?:THE\s+)?ORDER\s+OF\s+\S"
    for j in (1, 2, 3, 4):
        v = _grab(text, lab, join=j, max_scan=4, stop_after_re=stop)
        if not v or _is_fragment(v):
            continue
        return v
    return None


def _derive_voyage(vessel: str) -> Optional[str]:
    """Voyage token inside vessel string (MV MAERSK EDINBURGH V.2611W)."""
    m = _VOY_TOKEN_RE.search(vessel or "")
    return m.group(0).strip() if m else None


def _clean_voyage(val: str) -> Optional[str]:
    """Strip vessel/voyage prefixes and legal clauses; require digits."""
    s = _CLAUSE_PAREN_RE.sub(" ", str(val or ""))
    s = re.sub(r"(?i)^\s*(?:MV|M/V|VESSEL|VOYAGE|VOY|NO.?)\s*[:.\s]*", "", s).strip(" .:;")
    if not re.search(r"\d", s):
        return None
    if _is_junk_value(s):
        return None
    return s


def _clean_container(val: str) -> Optional[str]:
    """Strict 11-char ISO 6346 token (size/type suffix stripped)."""
    m = _ISO_CONT_RE.search(str(val or "").upper())
    return m.group(1) if m else None


def _clean_hs(val: str) -> Optional[str]:
    """HS code -> digits only."""
    digits = re.sub(r"\D", "", str(val or ""))
    return digits if digits else None


def _clean_incoterms(text: str) -> Optional[str]:
    """Incoterms term + named place (+ year); registered/copyright marks removed."""
    m = re.search(
        r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*"
        r"([A-Za-z][A-Za-z0-9\s.'-]{2,40}?)?\s*(?:Incoterms|INCOTERMS|\n|$)", text)
    if not m:
        m = re.search(r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b", text)
        if not m:
            return None
        return m.group(1).upper()
    term = m.group(1).upper()
    place = re.sub(r"[\u00AE\u00A9@]", " ", (m.group(2) or "")).strip()
    place = re.sub(r"\s{2,}", " ", place)
    return f"{term} {place}".strip() if place else term


def _clean_goods(val: str) -> Tuple[Optional[str], Dict[str, str]]:
    """Strip HS/FREIGHT/INCOTERMS/MODEL + boilerplate; keep real description."""
    s = str(val or "")
    extra: Dict[str, str] = {}
    if "|" in s or _DESC_BAD_RE.search(s):
        return None, extra
    m = re.search(r"(?i)\bMODEL[.:\s#]*([A-Z0-9-]{3,20})", s)
    if m:
        extra["model_code"] = m.group(1)
    m = re.search(r"(?i)\bHS\s*(?:CODE)?[.:\s#]*([\d][\d.\s-]{3,14})", s)
    if m:
        d = _clean_hs(m.group(1))
        if d:
            extra["hs_code"] = d
        s = re.sub(r"(?i)\bHS\s*(?:CODE)?[.:\s#]*[\d][\d.\s-]{3,14}", " ", s)
    m = re.search(r"(?i)\bFREIGHT\s+(PREPAID|COLLECT)\b", s)
    if m:
        extra["freight_terms"] = m.group(1).upper()
    s = re.sub(r"(?i)\bFREIGHT\s+(PREPAID|COLLECT)\b", " ", s)
    s = re.sub(r"(?i)\bIncoterms[\u00AE\u00A9@]?\s*\d{0,4}", " ", s)
    s = re.sub(r"(?i)\bMODEL[.:\s#]*[A-Z0-9-]{3,20}", " ", s)
    s = re.sub(r"(?i)\bSHIPPER'?S\s+LOAD,?\s+STOW\s+AND\s+COUNT\b", " ", s)
    s = re.sub(r"(?i)\b\d+\s*X\s*\d+[^|\n]*?CONTAINER\b", " ", s)
    s = re.sub(r"(?i)\bSAID\s+TO\s+CONTAIN\b", " ", s)
    s = re.sub(r"(?i)\b\d+\s+WOODEN\s+CRATES?\b", " ", s)
    s = re.sub(r"(?i)\bPACKED\s+IN\b[^|\n]*", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,;-:")
    words = len(s.split())
    if words < 3 or len(s) < 15 or _is_junk_value(s) or _PKG_ONLY_RE.fullmatch(s):
        return None, extra
    if "|" in s or _DESC_BAD_RE.search(s):
        return None, extra
    return s, extra


def _company_like(v: str) -> bool:
    """Clean company string gate for applicant -> buyer_name aliasing."""
    v = (v or "").strip()
    if len(v) <= 3 or "/" in v:
        return False
    if _norm_junk_key(v) in _HEADER_JUNK or _is_fragment(v):
        return False
    up = v.upper()
    if up.startswith(("TO THE ORDER", "TO ORDER")) or "BUYER)" in up:
        return False
    return True


def _extract_targeted(text: str) -> Dict[str, str]:
    """C: field-specific extraction over SWIFT-parsed, pipe-expanded text."""
    expanded, swift = _normalize_text(text)
    raw: Dict[str, str] = {}

    def put(field: str, val: Optional[str]) -> None:
        v = _canonicalize_value(field, val)
        if not v:
            return
        if field in _PARTY_FIELDS:
            up = v.upper()
            if _is_fragment(v):
                return
            if field != "consignee" and up.startswith(("TO THE ORDER", "TO ORDER")):
                return
        if field == "marks_and_numbers" and _MARKS_BAD_RE.search(v):
            return
        if field == "goods_description" and (_DESC_BAD_RE.search(v)
                                             or _PKG_ONLY_RE.fullmatch(v)):
            return
        if field not in raw:
            raw[field] = v

    # v12: SWIFT fields are authoritative for LC; regex may only fill gaps.
    for f, v in swift.items():
        put(f, v)

    # B2: combined BENEFICIARY/EXPORTER label first so value never starts "/".
    put("seller_name", _grab(expanded,
        r"SHIPPER\s*/?\s*EXPORTER|BENEFICIARY\s*/?\s*EXPORTER|SELLER|EXPORTER|"
        r"BENEFICIARY|SENDER|SHIPPER"))
    put("shipper_name", raw.get("seller_name"))
    put("buyer_name", _grab(
        expanded,
        r"TO\s*\(\s*APPLICANT\s*/\s*BUYER\s*\)"
        r"|TO\s*\(?\s*APPLICANT\s*/?\s*BUYER\s*\)?"
        r"|APPLICANT\s*/?\s*BUYER|BILL\s+TO|RECEIVER|SOLD\s+TO|BUYER|IMPORTER", join=2))
    put("consignee", _grab_consignee(expanded))
    cons = raw.get("consignee", "")
    if cons.upper().startswith(_TO_ORDER_PREFIX):
        raw["consignee_to_order"] = cons
        bank = re.sub(r"(?i)^to\s+(?:the\s+)?order\s+of\s*", "", cons).strip(" .:;,-")
        if bank:
            raw["issuing_bank"] = bank
            raw["to_order_of"] = bank
    put("notify_party", _grab(expanded, r"NOTIFY\s*PARTY\s*/?\s*ADDRESS?|NOTIFY\s*PARTY", join=2))
    put("seller_address", _grab(expanded, r"(?:SELLER|EXPORTER|SHIPPER)\s+ADDRESS", join=2))
    put("buyer_address", _grab(expanded, r"(?:BUYER|IMPORTER|CONSIGNEE)\s+ADDRESS", join=2))
    put("seller_contact", _grab(expanded, r"(?:SELLER|EXPORTER)\s+(?:CONTACT|TEL|PHONE|EMAIL)"))
    put("applicant", _grab(expanded, r"APPLICANT\b(?!\s*/)"))
    put("beneficiary", _grab(expanded, r"BENEFICIARY\s*/?\s*EXPORTER|BENEFICIARY"))
    put("issuing_bank", _grab(expanded, r"ISSUING\s+BANK") or raw.get("issuing_bank"))
    # B6: LC header "<BANK> — ISSUE OF A DOCUMENTARY CREDIT".
    if not raw.get("issuing_bank"):
        m = _LC_ISSUER_HEADER_RE.search(expanded)
        if m:
            put("issuing_bank", m.group(1).strip())

    for fld, lab in (("invoice_number", r"INVOICE\s*(?:NO|NUMBER|NUM|#)"),
                     ("bl_number", r"(?:B/L|BILL\s+OF\s+LADING)\s*(?:NO|NUMBER|#)"),
                     ("lc_number", r"(?:L/C|LC|CREDIT)\s*(?:NO|NUMBER|#)"),
                     ("awb_number", r"(?:AWB|AIR\s+WAYBILL)\s*(?:NO|NUMBER|#)"),
                     ("bl_invoice_ref", r"(?:B/L|BL)\s+(?:INVOICE|REF)")):
        m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + lab + r")(?![A-Za-z0-9])"
                      r"[.:\s#]*([A-Z0-9][A-Z0-9\-_/]{2,})", expanded)
        if m and (fld not in _CLAUSE_GUARDED or _clause_ok(m.group(0))):
            put(fld, m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])SEAL\s*(?:NO|NUMBER|#)?(?![A-Za-z0-9])"
                  r"[.:\s#]*([A-Z0-9\-]{3,20})", expanded)
    if m:
        put("seal_number", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:CONTAINER|CNTR|CONT)\s*(?:NO|NUMBER|#)?"
                  r"(?![A-Za-z0-9])[.:\s#]*([A-Z]{4}\d{7})", expanded)
    if m:
        put("container_number", m.group(1))
    elif _ISO_CONT_RE.search(expanded):
        put("container_number", _ISO_CONT_RE.search(expanded).group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:AWB|AIR\s+WAYBILL)(?![A-Za-z0-9])"
                  r"[.:\s#]*(\d{3}-?\d{8})", expanded)
    if m:
        put("awb_number", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:MAWB|MASTER\s+AIR\s+WAYBILL)(?![A-Za-z0-9])"
                  r"[.:\s#]*([\d][\d\- ]{8,})", expanded)
    if m:
        put("mawb_number", m.group(1).strip())
    m = re.search(r"(?i)(?<![A-Za-z0-9])HAWB(?![A-Za-z0-9])[.:\s#]*([\d][\d\- ]{6,})", expanded)
    if m:
        put("hawb_number", m.group(1).strip())

    ves = _grab(expanded, r"VESSEL\s*/?\s*VOYAGE|OCEAN\s+VESSEL|VESSEL|M/V|MV")
    if ves:
        ves = _CLAUSE_PAREN_RE.sub(" ", ves)
        ves = re.sub(r"(?i)^\s*(?:VESSEL|VOYAGE)\s*[:.]?\s*", "", ves).strip()
        put("vessel_name", ves)
    voy = _grab(expanded, r"VOYAGE\s*(?:NO|#)?|VOY")
    voy = _clean_voyage(voy or "")
    if not voy and raw.get("vessel_name"):
        voy = _derive_voyage(raw["vessel_name"])
    if voy:
        m_voy = _VOY_TOKEN_RE.search(voy)
        if m_voy:
            voy = m_voy.group(0).strip()
        if re.search(r"\d", voy) and voy.upper() not in _PARTY_VOYAGE_JUNK:
            raw["voyage_number"] = voy
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:FLIGHT|FLT)\s*(?:NO)?(?![A-Za-z0-9])"
                  r"[.:\s#]*([A-Z0-9]{2,10})", expanded)
    if m:
        put("flight_number", m.group(1))

    # B1: labelled dates first; bare `DATE` only as a LINE-START fallback.
    for fld, lab in _DATE_LABELS:
        m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + lab + r")(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
        if not m and fld in ("invoice_date", "packing_date"):
            m = re.search(r"(?im)^[ \t]*DATE(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
        if m and (fld not in _CLAUSE_GUARDED or _clause_ok(m.group(0))):
            put(fld, m.group(1) if m.lastindex else m.group(0))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:CLEAN\s+ON\s+BOARD|SHIPPED\s+ON\s+BOARD|ON\s+BOARD)"
                  r"(?:\s+DATE)?(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
    if m:
        put("clean_on_board_date", m.group(1) if m.lastindex else m.group(0))
        if not raw.get("bl_date"):
            raw["bl_date"] = raw["clean_on_board_date"]
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:EXECUTED|ISSUE|FLIGHT)\s+DATE(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
    if m:
        put("executed_date", m.group(1) if m.lastindex else m.group(0))

    pol = _grab(expanded, r"PORT\s+OF\s+LOADING\s*(?:\(POL\))?|POL")
    if not pol:
        pol = _grab(expanded, r"PLACE\s+OF\s+RECEIPT")
    put("port_of_loading", pol)
    pod = _grab(expanded, r"PORT\s+OF\s+DISCHARGE\s*(?:\(POD\))?|POD")
    if not pod:
        pod = _grab(expanded, r"PLACE\s+OF\s+DELIVERY|FINAL\s+DESTINATION")
    put("port_of_discharge", pod)
    put("airport_of_departure", _grab(expanded, r"AIRPORT\s+OF\s+DEPARTURE|DEPARTURE\s+AIRPORT"))
    put("airport_of_destination", _grab(expanded, r"AIRPORT\s+OF\s+DESTINATION|DESTINATION\s+AIRPORT"))
    co = _grab(expanded, r"COUNTRY\s+OF\s+ORIGIN|ORIGIN|MADE\s+IN")
    if co and len(co.split()) <= 5 and not re.search(r"(?i)subject to|goods are not", co):
        put("country_of_origin", co)
    put("destination_country", _grab(expanded, r"COUNTRY\s+OF\s+DESTINATION|DESTINATION\s+COUNTRY"))

    def _extract_weight(label_re: str) -> Optional[str]:
        val = _grab(expanded, label_re)
        if not val or re.search(r"\bCBM\b", val, re.I):
            return None
        kg_val = _to_kg_str(val)
        if not kg_val:
            return None
        if _WEIGHT_UNIT_RE.search(val):
            return kg_val
        try:
            if float(kg_val) < 100:
                return None
        except ValueError:
            return None
        if re.search(r"[A-Za-z]{4,}", val):
            return None
        return kg_val

    gw = _extract_weight(r"GROSS\s+WEIGHT|G\.?W\.?")
    if gw:
        put("gross_weight", gw)
    nw = _extract_weight(r"NET\s+WEIGHT|N\.?W\.?")
    if nw:
        put("net_weight", nw)
    wu = re.search(r"(?i)(?<![A-Za-z0-9])(KGS|KG|MT|TONS|LBS)(?![A-Za-z0-9])", expanded)
    if wu:
        put("weight_unit", wu.group(1).upper())
    cb = _grab(expanded, r"CBM|CUBIC\s+MET(?:RE|ER)S?|MEASUREMENT|VOLUME")
    if cb:
        n = _num(re.sub(r"(?i)\s*cbm$", "", cb))
        if n is not None:
            put("cbm", f"{n:.2f}")
    pk = None
    m = _PKG_TOTAL_RE.search(expanded)
    if m:
        pk = m.group(1)
    if not pk:
        m = _PKG_IN_DESC_RE.search(expanded)
        if m:
            pk = m.group(1)
    if not pk:
        m = re.search(r"(?i)\b(\d+)\s+(?:UNITS|PCS)\b", expanded)
        if m and re.search(r"(?i)WOODEN\s+CRATES|CRATES|CARTONS", expanded):
            pk = m.group(1)
    if pk:
        raw["number_of_packages"] = pk
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:QUANTITY|QTY|TOTAL\s+QTY)(?![A-Za-z0-9])"
                  r"[.:\s]*(\d[\d,]*)", expanded)
    if m:
        put("quantity", m.group(1))

    # B3: never overwrite a SWIFT-pre-seeded goods_description.
    gd = _grab(expanded, r"DESCRIPTION\s+OF\s+GOODS\s*(?:AND\s+PACKAGES)?|GOODS\s+DESCRIPTION|COMMODITY", join=3)
    if gd and "|" not in gd and not _DESC_BAD_RE.search(gd):
        cleaned, extra = _clean_goods(gd)
        if cleaned and "goods_description" not in raw:
            raw["goods_description"] = cleaned
        for k, v in extra.items():
            put(k, v)
    mk = _grab(expanded, r"MARKS?\s*(?:AND|&|/)?\s*(?:NUMBERS?|NO\.?)|SHIPPING\s+MARKS|MARKS", join=2)
    if mk:
        mk = _MARKS_RESIDUE_RE.sub("", mk.strip()).strip()
        put("marks_and_numbers", mk)
    hs = _grab(expanded, r"HS\s*(?:CODE)?|H\.?S\.?|HTS")
    if hs:
        put("hs_code", hs)
    # B5: Incoterm may live inside the SWIFT :45A: description.
    inc = _clean_incoterms(expanded) or _clean_incoterms(raw.get("goods_description", ""))
    if inc:
        raw["incoterms"] = inc
    m = re.search(r"(?i)FREIGHT\s+(PREPAID|COLLECT|PAYABLE\s+AT\s+DESTINATION)", expanded)
    if m:
        put("freight_terms", m.group(1).upper())

    m = re.search(
        r"(?i)(?:TOTAL\s+(?:AMOUNT|VALUE|CIF|FOB|INVOICE\s+VALUE)|GRAND\s+TOTAL|AMOUNT\s+DUE)"
        r"[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("total_amount", m.group(1))
    m = re.search(r"(?i)(?:LC|L/C)\s+(?:AMOUNT|VALUE)[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("lc_amount", m.group(1))
    m = re.search(r"(?i)UNIT\s+PRICE[^|\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("unit_price", m.group(1))
    m = re.search(r"(?i)LINE\s+(?:AMOUNT|TOTAL|VALUE)[^|\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("line_amount", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])CURRENCY(?![A-Za-z0-9])[.:\s]*([A-Z]{3})", expanded)
    if m:
        put("currency", m.group(1).upper())
    else:
        m = re.search(r"\b(USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\b", expanded)
        if m:
            put("currency", m.group(1))

    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:NUMBER\s+OF\s+ORIGINALS?|ORIGINALS?)(?![A-Za-z0-9])"
                  r"[^|\n]{0,20}?[:.\s]*([^|\n]{1,20})", expanded)
    if m:
        v = m.group(1).strip()
        pm = re.search(r"\((\d+)\)", v)
        if pm:
            v = pm.group(1)
        else:
            v = _NUM_WORD.get(v.split()[0].upper(), v)
        put("number_of_originals", v)
    m = re.search(r"(?i)PARTIAL\s+SHIPMENTS?\s*[:.]?\s*(ALLOWED|PROHIBITED|NOT\s+ALLOWED)", expanded)
    if m:
        put("partial_shipment", m.group(1).upper())
    m = re.search(r"(?i)TRANSSHIP?MENT\s*[:.]?\s*(ALLOWED|PROHIBITED|NOT\s+ALLOWED)", expanded)
    if m:
        put("transshipment", m.group(1).upper())
    m = re.search(r"(?i)INSUR(?:ANCE|ED)\s+(?:AMOUNT|VALUE|COVER)[^|\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("insurance_amount", m.group(1))
    m = re.search(r"(?i)INSUR(?:ANCE|ED)\s+(?:COVER|RATIO)[^|\d\n]{0,10}(\d{2,3})\s*%", expanded)
    if m:
        put("insurance_ratio", m.group(1))
    put("signed_by", _grab(expanded, r"FOR\s+AND\s+ON\s+BEHALF\s+OF|SIGNED\s+BY|AS\s+AGENT|"
                                     r"ISSUED\s+BY|SIGNED\s+FOR\s+THE\s+CARRIER|AUTHORIZED\s+SIGNATORY"))
    if re.search(r"(?i)CLEAN\s+ON\s+BOARD", expanded):
        raw["clean_on_board"] = "CLEAN ON BOARD"
    if re.search(r"(?i)CHARTER\s+PARTY", expanded):
        raw["charter_party"] = "CHARTER PARTY"
    if re.search(r"(?i)ENDORSED|ENDORSEMENT", expanded):
        raw["endorsement"] = "ENDORSED"
    if re.search(r"(?i)CERTIFICATE\s+OF\s+ORIGIN", expanded):
        raw["certificate_of_origin"] = "CERTIFICATE OF ORIGIN"
    if re.search(r"(?i)INSPECTION\s+CERTIFICATE", expanded):
        raw["inspection_certificate"] = "INSPECTION CERTIFICATE"
    if re.search(r"(?i)AMENDMENT", expanded):
        raw["amendments"] = "AMENDMENT"
    m = re.search(r"(?i)\bMODEL[.:\s#]*([A-Z0-9\-]{3,20})", expanded)
    if m:
        put("model_code", m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?\s*[xX\u00D7]\s*\d+(?:\.\d+)?\s*[xX\u00D7]\s*\d+(?:\.\d+)?)", expanded)
    if m:
        put("dimensions", m.group(1))

    if not raw.get("seller_name"):
        for k in ("beneficiary", "shipper_name", "shipper"):
            if raw.get(k):
                raw["seller_name"] = raw[k]
                break
    if not raw.get("buyer_name"):
        v = raw.get("applicant", "")
        if v and _company_like(v):
            raw["buyer_name"] = v
    if raw.get("consignee_to_order") and not raw.get("consignee"):
        raw["consignee"] = raw["consignee_to_order"]
    return raw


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
                       "freight_terms", "to_order_of", "consignee_to_order",
                       "issuing_bank", "clean_on_board", "clean_on_board_date",
                       "endorsement", "charter_party", "signed_by", "shipper",
                       "number_of_originals", "place_of_receipt", "place_of_delivery"},
    "AIR_WAYBILL": {"awb_number", "flight_number", "airport_of_departure",
                    "airport_of_destination", "number_of_originals", "signed_by",
                    "mawb_number", "hawb_number", "transport_doc_number",
                    "executed_date", "flight_date", "chargeable_weight",
                    "clean_on_board_date"},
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


def _emit(level: int, source: str, conf: float, reason: str, msg: str) -> None:
    """Mandated log line: source, confidence, decision_reason."""
    logger.log(level, "[extractor] source=%s confidence=%.2f decision_reason=%s | %s",
               source, conf, reason, msg)


def _iso6346_ok(cn: str) -> bool:
    """ISO 6346 shape + check-digit validation (official letter table)."""
    cn = re.sub(r"[^A-Z0-9]", "", (cn or "").upper())
    if len(cn) != 11:
        return False
    if not re.fullmatch(r"[A-Z]{4}\d{7}", cn):
        return False
    vals: List[int] = []
    for ch in cn[:10]:
        if ch.isdigit():
            vals.append(int(ch))
        else:
            vals.append(_ISO6346_LETTER_VALUES.get(ch, 0))
    total = sum(v * (2 ** i) for i, v in enumerate(vals))
    return (total % 11 % 10) == int(cn[10])


def _sanity(field: str, value: Any, conf: float) -> Tuple[float, Optional[str]]:
    """Field-level sanity bands; returns (confidence, warning|None)."""
    if value is None:
        return 0.0, None
    sv = str(value).strip()
    if _is_junk_value(sv):
        return 0.0, "header/junk value"
    if field in {"total_amount", "lc_amount", "insurance_amount", "freight_amount",
                 "unit_price", "line_amount"}:
        n = _num(sv)
        if n is None or not (0 < n < 100_000_000):
            return 0.3, "unrealistic amount"
    if field in {"invoice_date", "bl_date", "packing_date", "lc_date", "expiry_date",
                 "presentation_date", "clean_on_board_date", "executed_date", "flight_date"}:
        m = re.search(r"\d{4}", sv)
        if not m or not (2000 <= int(m.group(0)) <= 2030):
            return 0.4, "date out of range"
    if field == "currency" and not re.fullmatch(r"[A-Z]{3}", sv.upper()):
        return 0.5, "currency not ISO3"
    if field == "container_number":
        c = _clean_container(sv)
        if not c or not _iso6346_ok(c):
            return 0.5, "container ISO6346 invalid"
    if field == "hs_code" and not re.fullmatch(r"\d{4,10}", re.sub(r"\D", "", sv)):
        return 0.5, "hs format invalid"
    if field == "voyage_number" and not re.search(r"\d", sv):
        return 0.0, "voyage without digits"
    return conf, None


def _deterministic(text: str, doc_type: str, conf: float, ocr: bool = False
                   ) -> Dict[str, Dict[str, Any]]:
    """Type-gated, junk-filtered extraction from normalized text."""
    allowed = _COMMON_FIELDS | _DOC_TYPE_SPECIFIC.get(doc_type, set())
    out: Dict[str, Dict[str, Any]] = {}
    for field, value in _extract_targeted(text).items():
        if field not in allowed or _is_junk_value(value):
            continue
        c, warn = (_sanity(field, value, conf) if ocr else (conf, None))
        if c < _DROP_BELOW:
            continue
        out[field] = {"value": value, "confidence": round(c, 2),
                      "source": "deterministic_textract" if ocr else "deterministic",
                      "source_snippet": value[:120],
                      **({"ocr": True} if ocr else {}),
                      **({"validation_warning": warn} if warn else {})}
    return out


def _math_check(fields: Dict[str, Dict[str, Any]], text: str, doc_type: str = "INVOICE"
                ) -> Dict[str, Any]:
    """Step-6 math sanity: invoice line math, weight order, cbm sign, ISO checksum."""
    issues: List[str] = []
    get = lambda f: _num(fields.get(f, {}).get("value"))
    total, gw, nw, cbm = get("total_amount"), get("gross_weight"), get("net_weight"), get("cbm")
    line_sum = 0.0
    if doc_type == "INVOICE" and _LINE_HEADER_RE.search(text or ""):
        lines = re.findall(r"(\d[\d,]*\.?\d*)\s*\|\s*([0-9,]+\.?\d*)\s*\|\s*([0-9,]+\.?\d*)", text)
        for q, u, a in lines:
            qn, un, an = _num(q), _num(u), _num(a)
            if qn and un and an and abs(qn * un - an) > 0.01 * max(an, 1):
                issues.append("qty*unit != line_amount")
            if an:
                line_sum += an
        if lines and total and abs(line_sum - total) > 0.01 * max(total, 1):
            issues.append("sum(lines) != total_amount")
    if gw is not None and nw is not None and nw > gw:
        issues.append("net_weight > gross_weight")
    if cbm is not None and cbm <= 0:
        issues.append("cbm <= 0")
    cn = fields.get("container_number", {}).get("value")
    if cn and not _iso6346_ok(str(cn)):
        issues.append("container checksum invalid")
    return {"ok": not issues, "line_sum": round(line_sum, 2), "total": total, "issues": issues}


def _ai_text(text: str, missing: List[str], expected: str, deadline: float) -> Dict[str, Dict[str, Any]]:
    """Generative gap-fill disabled (Textract migration); logs and returns {}."""
    if missing:
        _emit(logging.INFO, "ai_disabled", 0.0,
              "generative AI disabled (AWS Textract migration); no gap-fill call",
              f"type={expected} missing={len(missing)}")
    return {}


def _ingest_textract(vision_fields: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """v12: reuse adapter fields through the SAME canonicalizer as digital."""
    out: Dict[str, Dict[str, Any]] = {}
    for f, v in (vision_fields or {}).items():
        if f in _META_KEYS or not isinstance(v, dict) or v.get("value") is None:
            continue
        if f not in _CANON_SET:
            continue
        val = _canonicalize_value(f, v["value"])
        if not val:
            continue
        if f in _PARTY_FIELDS and _is_fragment(val):
            continue
        if f in _PARTY_FIELDS and f != "consignee" \
                and val.upper().startswith(("TO THE ORDER", "TO ORDER")):
            continue
        if f == "marks_and_numbers" and _MARKS_BAD_RE.search(val):
            continue
        if f == "goods_description" and (_DESC_BAD_RE.search(val) or _PKG_ONLY_RE.fullmatch(val)):
            continue
        conf = min(_OCR_MAX, float(v.get("confidence", 0.0) or 0.0))
        conf, warn = _sanity(f, val, conf)
        if conf < _DROP_BELOW:
            continue
        out[f] = {"value": val, "confidence": round(conf, 2),
                  "source": str(v.get("source") or "aws_textract"),
                  "source_snippet": str(v.get("source_snippet", ""))[:120],
                  **({"validation_warning": warn} if warn else {})}
    return out


def _merge(det: Dict[str, Dict[str, Any]], tex: Dict[str, Dict[str, Any]], ocr_text: bool
           ) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """D: digital deterministic wins; on OCR, confidence bands decide conflicts."""
    merged: Dict[str, Dict[str, Any]] = {}
    review: List[str] = []
    for field in set(det) | set(tex):
        d = det.get(field)
        t = tex.get(field)
        if d and (_is_junk_value(d["value"]) or d["confidence"] < _DROP_BELOW):
            d = None
        if t and (_is_junk_value(t["value"]) or t["confidence"] < _DROP_BELOW):
            t = None
        if not d and not t:
            continue
        if not ocr_text:
            if d:
                merged[field] = d
            elif t:
                merged[field] = t
            if d and t and str(t["value"]) != str(d["value"]):
                review.append(field)
            continue
        if d and not t:
            merged[field] = d
            if d["confidence"] < _REVIEW_BELOW:
                review.append(field)
            continue
        if t and not d:
            merged[field] = t
            if t["confidence"] < _REVIEW_BELOW:
                review.append(field)
            continue
        dv, tv = str(d["value"]), str(t["value"])
        if dv == tv:
            merged[field] = d if d["confidence"] >= t["confidence"] else t
            if merged[field]["confidence"] < _REVIEW_BELOW:
                review.append(field)
            continue
        review.append(field)
        dc, tc = d["confidence"], t["confidence"]
        if dc > tc + 0.05:
            merged[field] = d
            _emit(logging.INFO, "deterministic_textract", dc,
                  "higher-confidence deterministic wins over Textract", field)
        elif tc >= 0.85:
            merged[field] = t
            _emit(logging.INFO, "aws_textract", tc,
                  "Textract authoritative over OCR regex", field)
        elif dc >= 0.85:
            merged[field] = d
            _emit(logging.INFO, "deterministic_textract", dc,
                  "only side above review band", field)
        elif dc > tc:
            merged[field] = d
            _emit(logging.INFO, "deterministic_textract", dc,
                  "higher-confidence deterministic wins conflict", field)
        else:
            merged[field] = t
            _emit(logging.INFO, "aws_textract", tc,
                  "conflict within margin; Textract kept", field)
        if merged[field]["confidence"] < _REVIEW_BELOW and field not in review:
            review.append(field)
    return merged, review


def _alias_fields(merged: Dict[str, Dict[str, Any]], doc_type: str,
                  text: str = "") -> Dict[str, Dict[str, Any]]:
    """Deterministic presence aliases; never downgrade a real value."""
    def cp(dst: str, src: str) -> None:
        if dst not in merged and src in merged:
            merged[dst] = dict(merged[src])

    cons_val = str(merged.get("consignee", {}).get("value", ""))
    ship_val = str(merged.get("seller_name", {}).get("value", ""))
    notify_val = str(merged.get("notify_party", {}).get("value", ""))
    _POINTERS = ("SAME AS CONSIGNEE", "AS PER CONSIGNEE", "SEE CONSIGNEE",
                 "SAME AS ABOVE", "SAME AS NOTIFY", "AS PER NOTIFY", "SAME AS SHIPPER")
    for fld in ("buyer_name", "notify_party", "seller_name", "shipper_name"):
        cur = str(merged.get(fld, {}).get("value", "")).strip().upper()
        if cur not in _POINTERS:
            continue
        target = cons_val if ("CONSIGNEE" in cur or cur == "SAME AS ABOVE") else \
            (notify_val or cons_val) if "NOTIFY" in cur else ship_val
        if target:
            entry = dict(merged.get(fld, {}))
            entry["value"] = target
            entry["source"] = str(entry.get("source", "deterministic")) + ":deref"
            merged[fld] = entry

    if doc_type == "BILL_OF_LADING":
        cp("shipper", "shipper_name")
        cp("shipper", "seller_name")
        cp("consignee", "consignee_to_order")
        sh = str(merged.get("shipper", {}).get("value", ""))
        if sh.upper().startswith(("TO THE ORDER", "TO ORDER")) and "seller_name" in merged:
            merged["shipper"] = dict(merged["seller_name"])
    if doc_type == "INVOICE":
        cp("seller_name", "beneficiary")
        cp("seller_name", "shipper_name")
        if "buyer_name" not in merged and "applicant" in merged:
            av = str(merged["applicant"].get("value", ""))
            if _company_like(av):
                merged["buyer_name"] = dict(merged["applicant"])
    if doc_type == "AIR_WAYBILL":
        cp("port_of_loading", "airport_of_departure")
        cp("port_of_discharge", "airport_of_destination")
        cp("transport_doc_number", "mawb_number")
        cp("transport_doc_number", "hawb_number")
        cp("transport_doc_number", "awb_number")
        cp("bl_number", "transport_doc_number")
        cp("flight_date", "executed_date")
        cp("bl_date", "executed_date")
        cp("bl_date", "flight_date")
        cp("seller_name", "shipper_name")
        cp("buyer_name", "consignee")
    if doc_type in ("PACKING_LIST", "INVOICE") and "seller_name" not in merged:
        sb = str(merged.get("signed_by", {}).get("value", ""))
        sb = re.sub(r"(?i)^(for\s+and\s+on\s+behalf\s+of|signed\s+by|as\s+agent|issued\s+by|"
                    r"signed\s+for\s+the\s+cARRIER|authorized\s+signatory)\s*[:.]?\s*", "", sb).strip()
        if sb and _company_like(sb) and not _CARRIER_RE.search(sb):
            entry = dict(merged["signed_by"])
            entry["value"] = sb
            merged["seller_name"] = entry
        else:
            m = _COMPANY_SUFFIX_RE.search(text[:1000])
            if m:
                cand = m.group(1).strip()
                if _company_like(cand) and not _CARRIER_RE.search(cand):
                    merged["seller_name"] = {"value": cand, "confidence": 0.80,
                                             "source": "deterministic_heading",
                                             "source_snippet": cand[:120]}
    if doc_type in ("PACKING_LIST", "BILL_OF_LADING"):
        cp("shipper_name", "seller_name")
    if doc_type == "PACKING_LIST":
        cp("seller_name", "shipper_name")
    return merged


def _reject(doc_type: str, expected: str, reason: str, action: str = "reject",
            ocr_text: bool = False, textract_called: bool = False) -> Dict[str, Any]:
    """Slot-guard / LC-count short-circuit result (never raises)."""
    _emit(logging.WARNING, "slot-guard", 0.0, reason,
          f"Expected: {expected} | Detected: {doc_type}")
    return {"document_type": doc_type, "_document_type": doc_type, "transport_mode": "UNKNOWN",
            "_transport_mode": "UNKNOWN", "fields": {},
            "_slot_mismatch": {"value": True, "action": action},
            "_pipeline": {"path": ["slot-mismatch:short-circuit"],
                          "math": {"ok": True, "line_sum": 0.0, "total": None, "issues": []},
                          "coverage": 0.0, "extraction_confidence": 0.0,
                          "detection_confidence": 0.0, "vision_called": textract_called,
                          "textract_called": textract_called, "lc_enabled": False,
                          "ocr_text": ocr_text, "text_confidence": 0.0, "ocr_cap": 0.0,
                          "elapsed": 0.0},
            "_review_required": True, "_review_fields": ["slot_mismatch"],
            "_human_review": False, "confidence_avg": 0.0}


def extract_document(file_bytes: bytes = b"", path: str = "", mime_type: str = "",
                     local_text: str = "", is_scanned: bool = False,
                     expected_doc_type: str = "INVOICE", slot: str = "invoice",
                     parsed: Optional[Dict[str, Any]] = None,
                     lc_active: Optional[bool] = None,
                     present_types: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Extraction-only, type-gated, slot-guarded, junk-safe, OCR-capped, never-raise."""
    t0 = time.monotonic()
    expected = (expected_doc_type or "INVOICE").strip().upper()
    try:
        if parsed is None:
            parsed = {} if _parser is None else _parser.extract_text_any(path, expected)
        if not isinstance(parsed, dict):
            parsed = {}
        text = _clean(parsed.get("text") or local_text or "")
        detection = parsed.get("detection") or {}
        if not isinstance(detection, dict):
            detection = {}
        vision_fields = parsed.get("vision_fields") or {}
        if not isinstance(vision_fields, dict):
            vision_fields = {}
        if not detection and vision_fields:
            v_doc = str(vision_fields.get("document_type") or "UNKNOWN").upper()
            v_mis = bool(vision_fields.get("_slot_mismatch", False))
            if expected:
                v_mis = v_mis or v_doc not in ("UNKNOWN", expected)
            detection = {"detected_type": v_doc, "slot_mismatch": v_mis,
                         "action": "reject" if v_mis else "accept",
                         "detection_confidence": 0.85}
        vision_called = bool(parsed.get("vision_called")) or bool(vision_fields)
        textract_called = bool(parsed.get("textract_called")) or bool(vision_fields)
        if not detection and len(text) > 40 and _detect_type is not None:
            try:
                detection = _detect_type(text, expected) or {}
            except Exception as e:
                _emit(logging.WARNING, "detector", 0.0, f"detector fallback failed: {e}", expected)
        scanned = bool(parsed.get("is_scanned", is_scanned))
        detected = str(detection.get("detected_type") or "UNKNOWN").upper()
        action = detection.get("action", "accept")
        slot_mismatch = (bool(detection.get("slot_mismatch")) or action == "reject"
                         or bool(vision_fields.get("_slot_mismatch", False)))
        ocr_text = bool(parsed.get("_ocr_text")) or scanned
        text_conf = float(parsed.get("_text_confidence") or 0.0)
        if slot_mismatch:
            return _reject(detected, expected, "slot mismatch; extraction short-circuited",
                           ocr_text=ocr_text, textract_called=textract_called)
        unknown = detected == "UNKNOWN"
        doc_type = "UNKNOWN" if unknown else detected
        if present_types is not None:
            lc_enabled = "LETTER_OF_CREDIT" in {str(t).upper() for t in present_types}
        elif lc_active is not None:
            lc_enabled = bool(lc_active)
        else:
            lc_enabled = doc_type == "LETTER_OF_CREDIT"
        if doc_type == "LETTER_OF_CREDIT" and not lc_enabled:
            return _reject(doc_type, expected, "LC present but shipment has no LC slot (3-doc mode)",
                           ocr_text=ocr_text, textract_called=textract_called)
        det_conf = (max(0.0, min(_OCR_MAX, text_conf - 0.02)) if text_conf > 0
                    else (_OCR_UNKNOWN_CONF if ocr_text else _DIGITAL_CONF))
        if not ocr_text:
            det_conf = _DIGITAL_CONF
        _emit(logging.INFO, "parser",
              float(parsed.get("extraction_confidence", parsed.get("confidence", 0.0)) or 0.0),
              "parser consumed; no re-parse, no re-OCR",
              f"Slot: {slot} | Text: {len(text)} chars | Scanned: {scanned} | Type: {doc_type} "
              f"| ocr={ocr_text} det_cap={det_conf:.2f}")
        det = _deterministic(text, doc_type, det_conf, ocr_text) if len(text) > 40 else {}
        required = _CORE_REQUIRED if unknown else REQUIRED.get(doc_type, _CORE_REQUIRED)
        filled = sum(1 for f in required if f in det)
        coverage = 100.0 * filled / max(1, len(required))
        path_log = ["scanned:textract" if scanned else "digital:text", "deterministic:type-gated"]
        tex = _ingest_textract(vision_fields) if vision_fields else {}
        if tex:
            path_log.append("textract:reused")
            _emit(logging.INFO, "aws_textract", min(_OCR_MAX, text_conf or 0.85),
                  "reused adapter fields; junk-filtered; no second OCR",
                  f"Deterministic: {filled}/{len(required)} ({coverage:.0f}%) | textract={len(tex)}")
        elif unknown:
            path_log.append("ai:disabled-unknown-type")
        elif coverage >= 90:
            path_log.append("ai:disabled-coverage-ok")
        else:
            missing = [f for f in required if f not in det]
            _ai_text(text, missing, doc_type, t0 + TOTAL_BUDGET)
            path_log.append("ai:disabled")
        merged, review = _merge(det, tex, ocr_text)
        merged = _alias_fields(merged, doc_type, text)
        math = _math_check(merged, text, doc_type)
        if not math["ok"]:
            review.extend(math["issues"])
        review.extend(f for f, i in merged.items() if i["confidence"] < _REVIEW_BELOW)
        if unknown:
            review.append("unknown_type")
        if not merged:
            review.append("no_fields")
        review = sorted(set(review))
        conf_avg = round(sum(i["confidence"] for i in merged.values()) / max(1, len(merged)), 2)
        transport = ("SEA" if merged.get("vessel_name") or doc_type == "BILL_OF_LADING"
                     else "AIR" if merged.get("flight_number") or doc_type == "AIR_WAYBILL"
                     else "UNKNOWN")
        result = {"document_type": doc_type, "_document_type": doc_type,
                  "transport_mode": transport, "_transport_mode": transport, "fields": merged,
                  "_slot_mismatch": {"value": False, "action": action},
                  "_pipeline": {"path": path_log, "math": math, "coverage": round(coverage, 1),
                                "extraction_confidence": float(parsed.get("extraction_confidence",
                                                        parsed.get("confidence", 0.0)) or 0.0),
                                "detection_confidence": detection.get("detection_confidence", 0.0),
                                "vision_called": vision_called, "textract_called": textract_called,
                                "lc_enabled": lc_enabled, "ocr_text": ocr_text,
                                "text_confidence": round(text_conf, 3), "ocr_cap": round(det_conf, 2),
                                "elapsed": round(time.monotonic() - t0, 3)},
                  "_review_required": bool(review), "_review_fields": review,
                  "_human_review": any(i["confidence"] < _HUMAN_BELOW for i in merged.values()),
                  "confidence_avg": conf_avg}
        tables = {k: vision_fields[k] for k in _TABLE_KEYS
                  if isinstance(vision_fields.get(k), list) and vision_fields[k]}
        if tables:
            result.update(tables)
            _emit(logging.INFO, "structured_tables", 0.90,
                  "Textract TABLE blocks reused for internal-sum rules",
                  f"type={doc_type} tables={sorted(tables)}")
        else:
            _emit(logging.INFO, "structured_tables", 0.0,
                  "no structured tables; X21_LINE_MATH/X11_CBM_INTERNAL/"
                  "X22_CARTON_RANGES/X23_DIMENSIONS_CBM skip",
                  f"type={doc_type}")
        _emit(logging.INFO, "merged", conf_avg, "final assembly",
              f"Final: {len(merged)} fields, review_required={result['_review_required']}, "
              f"confidence_avg={conf_avg}")
        _emit(logging.INFO, "math", 0.97 if math["ok"] else 0.5, "math sanity",
              f"Math check: line_sum={math['line_sum']}, total={math['total']} -> "
              f"{'OK' if math['ok'] else 'FAIL'}")
        return result
    except Exception as e:
        logger.exception("[extractor] internal error")
        return {"document_type": expected, "_document_type": expected,
                "transport_mode": "UNKNOWN", "fields": {},
                "_slot_mismatch": {"value": False, "action": "ai_verify"},
                "_pipeline": {"path": ["error"], "math": {"ok": False, "issues": [str(e)]}},
                "_review_required": True, "_review_fields": ["internal_error"],
                "_human_review": True, "confidence_avg": 0.0,
                "decision_reason": f"internal extraction error: {e}"}


def _det(text: str, dtype: str) -> Dict[str, Any]:
    """Self-test helper: wrap raw text as an OCR parsed dict (no network)."""
    return {"text": text, "is_scanned": True, "_ocr_text": True, "_text_confidence": 0.94,
            "detection": {"detected_type": dtype, "slot_mismatch": False,
                          "action": "accept", "detection_confidence": 0.95}}


def _self_test() -> None:
    """F: offline regressions + v13 collision cases (exact production strings)."""
    # --- legacy guards (kept) ---
    assert not _is_junk_value("4") and not _is_junk_value("1")
    assert _is_junk_value("01_Commercial_Invoice.html")
    assert _is_junk_value("...") and _is_junk_value("---") and _is_junk_value("n/a")
    assert not _is_junk_value("RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA")
    assert _iso6346_ok("MSKU7894566") and not _iso6346_ok("MSKU7894562")
    assert _grab("Waalhavenweg 45, 3089 JK Rotterdam", r"NET\s+WEIGHT|N\.?W\.?") is None
    assert _extract_targeted("N.W. 11,800.00 KGS")["net_weight"] == "11800.00"

    # --- B1: BL DATE must NOT leak into invoice_date / packing_date ---
    b1 = _extract_targeted("BILL OF LADING\nBL DATE: 22 NOV 2026\nVESSEL MV X\n")
    assert b1.get("bl_date") == "22 NOV 2026", b1
    assert "invoice_date" not in b1 and "packing_date" not in b1
    # standalone line-start DATE still works as the documented fallback
    b1b = _extract_targeted("COMMERCIAL INVOICE\nDATE: 15 NOV 2026\nINVOICE NO: A1\n")
    assert b1b.get("invoice_date") == "15 NOV 2026"

    # --- B2: BENEFICIARY / EXPORTER combined label ---
    b2 = _extract_targeted("BENEFICIARY / EXPORTER: ALPINE VALVE SA, ZURICH\n")
    assert b2.get("seller_name") == "ALPINE VALVE SA, ZURICH", b2
    assert b2.get("beneficiary") == "ALPINE VALVE SA, ZURICH", b2
    assert not str(b2.get("seller_name", "")).startswith("/")

    # --- B3: SWIFT :45A: not overwritten by a later DESCRIPTION OF GOODS line ---
    b3 = (":45A: | Description of goods | 1000 PIECES STAINLESS STEEL VALVES\n"
          "DESCRIPTION OF GOODS: See attached schedule\n")
    r3 = _extract_targeted(b3)
    assert "STAINLESS STEEL VALVES" in r3.get("goods_description", ""), r3

    # --- B4: indented SWIFT tag still parsed (YYMMDD date) ---
    b4 = " :31C: | Date of issue | 261102\n :20: | Credit number | DEMO261102001\n"
    r4 = _extract_targeted(b4)
    assert r4.get("lc_date") == "2026-11-02", r4
    assert r4.get("lc_number") == "DEMO261102001", r4

    # --- B5: Incoterm recovered from SWIFT :45A: description ---
    b5 = ":45A: | Description of goods | STEEL VALVES FOB SHANGHAI INCOTERMS 2020\n"
    r5 = _extract_targeted(b5)
    assert r5.get("incoterms", "").startswith("FOB"), r5

    # --- B6: issuing bank from LC header line ---
    b6 = "GULF EXAMPLE BANK — ISSUE OF A DOCUMENTARY CREDIT (SWIFT MT700)\n:20: LC1\n"
    r6 = _extract_targeted(b6)
    assert r6.get("issuing_bank") == "GULF EXAMPLE BANK", r6

    # --- v12 MT700 full sample (kept) ---
    mt700 = (":20: | Credit number | DEMO261102001\n"
             ":31C: | Date of issue | 261102\n"
             ":31D: | Date and place of expiry | 261221 ZURICH\n"
             ":32B: | Currency code, amount | USD 185700,00\n"
             ":43P: | Partial shipments | NOT ALLOWED\n"
             ":43T: | Transshipment | ALLOWED\n"
             ":44E: | Port of loading | JEBEL ALI\n"
             ":44F: | Port of discharge | KARACHI\n"
             ":50: | Applicant | GULF IMPORTER LLC\n"
             ":59: | Beneficiary | INDUS TEXTILES CO., LTD.\n")
    rl = extract_document(parsed=_det(mt700, "LETTER_OF_CREDIT"), expected_doc_type="LETTER_OF_CREDIT")
    fl = rl["fields"]
    assert fl["lc_number"]["value"] == "DEMO261102001"
    assert fl["lc_date"]["value"] == "2026-11-02"
    assert fl["expiry_date"]["value"] == "2026-12-21"
    assert fl["lc_amount"]["value"] == "185700.00" and fl["currency"]["value"] == "USD"
    assert fl["partial_shipment"]["value"] == "NOT ALLOWED"
    assert fl["transshipment"]["value"] == "ALLOWED"
    assert fl["port_of_loading"]["value"] == "JEBEL ALI"
    assert fl["beneficiary"]["value"] == "INDUS TEXTILES CO., LTD."

    # --- v12 pipe / table / parity samples (kept) ---
    blp = ("BILL OF LADING\nCLEAN ON BOARD DATE: 22 NOVEMBER 2026 | Originals: THREE (3)\n"
           "CONSIGNEE: | TO ORDER OF GULF EXAMPLE BANK\n"
           "Gross Weight | CBM\nITEM A | 4,550.00 KGS | 12.40 CBM\n")
    rb = extract_document(parsed=_det(blp, "BILL_OF_LADING"), expected_doc_type="BILL_OF_LADING")
    fb = rb["fields"]
    assert fb["bl_date"]["value"] == "22 NOVEMBER 2026"
    assert fb["clean_on_board_date"]["value"] == "22 NOVEMBER 2026"
    assert fb["number_of_originals"]["value"] == "3"
    assert fb["consignee"]["value"].startswith("TO ORDER OF GULF EXAMPLE BANK")
    assert fb["gross_weight"]["value"] == "4550.00" and fb["cbm"]["value"] == "12.40"

    invp = ("COMMERCIAL INVOICE\nINVOICE NO: APEX-1\n"
            "Net Weight: 4,200.00 KGS | Gross Weight: 4,550.00 KGS | "
            "Measurement: 12.40 CBM | Origin: CHINA\n")
    ri = extract_document(parsed=_det(invp, "INVOICE"), expected_doc_type="INVOICE")
    fi = ri["fields"]
    assert fi["net_weight"]["value"] == "4200.00" and fi["gross_weight"]["value"] == "4550.00"
    assert fi["cbm"]["value"] == "12.40" and fi["country_of_origin"]["value"] == "CHINA"

    # --- legacy full-document regressions (kept) ---
    bl = ("MAERSK LINE A/S\nBILL OF LADING FOR OCEAN TRANSPORT\n"
          "SHIPPER / EXPORTER\nSHANGHAI APEX MACHINERY CO., LTD.\n"
          "CONSIGNEE (OR ORDER)\nTO THE ORDER OF\nING BANK N.V., AMSTERDAM\n"
          "NOTIFY PARTY / ADDRESS\nROTTERDAM HEAVY INDUSTRIES B.V.\n"
          "VESSEL / VOYAGE\nMV MAERSK EDINBURGH V.2611W\n"
          "PORT OF LOADING\nShanghai, China (CNSHA)\nPORT OF DISCHARGE\nRotterdam, Netherlands (NLRTM)\n"
          "Container No. / Seal No. / Marks\nMSKU7894566\nSeal: SL9928174\n"
          "Marks & Numbers\nRHI ROTTERDAM C/NO. 1-4 MADE IN CHINA\n"
          "Description of Goods and Packages\nINDUSTRIAL CNC HYDRAULIC PRESS MACHINES\n"
          "HS CODE: 8428.90\nFREIGHT PREPAID\n"
          "Gross Weight (KGS)\n12,400.00 KGS\nMeasurement (CBM)\n47.06 CBM\n"
          "SHIPPED ON BOARD Date: November 20, 2026\n")
    rb2 = extract_document(parsed=_det(bl, "BILL_OF_LADING"), expected_doc_type="BILL_OF_LADING")
    f2 = rb2["fields"]
    assert f2["shipper"]["value"] == "SHANGHAI APEX MACHINERY CO., LTD."
    assert f2["consignee"]["value"] == "TO THE ORDER OF ING BANK N.V., AMSTERDAM"
    assert f2["voyage_number"]["value"] == "V.2611W"
    assert f2["container_number"]["value"] == "MSKU7894566"
    assert f2["port_of_loading"]["value"] == "Shanghai, China"
    assert f2["bl_date"]["value"] == "November 20, 2026"
    assert "invoice_date" not in f2, "B/L date must not leak into invoice_date"

    inv = ("COMMERCIAL INVOICE\nTO (APPLICANT / BUYER):\nROTTERDAM HEAVY INDUSTRIES B.V.\n"
           "INVOICE NO: APEX-2026-1142\nDate: November 15. 2026\n"
           "SELLER: SHANGHAI APEX MACHINERY CO., LTD.\nTOTAL AMOUNT: 185700.00\n"
           "CURRENCY: USD\nHS CODE: 8428.90\nINCOTERMS: CIF Rotterdam Incoterms\u00AE 2020\n")
    ri2 = extract_document(parsed={"text": inv, "is_scanned": False, "_ocr_text": False,
                                   "extraction_confidence": 0.99,
                                   "detection": {"detected_type": "INVOICE", "slot_mismatch": False,
                                                 "action": "accept"}},
                           expected_doc_type="INVOICE")
    fi2 = ri2["fields"]
    assert fi2["buyer_name"]["value"] == "ROTTERDAM HEAVY INDUSTRIES B.V."
    assert fi2["hs_code"]["value"] == "842890"
    assert fi2["invoice_number"]["confidence"] == 0.97

    # pointer dereference + merge bands + never-raise (kept)
    pm = _alias_fields({"buyer_name": {"value": "SAME AS CONSIGNEE", "confidence": 0.9},
                        "consignee": {"value": "THAMES APPAREL LTD", "confidence": 0.95}}, "INVOICE")
    assert pm["buyer_name"]["value"] == "THAMES APPAREL LTD"
    dd = {"total_amount": {"value": "185700.00", "confidence": 0.97, "source": "deterministic"}}
    tt = {"total_amount": {"value": "185700.00", "confidence": 0.92, "source": "aws_textract"}}
    m3, _ = _merge(dd, tt, False)
    assert m3["total_amount"]["confidence"] == 0.97
    for junk in (None, 123, "x", {"text": 5}, {"detection": []}):
        assert isinstance(extract_document(parsed=junk), dict)
    print("extraction_pipeline self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()