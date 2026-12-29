r"""FalcTrust â€” extraction_pipeline.py (v11).
Extraction-only engine. Pure CPU, ZERO network/AI/OCR calls, never-raise.
NO compliance / cross-match / UCP / sanctions rules here (cross_matcher.py and
rules_catalog.py own them and are UNTOUCHED). Only step-6 math sanity (INVOICE
with table context) is performed.

v11 ROOT-CAUSE FIXES (4 production bugs, over v10):
  BUG 1  INVOICE buyer_name missing:
         _grab rejects an inline match whose WHOLE span normalises to a
         header-junk key, so "TO (APPLICANT / BUYER)" falls through to the
         next-line capture (join=2). _alias_fields only copies a clean
         company-like applicant into buyer_name.
  BUG 2  PACKING LIST marks_and_numbers missing:
         "/" and "C/NO." are VALID and preserved (the old re.sub(r"[|/]")
         strip is removed). _MARKS_BAD_RE only rejects real bleed words.
  BUG 3  BL consignee == "(OR ORDER)":
         header fragments rejected in _grab and put(); _grab_consignee retries
         join 1->4 with stop_after_re so the To-Order bank line is captured;
         consignee is KEPT and mirrored to consignee_to_order / to_order_of /
         issuing_bank.
  BUG 4  BL port_of_loading picked PLACE OF RECEIPT:
         PORT OF LOADING / PORT OF DISCHARGE are primary; PLACE OF RECEIPT /
         PLACE OF DELIVERY / FINAL DESTINATION are fallback-only. 5-letter
         UN/LOCODE stripped, pipe split.

ANTI-PATTERN GUARDS (permanent):
  * every label wrapped in (?<![A-Za-z0-9])(?:LABEL)(?![A-Za-z0-9])
  * inline filler [^|\n]{0,20}? / separator [:.\- \t]+ / capture [^|\n]{2,160}
    -> never crosses a newline or a pipe
  * multiline continuation breaks on empty / "|" / trailing ":" / header /
    labelled line
  * no hyphen-in-middle character classes (Python 3.12 re.error)
  * no hardcoded document values; ISO 6346 correctness is algorithmic
  * absent stays absent; single digits are valid; punctuation-only is junk

CONTRACT (UNCHANGED signature + legacy keys):
extract_document(file_bytes=b"", path="", mime_type="", local_text="",
is_scanned=False, expected_doc_type="INVOICE", slot="invoice",
parsed=None, lc_active=None, present_types=None) -> dict
keys: document_type/_document_type, transport_mode/_transport_mode, fields,
_slot_mismatch, _pipeline, _review_required, _review_fields,
_human_review, confidence_avg (+ additive _pipeline keys).
ROLLBACK: keep extraction_pipeline.py.bak; single-file swap restores v10.
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from datetime import datetime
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

# ---------------------------------------------------------------- A. junk guard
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
    "dimensions", "unit", "units", "total", "place of receipt", "place of delivery",
    "final destination", "number of originals", "freight & charges",
    "container no / seal no / marks",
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
_DATE = (r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
         r"[A-Za-z]+ \d{1,2}[.,]?\s*\d{4}|\d{1,2}[-\s]+[A-Za-z]{3,9}[-\s]+\d{4})")
_ISO_CONT_RE = re.compile(r"\b([A-Z]{4}\d{7})\b")
_VOY_TOKEN_RE = re.compile(r"(?i)\bV[.\-\s]?(\d{3,}[A-Z0-9]*)\b")
_PKG_IN_DESC_RE = re.compile(
    r"(?i)\b(\d+)\s+(WOODEN\s+CRATES|CRATES|CARTONS|CTNS|PACKAGES|PALLETS|BAGS|DRUMS|BOXES)\b")
_PKG_TOTAL_RE = re.compile(
    r"(?i)(?:TOTAL|NUMBER|NO)\s+(?:OF\s+)?(?:PACKAGES|CARTONS|CRATES|CTNS|PALLETS|BAGS|DRUMS|BOXES)[^|\d\n]{0,10}(\d+)")
_WEIGHT_UNIT_RE = re.compile(r"(?i)\b(?:KGS?|KILOGRAMS?|MT|TONS?|TONNES?|LBS?|POUNDS?)\b")

# A continuation line that is itself a labelled field stops _grab.
_LABELISH_RE = re.compile(r"(?i)^[A-Z][A-Za-z0-9 /&()#.,'\-]{0,48}:\s*\S")
# Marks bleed guard. "/" and "C/NO." are explicitly ALLOWED inside the value.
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

# Official ISO 6346 letter values (multiples of 11 skipped).
_ISO6346_LETTER_VALUES = {
    'A': 10, 'B': 12, 'C': 13, 'D': 14, 'E': 15, 'F': 16, 'G': 17, 'H': 18,
    'I': 19, 'J': 20, 'K': 21, 'L': 23, 'M': 24, 'N': 25, 'O': 26, 'P': 27,
    'Q': 28, 'R': 29, 'S': 30, 'T': 31, 'U': 32, 'V': 34, 'W': 35, 'X': 36,
    'Y': 37, 'Z': 38,
}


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
    # "C/NO." is a legitimate marks token, not a trailing "No." label.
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


def _clean_party_name(value: str) -> str:
    """Keep the legal entity name when a party capture also includes its address."""
    s = re.sub(r"\s+", " ", str(value or "")).strip(" ,;:-")
    address = re.search(
        r"(?i)\b(?:P\.?\s*O\.?\s*BOX|SUITE|FLOOR|UNIT|BUILDING|WAREHOUSE)\s*[\w#/-]+|"
        r"\b(?:NO\.?\s*)?\d{1,6}\s+(?:[A-Z0-9.'#/-]+\s+){0,5}"
        r"(?:STREET|ST|ROAD|RD|AVENUE|AVE|BOULEVARD|BLVD|LANE|LN|DRIVE|DR|"
        r"WAY|HIGHWAY|HWY|COURT|CT|PLACE|PL)\b|"
        r"\b[A-Z][A-Z0-9.'/-]*(?:STREET|ROAD|AVENUE|BOULEVARD|LANE|DRIVE|"
        r"HIGHWAY|COURT|PLACE|WEG|STRAAT|STRASSE|RUE|RUA|CALLE|AVENIDA|VIA)"
        r"\s+\d{1,6}\b", s)
    if address:
        s = s[:address.start()].rstrip(" ,;:-")
    suffix = re.search(
        r"(?i)\b(?:LTD\.?|LLC|INC\.?|GMBH|S\.?A\.?|B\.?V\.?|CORP\.?)(?=\s|$|[,;])", s)
    if suffix:
        s = s[:suffix.end()].rstrip(" ,;:-")
    s = re.split(r"(?i)\b(?:EORI|VAT)\b", s, maxsplit=1)[0].rstrip(" ,;:-")
    return s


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
    """Stop at neighboring table cells/labels, strip UN/LOCODE, collapse whitespace."""
    if not val:
        return None
    v = re.split(r"[|\t]|\s{2,}", str(val), maxsplit=1)[0]
    v = re.split(r"(?i)\b(?:INCOTERMS?|FREIGHT|PAYMENT(?:\s+TERMS?)?)\b", v, maxsplit=1)[0]
    v = _PORT_CODE_RE.sub(" ", v)
    v = re.sub(r"\s{2,}", " ", v).strip(" .:;|,-")
    return v or None


def _grab(text: str, label_re: str, join: int = 1, max_scan: int = 3,
          stop_after_re: Optional[str] = None) -> Optional[str]:
    """B: inline value after label, else value on following non-junk line(s).

    Safety: alnum boundaries around the label; inline filler/separator/capture
    never cross a newline or a pipe; a match whose WHOLE span normalises to a
    known header is discarded (kills "(OR ORDER)", "& NUMBERS", "HS Code");
    multiline continuation stops on empty / pipe / ':' / header / labelled line.
    stop_after_re ends joining early once the accumulated value is complete.
    """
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
            if _is_junk_value(s) or (_is_fragment(s) and not s.upper().startswith(("TO THE ORDER", "TO ORDER"))):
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
    """FIX 3: join 1->4 retry; never return '(OR ORDER)'; keep To-Order value."""
    lab = r"CONSIGNEE\s*\(?\s*OR\s*ORDER\s*\)?|CONSIGNEE"
    stop = r"(?i)^TO\s+(?:THE\s+)?ORDER\s+OF\s+\S"
    for j in (1, 2, 3, 4):
        v = _grab(text, lab, join=j, max_scan=4, stop_after_re=stop)
        if not v or _is_fragment(v):
            continue
        return v
    return None


def _grab_port(text: str, label_re: str) -> Optional[str]:
    guarded = r"(?<![A-Za-z0-9])(?:" + label_re + r")(?![A-Za-z0-9])"
    match = re.search(
        r"(?i)" + guarded + r"[^|\n]{0,20}?[:.\- \t]+([^|\n]*)", text or "")
    if match:
        value = re.split(
            r"(?i)\t+|\s{2,}|\s+(?=(?:INCOTERMS?|TERMS\s+OF\s+DELIVERY|"
            r"FREIGHT|PAYMENT|CURRENCY)\b)", match.group(1), maxsplit=1)[0]
        value = _clean_port(value)
        if value and not _is_junk_value(value):
            return value
    return _clean_port(_grab(text or "", label_re))


def _derive_voyage(vessel: str) -> Optional[str]:
    """C2: voyage token inside vessel string (MV MAERSK EDINBURGH V.2611W)."""
    m = _VOY_TOKEN_RE.search(vessel or "")
    return m.group(0).strip() if m else None


def _clean_voyage(val: str) -> Optional[str]:
    """Strip vessel/voyage prefixes; require digits; junk-safe."""
    s = re.sub(r"(?i)^\s*(?:MV|M/V|VESSEL|VOYAGE|VOY|NO.?)\s*[:.\s]*", "", str(val or "").strip())
    s = s.strip(" .:;")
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


def _is_container_serial_code(value: str, text: str) -> bool:
    digits = re.sub(r"\D", "", str(value or ""))
    return bool(digits and any(
        match.group(1)[4:] == digits for match in _ISO_CONT_RE.finditer((text or "").upper())))


def _table_cells(line: str) -> List[str]:
    if "|" in line:
        return [cell.strip() for cell in line.split("|")]
    if "\t" in line:
        return [cell.strip() for cell in re.split(r"\t+", line)]
    if re.search(r"\s{2,}", line):
        return [cell.strip() for cell in re.split(r"\s{2,}", line.strip())]
    return [line.strip()]


def _hs_column_value(text: str) -> Optional[str]:
    header_re = re.compile(
        r"(?i)(?:(?:6|8|10)\s+DIGIT\s+)?(?:HS(?:\s+(?:CODE|TARIFF))?|"
        r"TARIFF(?:\s+CODE)?|COMMODITY\s+CODE|CUSTOMS\s+CODE|HTS(?:\s+CODE)?)")
    lines = (text or "").splitlines()
    for index, line in enumerate(lines):
        cells = _table_cells(line)
        if len(cells) < 2:
            continue
        columns = [i for i, cell in enumerate(cells) if header_re.fullmatch(cell)]
        for column in columns:
            for row in lines[index + 1:index + 4]:
                values = _table_cells(row)
                if column >= len(values):
                    continue
                value = values[column]
                match = re.match(r"^(\d[\d .-]{3,14})(?:\s+.*)?$", value)
                if match:
                    digits = _clean_hs(match.group(1)) or ""
                    if 4 <= len(digits) <= 10 and not _is_container_serial_code(digits, text):
                        return match.group(1).strip()
    return None


def _total_row_overrides(text: str, doc_type: str) -> Dict[str, str]:
    """Extract final-page aggregate values from explicit TOTAL table rows."""
    if doc_type not in ("INVOICE", "PACKING_LIST"):
        return {}
    pages = [page for page in (text or "").split("\f") if page.strip()]
    if len(pages) < 2:
        return {}
    lines = "\n".join(pages[:-1]).splitlines() + pages[-1].splitlines()
    last_page_start = len("\n".join(pages[:-1]).splitlines())
    total_rows = [i for i in range(last_page_start, len(lines))
                  if re.search(r"(?i)\b(?:TOTAL|GRAND\s+TOTAL|SUBTOTAL)\b", lines[i])]
    if not total_rows:
        return {}
    row_index = total_rows[-1]
    overrides: Dict[str, str] = {}
    headers: Dict[str, int] = {}
    for i in range(row_index - 1, -1, -1):
        cells = _table_cells(lines[i])
        if len(cells) < 2:
            continue
        for column, cell in enumerate(cells):
            label = re.sub(r"(?i)^\s*(?:TOTAL\s+)?", "", cell).strip()
            if re.search(r"(?i)^(?:NET\s+WEIGHT|N\.?\s*W\.?)$", label):
                headers["net_weight"] = column
            elif re.search(r"(?i)^(?:GROSS\s+WEIGHT|G\.?\s*W\.?)$", label):
                headers["gross_weight"] = column
            elif re.search(r"(?i)^(?:CBM|VOLUME|MEASUREMENT)$", label):
                headers["cbm"] = column
            elif re.search(r"(?i)^(?:(?:NO\.?\s+OF\s+)?(?:PACKAGES|CARTONS|CTNS|"
                           r"CRATES|PALLETS|BAGS|DRUMS|BOXES))$", label):
                headers["number_of_packages"] = column
            elif re.search(r"(?i)^(?:QTY|QUANTITY|UNITS)$", label):
                headers["quantity"] = column
            elif re.search(r"(?i)^(?:TOTAL\s+(?:INVOICE\s+)?(?:AMOUNT|VALUE)|"
                           r"GRAND\s+TOTAL)$", cell.strip()):
                headers["total_amount"] = column
        if headers:
            break
    cells = _table_cells(lines[row_index])
    for field, column in headers.items():
        if column >= len(cells):
            continue
        value = cells[column].strip()
        number = re.search(r"(?<![A-Za-z])([0-9][0-9,]*(?:\.\d+)?)", value)
        if not number:
            continue
        extracted = number.group(1)
        if field in ("net_weight", "gross_weight"):
            normalized = _to_kg_str(value)
            if normalized:
                overrides[field] = normalized
        elif field == "cbm":
            parsed = _num(extracted)
            if parsed is not None and parsed > 0:
                overrides[field] = f"{parsed:.2f}"
        elif field in ("number_of_packages", "quantity"):
            parsed = _num(extracted)
            if parsed is not None and parsed > 0:
                overrides[field] = re.sub(r",", "", extracted)
        elif field == "total_amount":
            overrides[field] = extracted
    return overrides


def _dotted_hs_code(text: str) -> Optional[str]:
    for match in re.finditer(r"(?<!\d)(\d{4}\.\d{2})(?!\d)", text or ""):
        line = (text or "").splitlines()[text[:match.start()].count("\n")]
        if re.search(r"(?i)\b(?:amount|price|weight|date|container|seal|cbm|volume|total)\b", line):
            continue
        if not _is_container_serial_code(match.group(1), text):
            return match.group(1)
    return None


def _clean_incoterms(text: str) -> Optional[str]:
    """Read Incoterms only from an explicitly labelled delivery-terms field."""
    m = re.search(
        r"(?i)(?:INCOTERMS?|TERMS\s+OF\s+DELIVERY|TRADE\s+TERMS)"
        r"\s*[:\-]?\s*(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b"
        r"([^|\t\n]{0,80})", text or "")
    if not m:
        return None
    term = m.group(1).upper()
    place = re.split(r"(?i)\s{2,}|\s+INCOTERMS?\b|\s*/\s*(?:CAD|LC|L/?C|D/?P|D/?A)\b|"
                     r"\s+(?:PAYMENT|FREIGHT|CURRENCY)\b", m.group(2), maxsplit=1)[0]
    place = re.sub(r"[\u00AE\u00A9@]", " ", place).strip(" ,;:-")
    place = re.sub(r"\s{2,}", " ", place)
    return f"{term} {place}".strip() if place else term


def _swift_date(value: str) -> Optional[str]:
    """Normalize a SWIFT YYMMDD date into ISO format."""
    if not re.fullmatch(r"\d{6}", value or ""):
        return None
    year = int(value[:2])
    year += 2000 if year < 70 else 1900
    try:
        return datetime(year, int(value[2:4]), int(value[4:6])).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _clean_goods(val: str) -> Tuple[Optional[str], Dict[str, str]]:
    """C5: strip HS/FREIGHT/INCOTERMS/MODEL + boilerplate; keep real description."""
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


def _extract_targeted(text: str, doc_type: str = "", raw_text: Optional[str] = None
                      ) -> Dict[str, str]:
    """C: field-specific extraction over normalized OCR/Textract text."""
    raw: Dict[str, str] = {}
    source_text = text if raw_text is None else raw_text

    def put(field: str, val: Optional[str]) -> None:
        if val is None:
            return
        v = str(val).strip()
        if not v or "|" in v or _is_junk_value(v):
            return
        if field in _PARTY_FIELDS or field in {"consignee_name", "shipper"}:
            v = _clean_party_name(v)
            if not v:
                return
        if field in _PARTY_FIELDS:
            up = v.upper()
            if _is_fragment(v):
                return
            if re.search(r"(?i)&\s*STAMP|AUTHORIZED\s+SIGNATORY|"
                         r"\bEXPORTER\s+REF\b|\bREF(?:ERENCE)?\b|\b(?:EORI|VAT)\b", up):
                return
            if re.fullmatch(r"[A-Z0-9-]+", up) and re.search(r"[\d-]", up):
                return
            if field != "consignee" and up.startswith(("TO THE ORDER", "TO ORDER")):
                return
        if field == "marks_and_numbers":
            v = re.sub(r"(?i)&\s*Nos?\.?", " ", v)
            v = re.sub(r"(?i)\s+\b(?:No\.?|Number)\s*$", "", v).strip(" ,;:-")
            if (_MARKS_BAD_RE.search(v) or _ISO_CONT_RE.search(v.upper())
                    or re.search(r"(?i)\bSHIPMENT\s+SUMMARY\b", v)):
                return
        if field == "seal_number" and _ISO_CONT_RE.fullmatch(
                re.sub(r"[^A-Z0-9]", "", v.upper())):
            return
        if field == "goods_description" and (_DESC_BAD_RE.search(v)
                                             or _PKG_ONLY_RE.fullmatch(v)):
            return
        if field == "hs_code":
            digits = _clean_hs(v) or ""
            if not 4 <= len(digits) <= 10 or _is_container_serial_code(digits, source_text):
                return
            v = digits
        if field not in raw:
            raw[field] = v

    # Parties
    put("seller_name", _grab(
        text, r"BENEFICIARY\s*/\s*EXPORTER|SHIPPER\s*/?\s*EXPORTER|"
              r"BENEFICIARY|EXPORTER|SHIPPER|SELLER|SENDER"))
    put("shipper_name", raw.get("seller_name"))
    # FIX 1: whole "TO (APPLICANT / BUYER)" header, next non-header line, join=2.
    put("buyer_name", _grab(
        text,
        r"TO\s*\(\s*APPLICANT\s*/\s*BUYER\s*\)"
        r"|TO\s*\(?\s*APPLICANT\s*/?\s*BUYER\s*\)?"
        r"|APPLICANT\s*/\s*BUYER|APPLICANT|BUYER|IMPORTER|BILL\s+TO|RECEIVER",
        join=2))
    # FIX 3: To-Order consignee kept, never "(OR ORDER)".
    put("consignee", _grab_consignee(text))
    cons = raw.get("consignee", "")
    if cons.upper().startswith(_TO_ORDER_PREFIX):
        raw["consignee_to_order"] = cons
        bank = re.sub(r"(?i)^to\s+(?:the\s+)?order\s+of\s*", "", cons).strip(" .:;,-")
        if bank:
            raw["issuing_bank"] = bank
            raw["to_order_of"] = bank
    put("notify_party", _grab(text, r"NOTIFY\s*PARTY\s*/?\s*ADDRESS?|NOTIFY\s*PARTY", join=2))
    put("seller_address", _grab(text, r"(?:SELLER|EXPORTER|SHIPPER)\s+ADDRESS", join=2))
    put("buyer_address", _grab(text, r"(?:BUYER|IMPORTER|CONSIGNEE)\s+ADDRESS", join=2))
    put("seller_contact", _grab(text, r"(?:SELLER|EXPORTER)\s+(?:CONTACT|TEL|PHONE|EMAIL)"))
    put("applicant", _grab(text, r"APPLICANT\b(?!\s*/)"))
    put("beneficiary", _grab(text, r"BENEFICIARY"))
    put("issuing_bank", _grab(text, r"ISSUING\s+BANK") or raw.get("issuing_bank"))

    # References / numbers
    invoice_number_text = re.sub(
        r"(?i)([A-Z0-9]+-)[ \t]*\n[ \t]*([A-Z0-9]+)", r"\1\2", text)
    for fld, lab, src in (("invoice_number", r"INVOICE\s*(?:NO|NUMBER|NUM|#)", invoice_number_text),
                          ("bl_number", r"(?:B/L|BILL\s+OF\s+LADING)\s*(?:NO|NUMBER|#)", text),
                          ("lc_number", r"(?:L/C|LC|CREDIT|DOCUMENTARY\s+CREDIT)"
                                        r"\s*(?:REFERENCE|REF|NO|NUMBER|#)?|:20:", source_text),
                          ("awb_number", r"(?:AWB|AIR\s+WAYBILL)\s*(?:NO|NUMBER|#)", text),
                          ("bl_invoice_ref", r"(?:B/L|BL)\s+(?:INVOICE|REF)", text)):
        m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + lab + r")(?![A-Za-z0-9])"
                      r"[.:\s#]*([A-Z0-9][A-Z0-9\-_/]{2,})", src)
        if m and (fld not in _CLAUSE_GUARDED or _clause_ok(m.group(0))):
            put(fld, m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])SEAL\s*(?:NO|NUMBER|#)?(?![A-Za-z0-9])"
                  r"[.:\s#]*([A-Z0-9\-]{3,20})", text)
    if m:
        put("seal_number", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:CONTAINER|CNTR|CONT)\s*(?:NO|NUMBER|#)?"
                  r"(?![A-Za-z0-9])[.:\s#]*([A-Z]{4}\d{7})", text)
    if m:
        put("container_number", m.group(1))
    elif _ISO_CONT_RE.search(text):
        put("container_number", _ISO_CONT_RE.search(text).group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:AWB|AIR\s+WAYBILL)(?![A-Za-z0-9])"
                  r"[.:\s#]*(\d{3}-?\d{8})", text)
    if m:
        put("awb_number", m.group(1))

    # Vessel / voyage
    ves = _grab(text, r"VESSEL\s*/?\s*VOYAGE|OCEAN\s+VESSEL|VESSEL|M/V|MV")
    if ves:
        ves = re.sub(r"(?i)^\s*(?:VESSEL|VOYAGE)\s*[:.]?\s*", "", ves).strip()
        ves = re.sub(r"(?i)\([^)]*\b(?:clause|subject\s+to|see|refer(?:ence)?|pursuant)\b[^)]*\)", " ", ves)
        put("vessel_name", ves)
    voy = _grab(text, r"VOYAGE\s*(?:NO|#)?|VOY")
    voy = _clean_voyage(voy or "")
    if voy:
        voy = re.sub(r"(?i)\([^)]*\b(?:clause|subject\s+to|see|refer(?:ence)?|pursuant)\b[^)]*\)", " ", voy).strip()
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
                  r"[.:\s#]*([A-Z0-9]{2,10})", text)
    if m:
        put("flight_number", m.group(1))

    # Dates
    for fld, lab in (("invoice_date", r"INVOICE\s+DATE|DATE\s+OF\s+INVOICE|DATE"),
                     ("packing_date", r"PACKING\s+(?:LIST\s+)?DATE|DATE"),
                     ("lc_date", r"(?:LC|L/C|CREDIT)\s+DATE|DATE\s+OF\s+ISSUE"),
                     ("expiry_date", r"EXPIRY\s+DATE|DATE\s+OF\s+EXPIRY|:31D:"),
                     ("presentation_date", r"PRESENTATION\s+DATE"),
                     ("executed_date", r"EXECUTED\s+DATE|DATE\s+OF\s+EXECUTION"),
                     ("flight_date", r"FLIGHT\s+DATE|DATE\s+OF\s+DEPARTURE")):
        m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + lab + r")(?![A-Za-z0-9])[.:\s]*" + _DATE, text)
        if m and (fld not in _CLAUSE_GUARDED or _clause_ok(m.group(0))):
            put(fld, m.group(1) if m.lastindex else m.group(0))
    for field, tag in (("expiry_date", "31D"), ("latest_shipment_date", "44C")):
        m = re.search(r"(?im)^\s*:" + tag + r":\s*(\d{6})\b", source_text)
        if m:
            normalized = _swift_date(m.group(1))
            if normalized:
                put(field, normalized)

    on_board_labels = (
        r"CLEAN\s+ON\s+BOARD\s+DATE|SHIPPED\s+ON\s+BOARD\s+DATE|"
        r"ON\s+BOARD\s+DATE|DATE\s+OF\s+SHIPPING|ON\s+BOARD")
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + on_board_labels +
                  r")(?![A-Za-z0-9])[.:\s]*" + _DATE, text)
    if m:
        on_board_date = m.group(1)
        put("bl_date", on_board_date)
        put("shipped_on_board_date", on_board_date)
        put("clean_on_board_date", on_board_date)
    else:
        m = re.search(
            r"(?i)(?<![A-Za-z0-9])(?:DATE\s+OF\s+ISSUE|B/L\s+DATE)(?![A-Za-z0-9])"
            r"[.:\s]*" + _DATE, text)
        if m:
            put("bl_date", m.group(1))

    # FIX 4: ports â€” primary label first, receipt/delivery only as fallback.
    pol = _grab_port(source_text, r"PORT\s+OF\s+LOADING\s*(?:\(POL\))?|POL")
    if not pol:
        pol = _grab_port(source_text, r"PLACE\s+OF\s+RECEIPT")
    put("port_of_loading", _clean_port(pol))
    pod = _grab_port(source_text, r"PORT\s+OF\s+DISCHARGE\s*(?:\(POD\))?|POD")
    if not pod:
        pod = _grab_port(source_text, r"PLACE\s+OF\s+DELIVERY|FINAL\s+DESTINATION")
    put("port_of_discharge", _clean_port(pod))
    put("airport_of_departure", _clean_port(_grab(text, r"AIRPORT\s+OF\s+DEPARTURE|DEPARTURE\s+AIRPORT")))
    put("airport_of_destination", _clean_port(_grab(text, r"AIRPORT\s+OF\s+DESTINATION|DESTINATION\s+AIRPORT")))
    co = _grab(text, r"COUNTRY\s+OF\s+ORIGIN|ORIGIN|MADE\s+IN")
    if co and len(co.split()) <= 5 and not re.search(r"(?i)subject to|goods are not", co):
        put("country_of_origin", co)
    put("destination_country", _grab(text, r"COUNTRY\s+OF\s+DESTINATION|DESTINATION\s+COUNTRY"))

    # Weights: unit required, else value >= 100 and no address-like words.
    def _extract_weight(label_re: str) -> Optional[str]:
        val = _grab(text, label_re)
        if not val:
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

    def _column_net_weight() -> Tuple[Optional[str], bool]:
        if doc_type != "PACKING_LIST":
            return None, False
        lines = text.splitlines()
        for index, line in enumerate(lines):
            if "|" in line:
                cells = [cell.strip() for cell in line.split("|")]
            elif "\t" in line:
                cells = [cell.strip() for cell in re.split(r"\t+", line)]
            else:
                cells = [cell.strip() for cell in re.split(r"\s{2,}", line.strip())]
            header_indices = [i for i, cell in enumerate(cells)
                              if re.fullmatch(r"(?i)(?:NET\s+WEIGHT|N\.?\s*W\.?)", cell)]
            volume_header = any(re.fullmatch(
                r"(?i)(?:CBM|VOLUME|MEASUREMENT|CUBIC\s+MET(?:RE|ER)S?)", cell)
                for cell in cells)
            if not header_indices or not volume_header or len(cells) < 2:
                continue
            column = header_indices[0]
            for row in lines[index + 1:index + 4]:
                if "|" in row:
                    values = [cell.strip() for cell in row.split("|")]
                elif "\t" in row:
                    values = [cell.strip() for cell in re.split(r"\t+", row)]
                else:
                    values = [cell.strip() for cell in re.split(r"\s{2,}", row.strip())]
                if column < len(values):
                    value = values[column]
                    kg = _to_kg_str(value)
                    if kg and (_WEIGHT_UNIT_RE.search(value) or
                               (_num(kg) is not None and _num(kg) >= 100 and
                                not re.search(r"[A-Za-z]{4,}", value))):
                        return kg, True
            return None, True
        return None, False

    gw = _extract_weight(r"GROSS\s+WEIGHT|G\.?W\.?")
    if gw:
        put("gross_weight", gw)
    nw, column_anchored = _column_net_weight()
    if not nw and not column_anchored:
        nw = _extract_weight(r"NET\s+WEIGHT|N\.?W\.?")
    if nw:
        put("net_weight", nw)
    wu = re.search(r"(?i)(?<![A-Za-z0-9])(KGS|KG|MT|TONS|LBS)(?![A-Za-z0-9])", text)
    if wu:
        put("weight_unit", wu.group(1).upper())
    cb = _grab(text, r"CBM|CUBIC\s+MET(?:RE|ER)S?|MEASUREMENT|VOLUME")
    if cb:
        n = _num(re.sub(r"(?i)\s*cbm$", "", cb))
        if n is not None:
            put("cbm", f"{n:.2f}")
    pk = None
    m = _PKG_TOTAL_RE.search(text)
    if m:
        pk = m.group(1)
    if not pk:
        m = _PKG_IN_DESC_RE.search(text)
        if m:
            pk = m.group(1)
    if not pk:
        m = re.search(r"(?i)\b(\d+)\s+(?:UNITS|PCS)\b", text)
        if m and re.search(r"(?i)WOODEN\s+CRATES|CRATES|CARTONS", text):
            pk = m.group(1)
    if pk:
        raw["number_of_packages"] = pk
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:QUANTITY|QTY|TOTAL\s+QTY)(?![A-Za-z0-9])"
                  r"[.:\s]*(\d[\d,]*)", text)
    if m:
        put("quantity", m.group(1))

    # Goods description / marks / hs / incoterms
    gd = _grab(text, r"DESCRIPTION\s+OF\s+GOODS\s*(?:AND\s+PACKAGES)?|GOODS\s+DESCRIPTION|COMMODITY", join=3)
    if (gd and not re.match(r"(?i)^\s*(?:TOTAL\s+INVOICE|TOTAL|SUBTOTAL)\b", gd)
            and "|" not in gd and not _DESC_BAD_RE.search(gd)):
        cleaned, extra = _clean_goods(gd)
        if cleaned:
            raw["goods_description"] = cleaned
        for k, v in extra.items():
            put(k, v)
    # FIX 2: "/" and "C/NO." preserved â€” no slash stripping.
    mk = _grab(text, r"MARKS?\s*(?:AND|&|/)?\s*NUMBERS?|MARKS", join=2)
    if mk:
        mk = re.sub(r"(?i)&\s*Nos?\.?", " ", mk)
        mk = re.sub(r"\s{2,}", " ", mk).strip(" ,;:-")
        put("marks_and_numbers", mk.strip())
    hs = _hs_column_value(source_text) if doc_type in ("INVOICE", "PACKING_LIST") else None
    if not hs:
        hs = _grab(
            source_text,
            r"(?:\d{1,2}\s+DIGIT\s+)?HS\s*(?:CODE|TARIFF)?|H\.?S\.?|"
            r"TARIFF(?:\s+CODE)?|COMMODITY\s+CODE|CUSTOMS\s+CODE|HTS(?:\s+CODE)?")
    if not hs:
        hs = _dotted_hs_code(source_text)
    if hs:
        put("hs_code", _clean_hs(hs))
    inc = _clean_incoterms(text)
    if inc:
        for field in ("buyer_name", "consignee_name", "seller_name", "applicant", "beneficiary"):
            party = str(raw.get(field) or "").strip()
            if party:
                inc = re.sub(r"(?i)\s*" + re.escape(party) + r"\s*$", "", inc).strip()
        raw["incoterms"] = inc
    m = re.search(r"(?i)FREIGHT\s+(PREPAID|COLLECT|PAYABLE\s+AT\s+DESTINATION)", text)
    if m:
        put("freight_terms", m.group(1).upper())

    # Amounts / currency
    m = re.search(
        r"(?i)(?:TOTAL\s+(?:AMOUNT|VALUE|CIF|FOB|INVOICE\s+VALUE)|GRAND\s+TOTAL|AMOUNT\s+DUE)"
        r"[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", text)
    if m:
        put("total_amount", m.group(1))
    m = re.search(r"(?i)(?:LC|L/C)\s+(?:AMOUNT|VALUE)[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", text)
    if m:
        put("lc_amount", m.group(1))
    m = re.search(r"(?i)UNIT\s+PRICE[^|\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})", text)
    if m:
        put("unit_price", m.group(1))
    m = re.search(r"(?i)LINE\s+(?:AMOUNT|TOTAL|VALUE)[^|\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})", text)
    if m:
        put("line_amount", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])CURRENCY(?![A-Za-z0-9])[.:\s]*([A-Z]{3})", text)
    if m:
        put("currency", m.group(1).upper())
    else:
        m = re.search(r"\b(USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\b", text)
        if m:
            put("currency", m.group(1))

    # Secondary / specialized
    m = re.search(
        r"(?i)(?:(?<![A-Za-z0-9])NUMBER\s+OF\s+ORIGINALS?(?![A-Za-z0-9])"
        r"[^|\n]{0,20}?[:.\s]*([^|\n]{1,20})|"
        r"(?<![A-Za-z0-9])ORIGINALS?(?![A-Za-z0-9])\s*[:.]?\s*"
        r"([A-Z]+(?:\s*\(\s*\d+\s*\))?)|"
        r"(?<![A-Za-z0-9])(\d+)\s+ORIGINALS?(?![A-Za-z0-9]))", text)
    if m:
        v = next((group for group in m.groups() if group), "").strip()
        pm = re.search(r"\((\d+)\)", v)
        if pm:
            v = pm.group(1)
        else:
            v = _NUM_WORD.get(v.split()[0].upper(), v)
        put("number_of_originals", v)
    m = re.search(r"(?i)PARTIAL\s+SHIPMENTS?\s*[:.]?\s*(ALLOWED|PROHIBITED|NOT\s+ALLOWED)", text)
    if m:
        put("partial_shipment", m.group(1).upper())
    m = re.search(r"(?i)TRANSSHIP?MENT\s*[:.]?\s*(ALLOWED|PROHIBITED|NOT\s+ALLOWED)", text)
    if m:
        put("transshipment", m.group(1).upper())
    m = re.search(r"(?i)INSUR(?:ANCE|ED)\s+(?:AMOUNT|VALUE|COVER)[^|\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})", text)
    if m:
        put("insurance_amount", m.group(1))
    m = re.search(r"(?i)INSUR(?:ANCE|ED)\s+(?:COVER|RATIO)[^|\d\n]{0,10}(\d{2,3})\s*%", text)
    if m:
        put("insurance_ratio", m.group(1))
    signed_by = _grab(
        text, r"ISSUED\s+BY|FOR\s+AND\s+ON\s+BEHALF\s+OF|SIGNED\s+BY|AS\s+AGENT|"
              r"AUTHORIZED\s+SIGNATORY|AUTHORIZED\s+SIGNATURE|SURRENDERED")
    if signed_by:
        put("signed_by", signed_by)
    execution = re.search(
        r"(?i)\b(ISSUED\s+BY|SIGNED\s+BY|AS\s+AGENT|FOR\s+AND\s+ON\s+BEHALF\s+OF|"
        r"AUTHORIZED\s+SIGNATORY|AUTHORIZED\s+SIGNATURE|SURRENDERED)\b", text)
    if execution:
        signer = str(raw.get("signed_by") or "").strip()
        raw["signed_by"] = "SIGNED BY" + (f" {signer}" if signer else "")
    if re.search(r"(?i)CLEAN\s+ON\s+BOARD", text):
        raw["clean_on_board"] = "CLEAN ON BOARD"
    if re.search(r"(?i)CHARTER\s+PARTY", text):
        raw["charter_party"] = "CHARTER PARTY"
    if re.search(r"(?i)ENDORSED|ENDORSEMENT", text):
        raw["endorsement"] = "ENDORSED"
    if re.search(r"(?i)CERTIFICATE\s+OF\s+ORIGIN", text):
        raw["certificate_of_origin"] = "CERTIFICATE OF ORIGIN"
    if re.search(r"(?i)INSPECTION\s+CERTIFICATE", text):
        raw["inspection_certificate"] = "INSPECTION CERTIFICATE"
    if re.search(r"(?i)AMENDMENT", text):
        raw["amendments"] = "AMENDMENT"
    m = re.search(r"(?i)\bMODEL[.:\s#]*([A-Z0-9\-]{3,20})", text)
    if m:
        put("model_code", m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?\s*[xX\u00D7]\s*\d+(?:\.\d+)?\s*[xX\u00D7]\s*\d+(?:\.\d+)?)", text)
    if m:
        put("dimensions", m.group(1))

    raw.update(_total_row_overrides(source_text, doc_type))

    # Deterministic presence aliases (never override an existing real value).
    if not raw.get("seller_name"):
        for k in ("beneficiary", "shipper_name", "shipper"):
            if raw.get(k):
                raw["seller_name"] = raw[k]
                break
    if raw.get("consignee_to_order") and not raw.get("consignee"):
        raw["consignee"] = raw["consignee_to_order"]
    return raw


_CANONICAL_FIELDS = (
    "invoice_number", "invoice_date", "packing_date", "bl_date", "shipped_on_board_date",
    "clean_on_board_date", "lc_date", "expiry_date", "latest_shipment_date",
    "total_amount", "lc_amount", "insurance_amount", "freight_amount", "currency",
    "seller_name", "buyer_name", "seller_address", "buyer_address", "seller_contact",
    "consignee", "consignee_name", "notify_party", "shipper_name", "shipper", "applicant", "beneficiary",
    "issuing_bank", "incoterms", "country_of_origin", "port_of_loading", "port_of_discharge",
    "airport_of_departure", "airport_of_destination", "gross_weight", "net_weight",
    "weight_unit", "number_of_packages", "cbm", "marks_and_numbers", "hs_code",
    "goods_description", "model_code", "vessel_name", "voyage_number", "flight_number",
    "container_number", "seal_number", "freight_terms", "bl_number", "bl_invoice_ref",
    "awb_number", "lc_number", "presentation_date", "executed_date", "flight_date",
    "number_of_originals",
    "partial_shipment", "transshipment", "quantity", "unit_price", "line_amount",
    "carton_ranges", "dimensions", "destination_country", "insurance_ratio",
    "charter_party", "clean_on_board", "signed_by", "to_order_of", "endorsement",
    "amendments", "certificate_of_origin", "inspection_certificate", "consignee_to_order",
)
_CANON_SET = frozenset(_CANONICAL_FIELDS)
_COMMON_FIELDS = {
    "invoice_number", "invoice_date", "packing_date", "bl_date", "total_amount",
    "currency", "seller_name", "buyer_name", "shipper_name", "consignee",
    "consignee_name",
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
                "lc_date", "expiry_date", "latest_shipment_date"},
    "BILL_OF_LADING": {"bl_number", "bl_invoice_ref", "container_number", "seal_number",
                       "freight_terms", "to_order_of", "consignee_to_order",
                       "issuing_bank", "clean_on_board", "endorsement", "charter_party",
                       "signed_by", "shipper", "number_of_originals",
                       "shipped_on_board_date", "clean_on_board_date"},
    "AIR_WAYBILL": {"awb_number", "flight_number", "airport_of_departure",
                    "airport_of_destination", "number_of_originals", "signed_by",
                    "executed_date", "flight_date", "consignee_name"},
    "LETTER_OF_CREDIT": {"lc_number", "lc_amount", "lc_date", "applicant", "beneficiary",
                         "issuing_bank", "expiry_date", "latest_shipment_date", "presentation_date",
                         "number_of_originals", "partial_shipment", "transshipment",
                         "amendments", "insurance_ratio", "insurance_amount"},
    "PACKING_LIST": {"carton_ranges", "dimensions", "container_number", "seal_number",
                     "vessel_name", "voyage_number", "marks_and_numbers", "signed_by"},
    "CUSTOMS_DECLARATION": {"hs_code", "country_of_origin", "number_of_packages",
                            "total_amount", "currency"},
    "CERTIFICATE_OF_ORIGIN": {"country_of_origin", "certificate_of_origin", "seller_name",
                              "consignee_name", "goods_description", "hs_code"},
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
    if field in {"invoice_date", "bl_date", "shipped_on_board_date", "packing_date", "lc_date", "expiry_date",
                 "presentation_date"}:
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


def _deterministic(text: str, doc_type: str, conf: float, ocr: bool = False,
                   raw_text: Optional[str] = None
                   ) -> Dict[str, Dict[str, Any]]:
    """Type-gated, junk-filtered extraction from normalized text."""
    allowed = _COMMON_FIELDS | _DOC_TYPE_SPECIFIC.get(doc_type, set())
    out: Dict[str, Dict[str, Any]] = {}
    for field, value in _extract_targeted(text, doc_type, raw_text).items():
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


def _ingest_textract(vision_fields: Dict[str, Any], text: str = "") -> Dict[str, Dict[str, Any]]:
    """Reuse adapter fields; junk-filter + normalize; cap 0.96."""
    out: Dict[str, Dict[str, Any]] = {}
    for f, v in (vision_fields or {}).items():
        if f in _META_KEYS or not isinstance(v, dict) or v.get("value") is None:
            continue
        if f not in _CANON_SET:
            continue
        val = str(v["value"]).strip()
        if _is_junk_value(val) or "|" in val:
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
        if f == "hs_code":
            digits = _clean_hs(val) or ""
            if not 4 <= len(digits) <= 10 or _is_container_serial_code(digits, text):
                continue
        conf = min(_OCR_MAX, float(v.get("confidence", 0.0) or 0.0))
        conf, warn = _sanity(f, val, conf)
        if conf < _DROP_BELOW:
            continue
        if f == "hs_code":
            val = _clean_hs(val) or val
        if f == "container_number":
            val = _clean_container(val) or val
        if f in {"gross_weight", "net_weight"}:
            val = _to_kg_str(val) or val
        if f == "voyage_number":
            m_voy = _VOY_TOKEN_RE.search(val)
            if m_voy:
                val = m_voy.group(0).strip()
        if f in {"port_of_loading", "port_of_discharge",
                 "airport_of_departure", "airport_of_destination"}:
            val = _clean_port(val) or val
        if f == "incoterms":
            val = re.sub(r"[\u00AE\u00A9@]", " ", val)
            val = re.sub(r"\s{2,}", " ", val).strip()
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

    for field in ("seller_name", "consignee", "consignee_name"):
        if field in merged:
            entry = dict(merged[field])
            entry["value"] = _clean_party_name(str(entry.get("value") or ""))
            if entry["value"]:
                merged[field] = entry
            else:
                merged.pop(field, None)

    cp("consignee", "consignee_name")
    consignee = merged.get("consignee_name") or merged.get("consignee")
    if consignee:
        pointer = re.compile(
            r"(?i)^\s*(?:SAME\s+AS\s+CONSIGNEE|AS\s+PER\s+CONSIGNEE|"
            r"SEE\s+CONSIGNEE|SAME\s+AS\s+ABOVE)\s*[.,;:]*\s*$")
        for field in ("buyer_name", "notify_party"):
            value = str(merged.get(field, {}).get("value") or "")
            if pointer.fullmatch(value):
                merged[field] = dict(consignee)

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
        if "buyer_name" not in merged:
            consignee = merged.get("consignee_name") or merged.get("consignee")
            if consignee and _company_like(str(consignee.get("value") or "")):
                merged["buyer_name"] = dict(consignee)
    if doc_type in ("PACKING_LIST", "INVOICE", "BILL_OF_LADING", "AIR_WAYBILL") \
            and "seller_name" not in merged:
        m = _COMPANY_SUFFIX_RE.search(text[:1000])
        if m:
            cand = _clean_party_name(m.group(1).strip())
            if _company_like(cand) and not _CARRIER_RE.search(cand):
                merged["seller_name"] = {"value": cand, "confidence": 0.80,
                                         "source": "deterministic_heading",
                                         "source_snippet": cand[:120]}
    if doc_type in ("PACKING_LIST", "BILL_OF_LADING"):
        cp("shipper_name", "seller_name")
    if doc_type == "PACKING_LIST":
        cp("seller_name", "shipper_name")
    if doc_type == "AIR_WAYBILL":
        cp("port_of_loading", "airport_of_departure")
        cp("port_of_discharge", "airport_of_destination")
        if "bl_date" not in merged:
            cp("bl_date", "executed_date")
        if "bl_date" not in merged:
            cp("bl_date", "flight_date")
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
                     expected_doc_type: Optional[str] = "INVOICE", slot: str = "invoice",
                     parsed: Optional[Dict[str, Any]] = None,
                     lc_active: Optional[bool] = None,
                     present_types: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Extraction-only, type-gated, slot-guarded, junk-safe, OCR-capped, never-raise."""
    t0 = time.monotonic()
    expected = str("INVOICE" if expected_doc_type is None else expected_doc_type).strip().upper()
    try:
        if parsed is None:
            parsed = {} if _parser is None else _parser.extract_text_any(path, expected)
        if not isinstance(parsed, dict):
            parsed = {}
        source_text = str(parsed.get("text") or local_text or "")
        text = _clean(source_text)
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
        det = (_deterministic(text, doc_type, det_conf, ocr_text, source_text)
               if len(text) > 40 else {})
        required = _CORE_REQUIRED if unknown else REQUIRED.get(doc_type, _CORE_REQUIRED)
        filled = sum(1 for f in required if f in det)
        coverage = 100.0 * filled / max(1, len(required))
        path_log = ["scanned:textract" if scanned else "digital:text", "deterministic:type-gated"]
        tex = _ingest_textract(vision_fields, source_text) if vision_fields else {}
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
    """F: offline regressions using the exact production failing strings.

    URDU SUMMARY (what v11 fixed):
      1. buyer_name: "TO (APPLICANT / BUYER)" header ab apni line par label hai;
         inline capture header ko reject kar ke agli line se company uthata hai.
      2. marks_and_numbers: "/" aur "C/NO." ab mehfooz hain (purana slash-strip
         hata diya gaya); sirf vessel/seal/weight/header bleed reject hota hai.
      3. consignee: "(OR ORDER)" fragment reject; join 1->4 retry se
         "TO THE ORDER OF <bank>" milta hai; consignee + consignee_to_order +
         issuing_bank teenon set hote hain. cross_matcher ab WARNING deta hai.
      4. port_of_loading / port_of_discharge: primary label pehle, PLACE OF
         RECEIPT / DELIVERY sirf fallback; 5-letter code strip + pipe split.
      5. Har label alnum-boundary guarded; koi bhi capture newline ya pipe cross
         nahi karta; table header kabhi field value nahi banta.
      6. Merge/confidence bands wahi hain jo v10 mein thay.
    """
    # --- legacy v9/v10 assertions (kept) ---
    assert not _is_junk_value("4"), "Single digit number should not be junk"
    assert not _is_junk_value("1"), "Single digit number should not be junk"
    assert _is_junk_value("01_Commercial_Invoice.html"), "Filename should be junk"
    assert _is_junk_value("C:\\Users\\file.pdf"), "Path should be junk"
    assert _is_junk_value("...") and _is_junk_value("---") and _is_junk_value("n/a")
    assert _is_junk_value("N/A") and _is_junk_value("na") and _is_junk_value("null")
    assert not _is_junk_value("SHANGHAI APEX MACHINERY CO., LTD.")
    assert not _is_junk_value("V.2611W")
    assert not _is_junk_value("RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA")
    assert _iso6346_ok("MSKU7894566"), "Valid ISO6346 must pass"
    assert not _iso6346_ok("MSKU7894562"), "Sample image number is genuinely invalid"
    assert not _iso6346_ok("MSKU7894563"), "Invalid ISO6346 must fail"

    bl = ("MAERSK LINE A/S\nBILL OF LADING FOR OCEAN TRANSPORT\n"
          "SHIPPER / EXPORTER\nSHANGHAI APEX MACHINERY CO., LTD.\n"
          "CONSIGNEE (OR ORDER)\nTO THE ORDER OF\nING BANK N.V., AMSTERDAM\n"
          "NOTIFY PARTY / ADDRESS\nROTTERDAM HEAVY INDUSTRIES B.V.\n"
          "REFERENCE / L/C NO.\nING-NL-2026-8839201\n"
          "VESSEL / VOYAGE\nMV MAERSK EDINBURGH V.2611W\nVOYAGE\nREFERENCE\n"
          "PORT OF LOADING\nShanghai, China (CNSHA)\nPORT OF DISCHARGE\nRotterdam, Netherlands (NLRTM)\n"
          "Container No. / Seal No. / Marks\nMSKU7894566\nSeal: SL9928174\n"
          "Marks & Numbers\nRHI ROTTERDAM C/NO. 1-4 MADE IN CHINA\n"
          "Vessel: MV MAERSK EDINBURGH V.2611W\n"
          "Description of Goods and Packages\nSHIPPER'S LOAD, STOW AND COUNT\n"
          "1 X 40' HC CONTAINER SAID TO CONTAIN: 4 WOODEN CRATES\n"
          "INDUSTRIAL CNC HYDRAULIC PRESS MACHINES\nHS CODE: 8428.90\nFREIGHT PREPAID\n"
          "Gross Weight (KGS)\n12,400.00 KGS\nMeasurement (CBM)\n47.06 CBM\n"
          "SHIPPED ON BOARD Date: November 20, 2026\nFREIGHT PREPAID\n")
    rb = extract_document(parsed=_det(bl, "BILL_OF_LADING"), expected_doc_type="BILL_OF_LADING")
    f = rb["fields"]
    assert f["shipper_name"]["value"] == "SHANGHAI APEX MACHINERY CO., LTD."
    assert f["shipper"]["value"] == "SHANGHAI APEX MACHINERY CO., LTD."
    assert f["consignee_to_order"]["value"].startswith("TO THE ORDER OF")
    assert f["issuing_bank"]["value"].startswith("ING BANK N.V.")
    assert "consignee" in f and f["consignee"]["value"].startswith("TO THE ORDER OF")
    assert f["voyage_number"]["value"] == "V.2611W"
    assert "MAERSK EDINBURGH" in f["vessel_name"]["value"]
    assert f["goods_description"]["value"] != "and Packages"
    assert "HYDRAULIC PRESS" in f["goods_description"]["value"]
    assert f["container_number"]["value"] == "MSKU7894566"
    assert f["hs_code"]["value"] == "842890"
    assert f["gross_weight"]["value"] == "12400.00"
    assert f["number_of_packages"]["value"] == "4"
    assert f["freight_terms"]["value"] == "PREPAID"
    assert f["bl_date"]["value"] == "November 20, 2026"
    assert f["marks_and_numbers"]["value"] == "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA"
    assert "Vessel" not in f["marks_and_numbers"]["value"]
    assert f["port_of_loading"]["value"] == "Shanghai, China"
    assert f["port_of_discharge"]["value"] == "Rotterdam, Netherlands"

    inv = ("COMMERCIAL INVOICE\nTO (APPLICANT / BUYER):\nROTTERDAM HEAVY INDUSTRIES B.V.\n"
           "INVOICE NO: APEX-2026-1142\nDate: November 15. 2026\n"
           "SELLER: SHANGHAI APEX MACHINERY CO., LTD.\nTOTAL AMOUNT: 185700.00\n"
           "CURRENCY: USD\nHS CODE: 8428.90\nINCOTERMS: CIF Rotterdam Incoterms\u00AE 2020\n"
           "COUNTRY OF ORIGIN: P.R. China\nPORT OF LOADING: SHANGHAI\n"
           "PORT OF DISCHARGE: LOS ANGELES\n")
    pi = {"text": inv, "is_scanned": False, "_ocr_text": False, "extraction_confidence": 0.99,
          "detection": {"detected_type": "INVOICE", "slot_mismatch": False, "action": "accept"}}
    ri = extract_document(parsed=pi, expected_doc_type="INVOICE")
    fi = ri["fields"]
    assert fi["buyer_name"]["value"] == "ROTTERDAM HEAVY INDUSTRIES B.V."
    assert fi["invoice_date"]["value"] == "November 15. 2026"
    assert fi["hs_code"]["value"] == "842890"
    assert "Rotterdam" in fi["incoterms"]["value"]
    assert fi["invoice_number"]["confidence"] == 0.97

    pl = ("PACKING LIST\nCONSIGNEE\nROTTERDAM HEAVY INDUSTRIES B.V.\n"
          "Packing List No: PL-APEX-2026-1142\nCONSIGNEE\nPacking List No\n"
          "Container No: MSKU7894566 (40' HC)\nSeal No: SL9928174\n"
          "TOTAL\n4 WOODEN CRATES\n4 UNITS\nGross Weight: 12,400.00 KGS\n"
          "Net Weight: 11,800.00 KGS\nMeasurement: 47.06 CBM\n"
          "PORT OF LOADING: Shanghai\nSELLER: SHANGHAI APEX MACHINERY CO., LTD.\n"
          "MARKS & NUMBERS\nRHI ROTTERDAM C/NO. 1-4 MADE IN CHINA\n")
    rp = extract_document(parsed=_det(pl, "PACKING_LIST"), expected_doc_type="PACKING_LIST")
    fp = rp["fields"]
    assert fp.get("buyer_name", {}).get("value") != "Packing List No"
    assert fp["number_of_packages"]["value"] == "4"
    assert fp["container_number"]["value"] == "MSKU7894566"
    assert _iso6346_ok(fp["container_number"]["value"])
    assert fp["gross_weight"]["value"] == "12400.00"
    assert fp["marks_and_numbers"]["value"] == "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA"

    det = {"seller_name": {"value": "EXPORTER", "confidence": 0.88, "source": "deterministic_textract"}}
    tex = {"seller_name": {"value": "SHANGHAI APEX MACHINERY CO., LTD.", "confidence": 0.94,
                           "source": "aws_textract"}}
    m, rev = _merge(det, tex, True)
    assert m["seller_name"]["value"] == "SHANGHAI APEX MACHINERY CO., LTD."
    m2, _ = _merge({"buyer_name": {"value": "Packing List No", "confidence": 0.9,
                                   "source": "deterministic_textract"}}, {}, True)
    assert "buyer_name" not in m2
    dd = {"total_amount": {"value": "185700.00", "confidence": 0.97, "source": "deterministic"}}
    tt = {"total_amount": {"value": "185700.00", "confidence": 0.92, "source": "aws_textract"}}
    m3, _ = _merge(dd, tt, False)
    assert m3["total_amount"]["confidence"] == 0.97
    rg = extract_document(parsed={"text": None, "detection": "bad"}, expected_doc_type="INVOICE")
    assert isinstance(rg, dict) and "fields" in rg

    # --- G.1 INVOICE buyer_name (exact production layout) ---
    t1 = "COMMERCIAL INVOICE\nTO (APPLICANT / BUYER):\nROTTERDAM HEAVY INDUSTRIES B.V.\n"
    r1 = extract_document(parsed=_det(t1, "INVOICE"), expected_doc_type="INVOICE")
    assert r1["fields"]["buyer_name"]["value"] == "ROTTERDAM HEAVY INDUSTRIES B.V."

    # --- G.2 PACKING LIST marks (slash preserved, no Vessel bleed) ---
    t2 = ("PACKING LIST\nMARKS & NUMBERS\nRHI ROTTERDAM C/NO. 1-4 MADE IN CHINA\n"
          "Vessel: MV MAERSK EDINBURGH V.2611W\n")
    r2 = extract_document(parsed=_det(t2, "PACKING_LIST"), expected_doc_type="PACKING_LIST")
    mk2 = r2["fields"]["marks_and_numbers"]["value"]
    assert mk2 == "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA", mk2
    assert "Vessel" not in mk2 and "Container" not in mk2

    # --- G.3 BL To-Order consignee + cross_matcher WARNING ---
    t3 = "BILL OF LADING\nCONSIGNEE (OR ORDER)\nTO THE ORDER OF ING BANK N.V., AMSTERDAM\n"
    r3 = extract_document(parsed=_det(t3, "BILL_OF_LADING"), expected_doc_type="BILL_OF_LADING")
    f3 = r3["fields"]
    assert f3["consignee"]["value"] == "TO THE ORDER OF ING BANK N.V., AMSTERDAM"
    assert f3["consignee_to_order"]["value"] == f3["consignee"]["value"]
    assert f3["issuing_bank"]["value"].startswith("ING BANK N.V.")
    try:
        from .cross_matcher import run_cross_match as _rcm
    except Exception:
        try:
            from cross_matcher import run_cross_match as _rcm  # type: ignore
        except Exception:
            _rcm = None
    if _rcm is not None:
        rx = _rcm({"invoice": {"buyer_name": {"value": "ROTTERDAM HEAVY INDUSTRIES B.V."}},
                   "bill_of_lading": r3})
        x02 = [c for c in rx["checks"] if c["code"] == "X02_CONSIGNEE"]
        assert x02 and all(c["status"] == "WARNING" for c in x02), x02

    # --- G.4 BL port priority ---
    t4 = ("BILL OF LADING\n"
          "PLACE OF RECEIPT: Shanghai Container Terminal (CY)\n"
          "PORT OF LOADING: Shanghai, China (CNSHA)\n"
          "PLACE OF DELIVERY: Rotterdam Maasvlakte Terminal (CY)\n"
          "PORT OF DISCHARGE: Rotterdam, Netherlands (NLRTM)\n")
    r4 = extract_document(parsed=_det(t4, "BILL_OF_LADING"), expected_doc_type="BILL_OF_LADING")
    assert r4["fields"]["port_of_loading"]["value"] == "Shanghai, China"
    assert r4["fields"]["port_of_discharge"]["value"] == "Rotterdam, Netherlands"
    assert "Container Terminal" not in r4["fields"]["port_of_loading"]["value"]

    # --- G.5 negative / positive boundary regex tests ---
    assert "net_weight" not in _extract_targeted("Waalhavenweg 45, 3089 JK Rotterdam")
    assert "country_of_origin" not in _extract_targeted("Number of Originals: THREE (3)")
    assert _extract_targeted("Number of Originals: THREE (3)")["number_of_originals"] == "3"
    assert _extract_targeted("N.W. 11,800.00 KGS")["net_weight"] == "11800.00"
    assert _extract_targeted("G.W. 12,400.00 KGS")["gross_weight"] == "12400.00"
    assert _extract_targeted(
        "INVOICE NO: CEVA-UK-\n882")["invoice_number"] == "CEVA-UK-882"
    assert "seller_name" not in _extract_targeted(
        "COMMERCIAL INVOICE\nAPPLICANT: BUYER COMPANY\nBUYER: IMPORTER COMPANY", "INVOICE")
    assert _extract_targeted(
        "BENEFICIARY / EXPORTER: EXPORT COMPANY\nAPPLICANT / BUYER: IMPORT COMPANY",
        "INVOICE")["seller_name"] == "EXPORT COMPANY"
    port_row = "PORT OF DISCHARGE: GOTHENBURG, SWEDEN  Incoterms: CIF named place"
    assert _extract_targeted(port_row, raw_text=port_row)["port_of_discharge"] == \
        "GOTHENBURG, SWEDEN"
    assert _extract_targeted(
        "INCOTERMS: CIF GOTHENBURG / CAD\nBUYER: NORDIC RETAIL GROUP AB")[
            "incoterms"] == "CIF GOTHENBURG"
    assert _extract_targeted(
        "INCOTERMS: CIF GOTHENBURG NORDIC RETAIL GROUP AB\n"
        "BUYER: NORDIC RETAIL GROUP AB")["incoterms"] == "CIF GOTHENBURG"
    assert _extract_targeted(
        "PORT OF DISCHARGE: GOTHENBURG, SWEDEN\tIncoterms: CIF")[
            "port_of_discharge"] == "GOTHENBURG, SWEDEN"
    for header in ("10 Digit HS Code", "8 Digit HS Code", "6 Digit HS Code",
                   "HS Tariff", "Customs Code"):
        table = f"{header} | Description\n8471.30 | Electronic equipment"
        assert _extract_targeted(table, "PACKING_LIST")["hs_code"] == "847130", header
    assert _extract_targeted("HS Code: 9021840\nContainer No: MSKU9021840",
                             "BILL_OF_LADING").get("hs_code") is None
    assert _extract_targeted("HS Code: 8428.90", "BILL_OF_LADING")["hs_code"] == "842890"
    assert _extract_targeted("Net Weight: 19,850.00 KGS",
                             "PACKING_LIST").get("hs_code") is None
    assert _extract_targeted(
        "Seal No: MSKU9021840\nContainer No: MSKU9021840",
        "BILL_OF_LADING").get("seal_number") is None

    # --- G.6 table header row must set nothing ---
    hdr = "Marks & Numbers | HS Code | Description of Goods | Qty | Unit Price | Total Amount\n"
    rh = extract_document(parsed=_det(hdr, "PACKING_LIST"), expected_doc_type="PACKING_LIST")
    for bad in ("goods_description", "marks_and_numbers", "hs_code",
                "unit_price", "quantity", "total_amount"):
        assert bad not in rh["fields"], (bad, rh["fields"].get(bad))

    # --- G.8 dates ---
    assert _extract_targeted("INVOICE DATE: November 15. 2026")["invoice_date"] == "November 15. 2026"
    assert _extract_targeted("SHIPPED ON BOARD Date: November 20, 2026")["bl_date"] == "November 20, 2026"
    for label, date in (("ON BOARD:", "20 NOV 2026"),
                        ("CLEAN ON BOARD DATE:", "20-NOV-2026"),
                        ("DATE OF SHIPPING:", "20 November 2026"),
                        ("SHIPPED ON BOARD DATE:", "09-JUN-2025")):
        extracted = _extract_targeted(f"{label} {date}", "BILL_OF_LADING")
        assert extracted["bl_date"] == date
        assert extracted["shipped_on_board_date"] == date
    assert _extract_targeted(
        "CLEAN ON BOARD DATE: 22 NOVEMBER 2026", "BILL_OF_LADING")[
            "clean_on_board_date"] == "22 NOVEMBER 2026"
    swift = _extract_targeted(
        ":20: CREDIT-REF-7\n:31D: 261231 NEW YORK\n:44C: 261130")
    assert swift["lc_number"] == "CREDIT-REF-7"
    assert swift["expiry_date"] == "2026-12-31"
    assert swift["latest_shipment_date"] == "2026-11-30"
    assert _extract_targeted("ORIGINALS: THREE (3)")["number_of_originals"] == "3"
    assert _extract_targeted("3 Originals")["number_of_originals"] == "3"
    for execution_text in (
            "ISSUED BY: CARRIER COMPANY", "AS AGENT FOR THE CARRIER",
            "SIGNED BY: CARRIER COMPANY", "FOR AND ON BEHALF OF THE CARRIER",
            "AUTHORIZED SIGNATORY: CARRIER COMPANY", "SURRENDERED"):
        assert "SIGNED BY" in _extract_targeted(execution_text)["signed_by"].upper()

    # --- G.11 party roles, referential pointers, and AWB field bridge ---
    no_seller = _alias_fields({
        "buyer_name": {"value": "BUYER COMPANY", "confidence": 0.9},
        "applicant": {"value": "APPLICANT COMPANY", "confidence": 0.9},
        "consignee": {"value": "CONSIGNEE COMPANY", "confidence": 0.9},
        "signed_by": {"value": "CARRIER COMPANY", "confidence": 0.9},
    }, "INVOICE")
    assert "seller_name" not in no_seller
    assert _clean_party_name(
        "GLOBAL IMPORTS LTD. No. 888 Century Avenue, Shanghai") == "GLOBAL IMPORTS LTD."
    assert _clean_party_name(
        "GLOBAL IMPORTS LTD. Waalhavenweg 45, 3089 JK Rotterdam") == "GLOBAL IMPORTS LTD."
    assert _extract_targeted(
        "SELLER: GLOBAL IMPORTS LTD. No. 888 Century Avenue, Shanghai")["seller_name"] == \
        "GLOBAL IMPORTS LTD."
    aliased = _alias_fields({
        "consignee": {"value": "GLOBAL IMPORTS LTD.", "confidence": 0.9},
        "buyer_name": {"value": "SAME AS CONSIGNEE", "confidence": 0.8},
        "notify_party": {"value": "SEE CONSIGNEE", "confidence": 0.8},
    }, "BILL_OF_LADING")
    assert aliased["buyer_name"]["value"] == "GLOBAL IMPORTS LTD."
    assert aliased["notify_party"]["value"] == "GLOBAL IMPORTS LTD."
    invoice_buyer = _alias_fields({
        "consignee_name": {"value": "IMPORT COMPANY LTD.", "confidence": 0.9},
    }, "INVOICE")
    assert invoice_buyer["buyer_name"]["value"] == "IMPORT COMPANY LTD."
    assert _extract_targeted(
        "Invoice No: CEVA-UK-\n882", "INVOICE")["invoice_number"] == "CEVA-UK-882"
    assert _alias_fields({
        "consignee_name": {"value": "IMPORT COMPANY LTD.", "confidence": 0.9},
        "buyer_name": {"value": "SAME AS CONSIGNEE", "confidence": 0.8},
    }, "INVOICE")["buyer_name"]["value"] == "IMPORT COMPANY LTD."
    awb = _alias_fields({
        "airport_of_departure": {"value": "Origin Airport", "confidence": 0.9},
        "airport_of_destination": {"value": "Destination Airport", "confidence": 0.9},
        "flight_date": {"value": "20 NOV 2026", "confidence": 0.9},
    }, "AIR_WAYBILL")
    assert awb["port_of_loading"]["value"] == "Origin Airport"
    assert awb["port_of_discharge"]["value"] == "Destination Airport"
    assert awb["bl_date"]["value"] == "20 NOV 2026"

    # --- G.12 packing-list net weight follows its own table column ---
    for table in (
        "PACKING LIST\nCBM | NET WEIGHT\n47.06 | 11,800.00 KGS\n",
        "PACKING LIST\nNET WEIGHT | VOLUME\n11,800.00 KGS | 47.06\n",
    ):
        assert _extract_targeted(table, "PACKING_LIST")["net_weight"] == "11800.00"
    multi_page = (
        "PACKING LIST\nPackages: 100 CARTONS\nNet Weight: 4,000 KGS\n\f"
        "Description | Packages | Net Weight | Gross Weight | CBM | Quantity | Total Amount\n"
        "TOTAL | 500 CARTONS | 19,850.00 KGS | 20,100 KGS | 48.2 | 5,000 UNITS | 10,000.00")
    totals = _extract_targeted(multi_page, "PACKING_LIST")
    assert totals["number_of_packages"] == "500"
    assert totals["net_weight"] == "19850.00"
    assert totals["gross_weight"] == "20100.00"
    assert totals["cbm"] == "48.20"
    assert totals["quantity"] == "5000"
    assert totals["total_amount"] == "10,000.00"
    assert _extract_targeted(
        "VESSEL: MV OCEAN CARRIER (see clause 16.1 of the credit)").get(
            "vessel_name") == "MV OCEAN CARRIER"
    assert "goods_description" not in _extract_targeted(
        "DESCRIPTION OF GOODS\nTOTAL INVOICE\n")
    assert _extract_targeted("MARKS: ITEM-1 & Nos\n").get("marks_and_numbers") == "ITEM-1"
    assert _extract_targeted("SURRENDERED\n")["signed_by"] == "SIGNED BY"

    # --- G.9 merge confidence bands ---
    dlo = {"cbm": {"value": "47.06", "confidence": 0.64, "source": "deterministic_textract"}}
    thi = {"cbm": {"value": "48.50", "confidence": 0.92, "source": "aws_textract"}}
    m5, rev5 = _merge(dlo, thi, True)
    assert m5["cbm"]["value"] == "48.50" and "cbm" in rev5
    dhi = {"model_code": {"value": "HP-5000X", "confidence": 0.93, "source": "deterministic_textract"}}
    tlo = {"model_code": {"value": "HP-5000", "confidence": 0.86, "source": "aws_textract"}}
    m6, rev6 = _merge(dhi, tlo, True)
    assert m6["model_code"]["value"] == "HP-5000X" and "model_code" in rev6

    # --- PL seller fallback from signature block ---
    pl2 = ("PACKING LIST\nSHANGHAI APEX MACHINERY CO., LTD.\nNo. 888 Century Avenue, Shanghai\n"
           "Packing List No: PL-2\nGross Weight: 12,400.00 KGS\nNet Weight: 11,800.00 KGS\n"
           "Measurement: 47.06 CBM\nTOTAL\n4 WOODEN CRATES\n"
           "For and on behalf of SHANGHAI APEX MACHINERY CO., LTD.\n")
    rp2 = extract_document(parsed=_det(pl2, "PACKING_LIST"), expected_doc_type="PACKING_LIST")
    assert rp2["fields"]["seller_name"]["value"] == "SHANGHAI APEX MACHINERY CO., LTD."

    # --- G.10 never-raise ---
    for junk in (None, 123, "x", {"text": 5}, {"detection": []}):
        assert isinstance(extract_document(parsed=junk), dict)
    print("extraction_pipeline self-test OK")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()