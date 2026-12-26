r"""FalcTrust — text_normalizer.py (v3 FINAL: TEXT -> TEXT, COLLISION-FREE).
ONE job: turn raw engine/OCR text into clean, label-per-line text BEFORE any
field regex runs. Owns: NFKC cleaning, markdown/pipe/table handling, SWIFT
MT700 tag parsing (+YYMMDD dates), inline multi-KV splitting, legal-clause
stripping. It NEVER decides field values and NEVER imports field_extractors
or extraction_pipeline (one-way dependency: contracts <- normalizer).

WHY THIS VERSION CANNOT REGRESS (structural fixes, not patches):
 N1  ESCAPED PIPES ARE CONTENT, NOT COLUMNS: "\|" is protected before column
     splitting and restored inside the cell, so an AWB/PL description cell
     that contains "DESC\| HS: x\| NET WT: y\| VOL: z\| INV: n" can never
     explode the column count and drop the whole row.
 N2  TOLERANT HEADER/DATA ALIGNMENT: markdown separator rows and empty rows
     are ignored; repeated headers replace the previous map; a data row may
     carry one extra leading row-label cell; every mapped pair is
     type-validated per column kind (weight / amount / count / volume / text)
     so marks like "C/NO. 1-50" can never become a weight, and "5 UNITS" or
     "USA" are no longer rejected as values.
 N3  INLINE MULTI-KV SPLITTING: a line carrying several "Label: value" pairs
     (ports, vessel+POL, invoice no+date+currency+incoterms, ship date+AWB+
     invoice+payment) is split into one line per label. Longest-label-first
     matching means "Total Net Weight" is never cut into "Net Weight".
 N4  SWIFT TAGS SURVIVE ANY LAYOUT: tags may be indented or wrapped in table
     pipes ("| |:20:"); continuation lines may be pipe-wrapped; label cells
     are recognised generically (whitelist OR digit-less short label for
     single-value tags) so unknown bank wording can never swallow the value,
     while free-text tags (:45A:/:46A:/:47A:) keep their full description.
 N5  AMOUNTS KEEP THEIR MEANING: thousands commas are preserved ("50,000.00")
     and a European decimal comma is normalised ("185700,00" -> "185700.00").
 N6  YYMMDD IS CALENDAR-VALIDATED (261332 can never become a date).
 N7  DUPLICATE LINES ARE COLLAPSED: repeated table rows can no longer inflate
     any downstream score, and the transformation is idempotent.
 N8  NEVER-RAISE: every entry point coerces its input; junk yields "" / {}.
 N9  VALUES ARE NEVER MANGLED: "/" and "C/NO." survive; only legal-clause
     parentheticals are stripped, and only from the explicit helper.

CONTRACT (unchanged): normalize_text(text) -> (expanded_text, swift_fields).
Helpers kept importable: clean_text, strip_clause, swift_date, parse_mt700,
swift_to_canonical, expand_pipes, _is_valueish, _pair_ok.
ROLLBACK: keep text_normalizer.py.bak; single-file swap restores v2.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from . import extraction_contracts as C

# --------------------------------------------------------------- cleaning --
_ZERO_WIDTH = re.compile(r"[\u200b\u200c\u200d\u200e\u200f\ufeff]")
_MD_SEP_RE = re.compile(r"^[\s|:\-]+$")
_CLAUSE_PAREN_RE = re.compile(r"\([^)]*(?:clause|terms|subject\s+to|see)[^)]*\)", re.I)

# ------------------------------------------------------------- cell grammar --
_LABEL_CELL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 /&()#.,'\-]{0,47}$")
_COL_HINT_RE = re.compile(
    r"(?i)(weight|cbm|volume|measure|qty|quantity|price|value|amount|marks|numbers|"
    r"description|nature|packages?|pkgs|pieces|units?|cartons?|crates?|boxes|hs|origin|"
    r"country|container|seal|voyage|vessel|port|airport|date|no\.?|number|chargeable)")
_NOT_HEADER = frozenset({
    "ALLOWED", "PROHIBITED", "NOT ALLOWED", "PREPAID", "COLLECT", "NA", "N/A",
    "YES", "NO", "UNIT", "UNITS", "PCS", "PIECES", "KGS", "KG", "LBS", "LB",
    "CBM", "M3", "USD", "EUR", "GBP", "AED", "SAR", "CNY", "JPY", "PKR", "INR",
})
_VALUE_WORDS = _NOT_HEADER
_WEIGHT_HDR = re.compile(r"(?i)weight")
_AMOUNT_HDR = re.compile(r"(?i)(value|amount|price|total\s*\()")
_COUNT_HDR = re.compile(r"(?i)(packages?|pkgs|pieces|units?|qty|quantity|cartons?|crates?|boxes|no\.?\s+of)")
_CBM_HDR = re.compile(r"(?i)(cbm|volume|measure)")
_HS_HDR = re.compile(r"(?i)\bhs\b|\bhts\b")
_CELL_WEIGHT = re.compile(r"^\s*-?\d[\d,]*\.?\d*\s*(?:KGS?|KILOGRAMS?|LBS?|LB|POUNDS?|MTS?|TONNES?|TONS?|G|GR)?\s*$", re.I)
_CELL_AMOUNT = re.compile(r"^\s*(?:[A-Z]{3}\s*)?-?\d[\d,]*\.?\d*\s*(?:[A-Z]{3})?\s*$", re.I)
_CELL_COUNT = re.compile(r"^\s*\d[\d,]*\s*(?:[A-Za-z][A-Za-z ]{0,20})?\s*$")
_CELL_CBM = re.compile(r"^\s*\d[\d,]*\.?\d*\s*(?:CBM|M3|CUBIC\s+MET(?:RE|ER)S?)?\s*$", re.I)
_CELL_HS = re.compile(r"^\s*\d[\d.\s]{3,19}\s*$")

# --------------------------------------------------------- inline KV labels --
# Longest-first so "Total Net Weight" wins over "Net Weight" at the same spot.
_KV_LABELS: Tuple[str, ...] = (
    r"NUMBER\s+OF\s+PACKAGES(?:\s+IN\s+SHIPMENT)?",
    r"TOTAL\s+NET\s+WEIGHT(?:\s*\([^)]*\))?",
    r"TOTAL\s+GROSS\s+WEIGHT(?:\s*\([^)]*\))?",
    r"TOTAL\s+DECLARED\s+VALUE", r"TOTAL\s+INVOICE\s+VALUE",
    r"TERMS\s+OF\s+SALE\s*\(\s*INCOTERMS\s*\)",
    r"AIR\s+WAYBILL\s+NO\.?(?:\s*/\s*TRACKING\s+NO\.?)?",
    r"NATURE\s+AND\s+QUANTITY\s+OF\s+GOODS",
    r"DESCRIPTION\s+OF\s+GOODS(?:\s+AND\s+PACKAGES)?",
    r"CLEAN\s+ON\s+BOARD\s+DATE", r"SHIPPED\s+ON\s+BOARD\s+DATE",
    r"ON\s+BOARD\s+DATE", r"DATE\s+OF\s+SHIPPING",
    r"EXECUTED\s*(?:ON)?\s*\(?\s*DATE\s*\)?",
    r"SENDER\s*(?:DETAILS)?\s*/?\s*COMPANY",
    r"RECEIVER\s*(?:DETAILS)?\s*/?\s*COMPANY",
    r"COMPANY\s+NAME\s*/?\s*ADDRESS",
    r"COUNTRY\s*/\s*TERR\.?\s+OF\s+MFR",
    r"DOCUMENTARY\s+CREDIT\s+NO\.?",
    r"NUMBER\s+OF\s+ORIGINALS?", r"PACKAGES?\s*&\s*DESCRIPTION",
    r"CONTAINER\s*/\s*SEAL", r"VESSEL\s*/?\s*VOYAGE",
    r"AIRPORT\s+OF\s+DEPARTURE", r"AIRPORT\s+OF\s+DESTINATION",
    r"DEPARTURE\s+AIRPORT", r"DESTINATION\s+AIRPORT",
    r"PORT\s+OF\s+LOADING", r"PORT\s+OF\s+DISCHARGE",
    r"PLACE\s+OF\s+RECEIPT", r"PLACE\s+OF\s+DELIVERY",
    r"FINAL\s+DESTINATION", r"LOCATION\s+OF\s+ORIGIN",
    r"COUNTRY\s+OF\s+ORIGIN", r"COUNTRY\s+OF\s+DESTINATION",
    r"NET\s+WEIGHT(?:\s*\([^)]*\))?", r"GROSS\s+WEIGHT(?:\s*\([^)]*\))?",
    r"UNIT\s+WEIGHT(?:\s*\([^)]*\))?", r"CHARGEABLE\s+WEIGHT",
    r"UNIT\s+OF\s+MEASURE", r"UNIT\s+PRICE", r"UNIT\s+VALUE",
    r"INVOICE\s*(?:NO|NUMBER|NUM|#)\.?", r"INVOICE\s+DATE", r"INVOICE\s+REF",
    r"SHIPPING\s+DATE", r"SHIP\s+DATE", r"PACKING\s+LIST\s+DATE",
    r"PAYMENT\s+TERMS", r"PACKAGE\s+TYPE", r"FREIGHT\s+TERMS",
    r"TOTAL\s+PKGS", r"TOTAL\s+UNITS", r"TOTAL\s+VOLUME",
    r"TOTAL\s+VALUE", r"TOTAL\s+AMOUNT", r"TOTAL\s+QTY",
    r"TOTAL\s*\(\s*[A-Z]{3}\s*\)", r"GRAND\s+TOTAL", r"AMOUNT\s+DUE",
    r"NO\.?\s+OF\s+PACKAGES", r"NO\.?\s+OF\s+UNITS", r"NO\.?\s+OF\s+PIECES",
    r"NOTIFY\s+PARTY(?:\s*/?\s*ADDRESS)?", r"MARKS\s*(?:&|AND)\s*(?:NUMBERS?|NOS?)",
    r"SHIPPING\s+MARKS", r"MARKS", r"SEAL(?:\s+NO\.?)?", r"CONTAINER(?:\s+NO\.?)?",
    r"MAWB(?:\s+NO\.?)?", r"HAWB(?:\s+NO\.?)?", r"AWB(?:\s+NO\.?)?",
    r"FLIGHT\s*/?\s*(?:DATE|NO|NUMBER)?", r"ORIGINALS",
    r"HS\s+CODE", r"HS", r"HTS", r"NET\s+WT", r"VOL", r"INV",
    r"SENDER\s+VAT\s*/\s*EIN", r"VAT\s*/\s*EIN", r"TAX\s*ID\s*#?",
    r"L/C\s*(?:NO|NUMBER)\.?", r"LC\s*(?:NO|NUMBER)\.?", r"B/L\s*(?:NO|NUMBER)\.?",
    r"EXPIRY\s+DATE", r"PRESENTATION\s+DATE", r"DATE\s+OF\s+ISSUE",
    r"ISSUING\s+BANK", r"ISSUED\s+BY", r"SIGNED\s+BY", r"AS\s+AGENT",
    r"AUTHORIZED\s+SIGNATORY", r"BENEFICIARY\s*/?\s*EXPORTER",
    r"APPLICANT\s*/?\s*BUYER", r"SHIPPER\s*/?\s*EXPORTER",
    r"BENEFICIARY", r"APPLICANT", r"CONSIGNEE", r"SHIPPER", r"EXPORTER",
    r"IMPORTER", r"SELLER", r"BUYER", r"RECEIVER", r"SENDER",
    r"INCOTERMS", r"FREIGHT", r"MEASUREMENT", r"VOLUME", r"CBM",
    r"QUANTITY", r"QTY", r"ORIGIN", r"CURRENCY", r"VOYAGE", r"VESSEL",
    r"DATE",
)
_KV_LABEL_RE = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(_KV_LABELS) + r")\s*:", re.I)

# ------------------------------------------------------------------- SWIFT --
_SWIFT_TAG_RE = re.compile(r"^[ \t|]*:(\d{2}[A-Z]?):[ \t]*(.*)$")
_SWIFT_SINGLE_TAGS = frozenset({
    "20", "31C", "31D", "32B", "40A", "40E", "43P", "43T",
    "44A", "44B", "44C", "44E", "44F", "48", "50", "59", "71D",
})
_SWIFT_LABEL_CELLS = re.compile(
    r"(?i)^(?:credit\s+number|documentary\s+credit\s+number|transshipment|transhipment|"
    r"partial\s+shipments?|date\s+and\s+place\s+of\s+expiry|date\s+of\s+issue|"
    r"period\s+for\s+presentation|applicant|beneficiary|description\s+of\s+goods|"
    r"documents\s+required|additional\s+conditions|port\s+of\s+loading|"
    r"port\s+of\s+discharge|place\s+of\s+taking\s+in\s+charge|place\s+of\s+final\s+destination|"
    r"latest\s+date\s+of\s+shipment|amount|currency\s+code,?\s*amount|"
    r"currency\s+and\s+amount|form\s+of\s+credit|applicable\s+rules|charges|"
    r"sender\s+to\s+receiver\s+information|instructions)\s*:?$")
_LEAD_LABEL_RE = re.compile(
    r"(?i)^(?:credit\s+number|currency\s+(?:and|code,?)\s*amount|date\s+and\s+place\s+of\s+expiry|"
    r"date\s+of\s+issue|partial\s+shipments?|transhipment|transshipment|period\s+for\s+presentation|"
    r"port\s+of\s+loading|port\s+of\s+discharge|applicant|beneficiary|description\s+of\s+goods)"
    r"\s*[:\-]?\s*")
_SWIFT_FIELD_MAP = {
    "20": "lc_number", "43P": "partial_shipment", "43T": "transshipment",
    "44A": "place_of_receipt", "44B": "place_of_delivery",
    "44E": "port_of_loading", "44F": "port_of_discharge",
    "45A": "goods_description", "50": "applicant", "59": "beneficiary",
}
_CUR_RE = re.compile(r"\b([A-Z]{3})\b")
_AMT_RE = re.compile(r"([0-9][0-9.,]*)")
_DATE6_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
_GENERIC_DATE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|[A-Za-z]+ \d{1,2}[.,]?\s*\d{4}|\d{1,2}[\s\-/.][A-Za-z]{3,9}[\s\-/.]?\d{4})")
_MAX_LINES = 5000


# ---------------------------------------------------------------- utilities --
def clean_text(t: Any) -> str:
    """NFKC + zero-width removal + space collapse; newlines and tabs preserved."""
    s = unicodedata.normalize("NFKC", "" if t is None else str(t))
    s = s.replace("\u00a0", " ").replace("\u2007", " ").replace("\u202f", " ")
    s = _ZERO_WIDTH.sub("", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r" {2,}", " ", s)
    return "\n".join(ln.rstrip() for ln in s.split("\n")).strip()


def strip_clause(val: Any) -> str:
    """Remove parenthetical legal clauses; never touch slashes or commas."""
    return _CLAUSE_PAREN_RE.sub(" ", "" if val is None else str(val)).strip(" ,;")


def swift_date(val: Any) -> Optional[str]:
    """YYMMDD -> ISO (calendar-validated); else return a generic date token."""
    s = "" if val is None else str(val)
    m = _DATE6_RE.search(s)
    if m:
        raw = m.group(1)
        yy, mm, dd = int(raw[0:2]), int(raw[2:4]), int(raw[4:6])
        year = 2000 + yy if yy <= 70 else 1900 + yy
        try:
            return date(year, mm, dd).isoformat()
        except ValueError:
            return None
    g = _GENERIC_DATE_RE.search(s)
    return g.group(1) if g else None


def _norm_amount(raw: Any) -> str:
    """Keep thousands commas; normalise a European decimal comma."""
    v = re.sub(r"[^0-9.,]", "", "" if raw is None else str(raw))
    if not v:
        return ""
    if "," in v and "." in v:
        if v.rfind(",") > v.rfind("."):
            v = v.replace(".", "").replace(",", ".")
    elif "," in v:
        head, _, tail = v.rpartition(",")
        if head and len(tail) == 2:
            v = head.replace(",", "") + "." + tail
    return v


def _cells_of(line: Any) -> List[str]:
    """N1: split on REAL pipes only; escaped '\\|' stays inside the cell."""
    s = "" if line is None else str(line)
    if "|" not in s:
        v = s.strip()
        return [v] if v else []
    protected = s.replace("\\|", "\x00")
    parts = [p.replace("\x00", "|").strip() for p in protected.split("|")]
    return [p for p in parts if p]


def _is_label_cell(cell: str) -> bool:
    c = (cell or "").strip()
    return bool(c) and ":" not in c and not re.search(r"\d", c) \
        and bool(_LABEL_CELL_RE.match(c)) and c.upper() not in _NOT_HEADER


def _is_valueish(cell: str) -> bool:
    c = (cell or "").strip()
    if not c:
        return False
    if re.search(r"\d", c):
        return True
    if c.upper() in _VALUE_WORDS or c.upper().startswith(("TO ORDER", "TO THE ORDER")):
        return True
    return ":" in c and not c.endswith(":")


def _header_kind(header: str) -> str:
    h = header or ""
    if _HS_HDR.search(h):
        return "hs"
    if _WEIGHT_HDR.search(h):
        return "weight"
    if _CBM_HDR.search(h):
        return "cbm"
    if _AMOUNT_HDR.search(h):
        return "amount"
    if _COUNT_HDR.search(h):
        return "count"
    return "text"


def _pair_ok(header: str, cell: str) -> bool:
    """N2: per-column-kind validation; text columns accept alphabetic values."""
    v = (cell or "").strip()
    if not v or C.is_junk_value(v):
        return False
    kind = _header_kind(header)
    if kind == "weight":
        return bool(_CELL_WEIGHT.match(v)) and not re.search(r"(?i)\bCBM\b", v)
    if kind == "cbm":
        return bool(_CELL_CBM.match(v))
    if kind == "amount":
        return bool(_CELL_AMOUNT.match(v))
    if kind == "count":
        return bool(_CELL_COUNT.match(v))
    if kind == "hs":
        return bool(_CELL_HS.match(v))
    return True


def _split_kv(line: str) -> List[str]:
    """N3: one line per 'Label:' occurrence (longest-label-first)."""
    s = (line or "").strip()
    if not s:
        return []
    starts = [m.start() for m in _KV_LABEL_RE.finditer(s)]
    if len(starts) <= 1:
        return [s]
    parts: List[str] = []
    head = s[:starts[0]].strip(" |")
    if head:
        parts.append(head)
    for i, st in enumerate(starts):
        en = starts[i + 1] if i + 1 < len(starts) else len(s)
        seg = s[st:en].strip(" |")
        if seg:
            parts.append(seg)
    return parts or [s]


def _cell_sublines(cell: str) -> List[str]:
    """N1: a restored-pipe cell holding sub-fields becomes several lines."""
    c = (cell or "").strip()
    if "|" not in c:
        return [c] if c else []
    pieces = [p.strip() for p in c.split("|") if p.strip()]
    if len(pieces) >= 2 and any(":" in p for p in pieces):
        return pieces
    return [c]


def _emit_value(out: List[str], header: str, cell: str) -> None:
    """Emit 'Header: first-piece' plus any labelled sub-pieces as own lines."""
    pieces = _cell_sublines(cell)
    if not pieces:
        return
    out.extend(_split_kv(f"{header}: {pieces[0]}"))
    for extra in pieces[1:]:
        out.extend(_split_kv(extra))


# ------------------------------------------------------------ pipe expansion --
def expand_pipes(lines: Any) -> List[str]:
    """Markdown/pipe/table -> clean label-per-line text (idempotent)."""
    if lines is None:
        return []
    if isinstance(lines, str):
        lines = lines.splitlines()
    src: List[str] = [str(x) for x in lines][:_MAX_LINES]
    out: List[str] = []
    headers: Dict[int, List[str]] = {}
    for raw in src:
        line = raw.rstrip()
        if not line.strip():
            headers.clear()
            if out and out[-1] != "":
                out.append("")
            continue
        if "-" in line and _MD_SEP_RE.fullmatch(line):
            continue
        if line.count("\t") >= 2:
            line = line.replace("\t", " | ")
        cells = _cells_of(line)
        if not cells:
            continue
        if len(cells) == 1:
            for piece in _cell_sublines(cells[0]):
                out.extend(_split_kv(piece))
            continue
        if all(":" in c for c in cells):
            for c in cells:
                for piece in _cell_sublines(c):
                    out.extend(_split_kv(piece))
            continue
        if (len(cells) >= 2 and len(set(cells)) > 1
                and all(_is_label_cell(c) for c in cells)
                and any(_COL_HINT_RE.search(c) for c in cells)):
            headers[len(cells)] = cells
            continue
        hdr = headers.get(len(cells))
        offset = 0
        if hdr is None:
            hdr = headers.get(len(cells) - 1)
            offset = 1 if hdr is not None else 0
        if hdr is not None:
            pairs: List[Tuple[str, str]] = []
            for i, h in enumerate(hdr):
                idx = i + offset
                if idx < len(cells) and _pair_ok(h, cells[idx]):
                    pairs.append((h, cells[idx]))
            if pairs:
                if offset == 1:
                    for piece in _cell_sublines(cells[0]):
                        out.extend(_split_kv(piece))
                for h, v in pairs:
                    _emit_value(out, h, v)
                continue
        if len(cells) == 2 and _is_label_cell(cells[0]):
            out.extend(_split_kv(f"{cells[0].rstrip(':')}: {cells[1]}"))
            continue
        if (len(cells) == 3 and re.fullmatch(r":?\d{2}[A-Z]?", cells[0])
                and _is_label_cell(cells[1])):
            out.extend(_split_kv(f"{cells[1].rstrip(':')}: {cells[2]}"))
            continue
        for c in cells:
            for piece in _cell_sublines(c):
                out.extend(_split_kv(piece))
    dedup: List[str] = []
    seen: set = set()
    for ln in out:
        if not ln:
            if dedup and dedup[-1] != "":
                dedup.append("")
            continue
        if ln in seen:
            continue
        seen.add(ln)
        dedup.append(ln)
    while dedup and dedup[-1] == "":
        dedup.pop()
    return dedup


# -------------------------------------------------------------- SWIFT MT700 --
def _is_swift_label(cell: str, single_value_tag: bool) -> bool:
    c = (cell or "").strip()
    if not c:
        return False
    if _SWIFT_LABEL_CELLS.match(c):
        return True
    if not single_value_tag:
        return False
    return not re.search(r"\d", c) and len(c.split()) <= 6


def parse_mt700(text: Any) -> Tuple[Dict[str, str], str]:
    """N4: tag blocks -> {tag: value}; returns (fields, text_without_tag_lines)."""
    s = "" if text is None else str(text)
    if not s or ":" not in s:
        return {}, s
    lines = s.splitlines()
    if not any(_SWIFT_TAG_RE.match(ln) for ln in lines):
        return {}, s
    fields: Dict[str, str] = {}
    rest: List[str] = []
    cur: Optional[str] = None
    buf: List[str] = []

    def flush() -> None:
        nonlocal cur, buf
        if cur is None:
            return
        cells: List[str] = []
        for chunk in buf:
            cells.extend(_cells_of(chunk))
        single = cur in _SWIFT_SINGLE_TAGS
        while len(cells) > 1 and _is_swift_label(cells[0], single):
            cells.pop(0)
        val = _LEAD_LABEL_RE.sub("", " ".join(cells).strip()).strip()
        if val:
            fields[cur] = val
        cur, buf = None, []

    for ln in lines:
        m = _SWIFT_TAG_RE.match(ln)
        if m:
            flush()
            cur = m.group(1).upper()
            tail = m.group(2).strip()
            buf = [tail] if tail else []
        elif cur is not None:
            buf.append(ln)
        else:
            rest.append(ln)
    flush()
    return fields, "\n".join(rest)


def swift_to_canonical(fields: Any) -> Dict[str, str]:
    """Map SWIFT tags to canonical field names (only real canonical fields)."""
    src = fields if isinstance(fields, dict) else {}
    out: Dict[str, str] = {}
    for tag, raw in src.items():
        val = str(raw or "").strip()
        if not val:
            continue
        if tag == "31C":
            d = swift_date(val)
            if d:
                out["lc_date"] = d
            continue
        if tag == "31D":
            d = swift_date(val)
            if d:
                out["expiry_date"] = d
            continue
        if tag == "32B":
            cur = _CUR_RE.search(val)
            amt = _AMT_RE.search(val)
            if cur:
                out["currency"] = cur.group(1).upper()
            if amt:
                norm = _norm_amount(amt.group(1))
                if norm:
                    out["lc_amount"] = norm
            continue
        if tag == "46A":
            up = val.upper()
            if "CERTIFICATE OF ORIGIN" in up:
                out["certificate_of_origin"] = "CERTIFICATE OF ORIGIN"
            if "INSPECTION" in up:
                out["inspection_certificate"] = "INSPECTION CERTIFICATE"
            continue
        if tag == "48":
            d = swift_date(val)
            if d:
                out["presentation_date"] = d
            continue
        if tag in ("43P", "43T"):
            up = val.upper()
            key = _SWIFT_FIELD_MAP[tag]
            if "NOT ALLOWED" in up or "PROHIBIT" in up:
                out[key] = "NOT ALLOWED" if "NOT ALLOWED" in up else "PROHIBITED"
            elif "ALLOWED" in up:
                out[key] = "ALLOWED"
            else:
                out[key] = up
            continue
        target = _SWIFT_FIELD_MAP.get(tag)
        if target:
            out[target] = val
    return out


def normalize_text(text: Any) -> Tuple[str, Dict[str, str]]:
    """SWIFT first (tags removed), then pipe/table + inline-KV expansion."""
    s = clean_text(text)
    if not s:
        return "", {}
    swift_raw, rest = parse_mt700(s)
    expanded = "\n".join(expand_pipes(rest.splitlines()))
    return expanded, swift_to_canonical(swift_raw)


# --------------------------------------------------------------- self-tests --
def _self_test() -> None:
    # N6 calendar validation + generic dates.
    assert swift_date("261102(02 NOVEMBER 2026)") == "2026-11-02"
    assert swift_date("261221 ZURICH, SWITZERLAND") == "2026-12-21"
    assert swift_date("261332") is None
    assert swift_date("15 NOVEMBER 2026") == "15 NOVEMBER 2026"
    # N5 amounts.
    assert _norm_amount("50,000.00") == "50,000.00"
    assert _norm_amount("185700,00") == "185700.00"
    assert _norm_amount("1.234,56") == "1234.56"
    # N4 LC in markdown-table layout (tags wrapped in pipes, values on own lines).
    lc_md = ("GULF EXAMPLE BANK — ISSUE OF A DOCUMENTARY CREDIT(SWIFT MT700)\n"
             "| ||||\n| ---|---|---|---|\n"
             "| |:20:\n|Credit number\n|DEMO261102001\n|\n"
             "| |:31C:\n|Date of issue\n|261102(02 NOVEMBER 2026)\n|\n"
             "| |:31D:\n|Date and place of expiry\n|261221 ZURICH, SWITZERLAND\n|\n"
             "| |:32B:\n|Currency and amount\n|USD 50,000.00\n|\n"
             "| |:43P:\n|Partial shipments\n|NOT ALLOWED\n|\n"
             "| |:43T:\n|Transhipment\n|ALLOWED\n|\n"
             "| |:44E:\n|Port of loading\n|SHANGHAI, CHINA\n|\n"
             "| |:44F:\n|Port of discharge\n|JEBEL ALI, UNITED ARAB EMIRATES\n|\n"
             "| |:45A:\n|Description of goods\n|1000 PIECES STAINLESS STEEL VALVES MODEL AV-20 "
             "AT USD 50.00 PER PIECE FOB SHANGHAI, INCOTERMS 2020\n|\n"
             "| |:50:\n|Applicant\n|GULF INDUSTRIAL SUPPLY LLC, DUBAI, UNITED ARAB EMIRATES\n|\n"
             "| |:59:\n|Beneficiary\n|ALPINE VALVE SA, ZURICH, SWITZERLAND\n|\n")
    _, sw = normalize_text(lc_md)
    assert sw["lc_number"] == "DEMO261102001", sw
    assert sw["lc_date"] == "2026-11-02" and sw["expiry_date"] == "2026-12-21"
    assert sw["currency"] == "USD" and sw["lc_amount"] == "50,000.00"
    assert sw["partial_shipment"] == "NOT ALLOWED" and sw["transshipment"] == "ALLOWED"
    assert sw["port_of_loading"] == "SHANGHAI, CHINA"
    assert sw["port_of_discharge"] == "JEBEL ALI, UNITED ARAB EMIRATES"
    assert "STAINLESS STEEL VALVES" in sw["goods_description"]
    assert sw["applicant"].startswith("GULF INDUSTRIAL SUPPLY LLC")
    assert sw["beneficiary"].startswith("ALPINE VALVE SA")
    # N4 LC in inline-pipe layout + European amount.
    _, sw2 = normalize_text(":20: | Credit number | DEMO261102001\n:31C: 261102\n"
                            ":32B: | Currency code, amount | USD185700,00\n")
    assert sw2["lc_number"] == "DEMO261102001" and sw2["lc_amount"] == "185700.00"
    # N1 escaped-pipe AWB row: columns survive AND sub-fields decompose.
    awb = ("LUFTHANSA CARGO — AIR WAYBILL \\| MAWB No: 020-74829104\n"
           "| No. of Pieces |Gross Weight |Chargeable Weight |Nature and Quantity of Goods |Nature and Quantity of Goods |\n"
           "| 5 CRATES |175.00 KGS |200.00 KGS |DIAGNOSTIC ULTRASOUND SCANNER\\| HS: 901812\\| "
           "NET WT: 150.00 KGS\\| VOL: 1.20 CBM\\| INV: AMD-2026-501 |DIAGNOSTIC ULTRASOUND SCANNER\\| HS: 901812 |\n"
           "Executed on(Date): 15-DEC-2026\\| Originals: 3\n")
    txt, _ = normalize_text(awb)
    assert "Gross Weight: 175.00 KGS" in txt, txt
    assert "Chargeable Weight: 200.00 KGS" in txt
    assert "No. of Pieces: 5 CRATES" in txt
    assert "HS: 901812" in txt and "NET WT: 150.00 KGS" in txt
    assert "VOL: 1.20 CBM" in txt and "INV: AMD-2026-501" in txt
    assert "Executed on(Date): 15-DEC-2026" in txt and "Originals: 3" in txt
    # N2 packing-list double header (11 columns, duplicated labels).
    pl = ("PACKING LIST\n"
          "| No. of Packages |No. of Units |No. of Units |Net Weight (LBS/KGS) |Net Weight (LBS/KGS) "
          "|Unit of Measure |Unit of Measure |Description of Goods |Description of Goods "
          "|Description of Goods |Country/Terr. of MFR |\n"
          "| 5 |5 |5 |150.00 KGS |150.00 KGS |UNITS |UNITS "
          "|DIAGNOSTIC ULTRASOUND SCANNER (HS: 901812) |DIAGNOSTIC ULTRASOUND SCANNER (HS: 901812) "
          "|DIAGNOSTIC ULTRASOUND SCANNER (HS: 901812) |USA |\n"
          "| Total Pkgs |Total Pkgs |Total Units |Total Units |Total Net Weight(KGS) |Total Net Weight(KGS) "
          "|Total Net Weight(KGS) |Total Net Weight(KGS) |Total Gross Weight(KGS) |Total Volume |Total Volume |\n"
          "| 5 CRATES |5 CRATES |5 UNITS |5 UNITS |150.00 KGS |150.00 KGS |150.00 KGS |150.00 KGS "
          "|175.00 KGS |1.20 CBM |1.20 CBM |\n")
    txt, _ = normalize_text(pl)
    assert "No. of Packages: 5" in txt, txt
    assert "Net Weight (LBS/KGS): 150.00 KGS" in txt
    assert "Total Gross Weight(KGS): 175.00 KGS" in txt
    assert "Total Volume: 1.20 CBM" in txt
    assert "Country/Terr. of MFR: USA" in txt
    assert "Total Pkgs: 5 CRATES" in txt
    # N2 invoice columns (amounts, counts, HS, origin).
    inv = ("COMMERCIAL INVOICE\n"
           "| Description of goods |Quantity |Unit weight (kg) |Unit value |Unit value |HS code "
           "|Location of origin |Total weight (kg) |Total value |\n"
           "| DIAGNOSTIC ULTRASOUND SCANNER |5 UNITS |30.00 |3,000.00 |3,000.00 |9018.12.00 |USA "
           "|150.00 |15,000.00 |\n")
    txt, _ = normalize_text(inv)
    assert "Total value: 15,000.00" in txt, txt
    assert "Quantity: 5 UNITS" in txt and "HS code: 9018.12.00" in txt
    assert "Location of origin: USA" in txt and "Total weight (kg): 150.00" in txt
    # N3 sea B/L row: container / seal / marks separated, never merged.
    bl = ("OCEAN BILL OF LADING\n"
          "| Container/ Seal |Packages& Description |Packages& Description |HS Code |Gross Weight |CBM |\n"
          "| MSCU5284710 Seal: SL884120 Marks: GIS DUBAI C/NO 1-50 "
          "|50 WOODEN BOXES 1000 PIECES STAINLESS STEEL VALVES MODEL AV-20 "
          "|50 WOODEN BOXES 1000 PIECES STAINLESS STEEL VALVES MODEL AV-20 |848180 |4,550.00 KGS |12.40 CBM |\n"
          "CLEAN ON BOARD DATE: 22 NOVEMBER 2026\\| Originals: THREE(3)\n")
    txt, _ = normalize_text(bl)
    assert "Container/ Seal: MSCU5284710" in txt, txt
    assert "Seal: SL884120" in txt and "Marks: GIS DUBAI C/NO 1-50" in txt
    assert "Gross Weight: 4,550.00 KGS" in txt and "CBM: 12.40 CBM" in txt
    assert "CLEAN ON BOARD DATE: 22 NOVEMBER 2026" in txt and "Originals: THREE(3)" in txt
    # N3 inline multi-KV lines.
    txt, _ = normalize_text("Port of Loading: SHANGHAI, CHINA Port of Discharge: JEBEL ALI, UAE "
                            "Incoterms: FOB SHANGHAI, INCOTERMS 2020\n")
    lines = [l for l in txt.splitlines() if l]
    assert len(lines) == 3, lines
    assert lines[0] == "Port of Loading: SHANGHAI, CHINA"
    assert lines[1] == "Port of Discharge: JEBEL ALI, UAE"
    txt, _ = normalize_text("Vessel/ Voyage: MSC AURORA/ V.412W Port of Loading: SHANGHAI, CHINA\n")
    assert "Vessel/ Voyage: MSC AURORA/ V.412W" in txt and "Port of Loading: SHANGHAI, CHINA" in txt
    txt, _ = normalize_text("Invoice number: AMD-2026-501 Shipping date: 18-DEC-2026 Currency: USD "
                            "Terms of sale(Incoterms): CIP FRANKFURT INCOTERMS 2020\n")
    assert "Invoice number: AMD-2026-501" in txt and "Shipping date: 18-DEC-2026" in txt
    assert "Currency: USD" in txt and "Terms of sale(Incoterms): CIP FRANKFURT INCOTERMS 2020" in txt
    txt, _ = normalize_text("Airport of Departure: CHICAGO(ORD) Airport of Destination: FRANKFURT(FRA)\n")
    assert "Airport of Departure: CHICAGO(ORD)" in txt and "Airport of Destination: FRANKFURT(FRA)" in txt
    txt, _ = normalize_text("Flight/ Date: LH-8201/ 15-DEC-2026 Freight: FREIGHT PREPAID(CIP)\n")
    assert "Flight/ Date: LH-8201/ 15-DEC-2026" in txt and "Freight: FREIGHT PREPAID(CIP)" in txt
    # N1 escaped-pipe footer KV line.
    txt, _ = normalize_text("Net Weight: 4,200.00 KGS\\| Gross Weight: 4,550.00 KGS\\| "
                            "Measurement: 12.40 CBM\\| Origin: SWITZERLAND/ CHINA\n")
    assert "Net Weight: 4,200.00 KGS" in txt and "Gross Weight: 4,550.00 KGS" in txt
    assert "Measurement: 12.40 CBM" in txt and "Origin: SWITZERLAND/ CHINA" in txt
    txt, _ = normalize_text("Marks: GIS DUBAI, C/NO 1-50\\| Container: MSCU5284710\\| Seal: SL884120\n")
    assert "Marks: GIS DUBAI, C/NO 1-50" in txt and "Container: MSCU5284710" in txt and "Seal: SL884120" in txt
    # N7 dedupe + idempotence.
    rep = "PACKING LIST\nGross Weight: 175.00 KGS\nGross Weight: 175.00 KGS\nGross Weight: 175.00 KGS\n"
    once, _ = normalize_text(rep)
    assert once.count("Gross Weight: 175.00 KGS") == 1
    twice, _ = normalize_text(once)
    assert twice == once, (once, twice)
    # N2 markdown noise never becomes data.
    txt, _ = normalize_text("| ---|---|---|\n| ||||\n")
    assert txt == ""
    # N9 slashes preserved; clause helper only strips clauses.
    assert strip_clause("MV X (see clause 16.1 of the B/L terms)") == "MV X"
    txt, _ = normalize_text("Marks & Numbers\nRHI ROTTERDAM C/NO. 1-4 MADE IN CHINA\n")
    assert "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA" in txt
    # N8 never-raise on any input type.
    for junk in (None, 123, 1.5, [], {}, b"x", "\x00\x01"):
        expanded, fields = normalize_text(junk)
        assert isinstance(expanded, str) and isinstance(fields, dict)
    assert expand_pipes(None) == [] and parse_mt700(None) == ({}, "")
    assert swift_to_canonical(None) == {} and clean_text(None) == ""
    print("text_normalizer self-test OK")


if __name__ == "__main__":
    _self_test()

# -- header-kind override v4 --
# Description / text headers must be classified BEFORE numeric kinds, otherwise
# "Nature and Quantity of Goods" (contains "Quantity") or "Packages& Description"
# (contains "Packages") is treated as a count column and its cell is rejected.
_DESC_HDR = re.compile(r"(?i)(description|nature\s+and\s+quantity|commodity)")
_TEXT_HDR = re.compile(
    r"(?i)(unit\s+of\s+measure|origin|country|marks|\bnos\b|box\s+nos|container|seal|"
    r"voyage|vessel|port|airport|date|terms)")
_CBM_HDR = re.compile(r"(?i)(\bcbm\b|\bvolume\b|cubic|measurement)")


def _header_kind(header: str) -> str:
    """Column kind: desc/text first, then hs, then numeric kinds."""
    h = str(header or "")
    if _DESC_HDR.search(h):
        return "text"
    if _HS_HDR.search(h):
        return "hs"
    if _TEXT_HDR.search(h):
        return "text"
    if _WEIGHT_HDR.search(h):
        return "weight"
    if _CBM_HDR.search(h):
        return "cbm"
    if _AMOUNT_HDR.search(h):
        return "amount"
    if _COUNT_HDR.search(h):
        return "count"
    return "text"

# -- header detection v5 --
def _is_label_cell(cell: str) -> bool:
    """Header cell = letters, no digits, no colon. Unit words (CBM/KGS/UNITS)
    are legitimate COLUMN NAMES, so they are accepted here; a row made only of
    unit words is rejected at row level instead."""
    c = (cell or "").strip()
    return bool(c) and ":" not in c and not re.search(r"\d", c) \
        and bool(_LABEL_CELL_RE.match(c))


def expand_pipes(lines: Any) -> List[str]:
    """Markdown/pipe/table -> clean label-per-line text (idempotent)."""
    if lines is None:
        return []
    if isinstance(lines, str):
        lines = lines.splitlines()
    src: List[str] = [str(x) for x in lines][:_MAX_LINES]
    out: List[str] = []
    headers: Dict[int, List[str]] = {}
    for raw in src:
        line = raw.rstrip()
        if not line.strip():
            headers.clear()
            if out and out[-1] != "":
                out.append("")
            continue
        if "-" in line and _MD_SEP_RE.fullmatch(line):
            continue
        if line.count("\t") >= 2:
            line = line.replace("\t", " | ")
        cells = _cells_of(line)
        if not cells:
            continue
        if len(cells) == 1:
            for piece in _cell_sublines(cells[0]):
                out.extend(_split_kv(piece))
            continue
        if all(":" in c for c in cells):
            for c in cells:
                for piece in _cell_sublines(c):
                    out.extend(_split_kv(piece))
            continue
        unit_only = sum(1 for c in cells if c.upper() in _NOT_HEADER)
        if (len(cells) >= 2 and len(set(cells)) > 1
                and unit_only <= max(0, len(cells) - 2)
                and all(_is_label_cell(c) for c in cells)
                and any(_COL_HINT_RE.search(c) for c in cells)):
            headers[len(cells)] = cells
            continue
        hdr = headers.get(len(cells))
        offset = 0
        if hdr is None:
            hdr = headers.get(len(cells) - 1)
            offset = 1 if hdr is not None else 0
        if hdr is not None:
            pairs: List[Tuple[str, str]] = []
            for i, h in enumerate(hdr):
                idx = i + offset
                if idx < len(cells) and _pair_ok(h, cells[idx]):
                    pairs.append((h, cells[idx]))
            if pairs:
                if offset == 1:
                    for piece in _cell_sublines(cells[0]):
                        out.extend(_split_kv(piece))
                for h, v in pairs:
                    _emit_value(out, h, v)
                continue
        if len(cells) == 2 and _is_label_cell(cells[0]):
            out.extend(_split_kv(f"{cells[0].rstrip(':')}: {cells[1]}"))
            continue
        if (len(cells) == 3 and re.fullmatch(r":?\d{2}[A-Z]?", cells[0])
                and _is_label_cell(cells[1])):
            out.extend(_split_kv(f"{cells[1].rstrip(':')}: {cells[2]}"))
            continue
        for c in cells:
            for piece in _cell_sublines(c):
                out.extend(_split_kv(piece))
    dedup: List[str] = []
    seen: set = set()
    for ln in out:
        if not ln:
            if dedup and dedup[-1] != "":
                dedup.append("")
            continue
        if ln in seen:
            continue
        seen.add(ln)
        dedup.append(ln)
    while dedup and dedup[-1] == "":
        dedup.pop()
    return dedup

