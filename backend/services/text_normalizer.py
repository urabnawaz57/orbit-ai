"""FalcTrust — text_normalizer.py (v2: GENERIC SWIFT LABEL STRIP).
One job: text -> text. Owns NFKC clean, pipe/table expansion, SWIFT MT700 tag
parsing (+YYMMDD dates), legal-clause paren stripping. No field values decided.
v2 ROOT-CAUSE FIXES (over v1, no hard-coded label lists):
  G1 GENERIC LABEL POP: in a SWIFT tag's pipe cells, ANY leading cell that
     carries no digit (or matches the legacy whitelist) is a label and is
     dropped — so "Currency and amount", "Date and place of expiry",
     "Partial shipments", or any future bank wording can never swallow the
     value. Values like "NOT ALLOWED" survive because they are the LAST cell.
  G2 :32B: AMOUNT KEEPS ITS THOUSANDS COMMA and is found by a bounded,
     case-sensitive ISO-currency search ANYWHERE in the value (label text such
     as "Currency and amount" can no longer break the parse, and lowercase
     words like "and"/"amount" can never be read as a currency).
Everything else (expand_pipes header/data mapping, numeric-column guard so
marks like C/NO. never become weights, clean_text, strip_clause, swift_date)
is unchanged from v1.
Imports: extraction_contracts only. Never imports field_extractors/pipeline.
"""
from __future__ import annotations
import re
import unicodedata
from typing import Dict, List, Optional, Tuple

from . import extraction_contracts as C

_LABEL_CELL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 /&()#.,'\-]{1,48}:?$")
_COL_RE = re.compile(
    r"(?i)(weight|cbm|measurement|volume|qty|quantity|price|amount|marks|numbers|"
    r"description|packages|pieces|cartons|crates|dimensions?|origin|port|date|container|seal)")
_NUM_HEADER_RE = re.compile(r"(?i)(weight|cbm|measurement|volume|qty|quantity|price|amount)")
_NUM_CELL_RE = re.compile(
    r"^\s*(?:[A-Z]{3}\s*)?[0-9][0-9,\.]*\s*(?:KGS?|KG|MT|TONS?|TONNES?|LBS?|POUNDS?|CBM)?\s*$", re.I)
_VALUE_WORDS = {"ALLOWED", "PROHIBITED", "NOT ALLOWED", "PREPAID", "COLLECT", "NA", "N/A", "YES", "NO"}
_SWIFT_TAG_RE = re.compile(r"(?m)^[ \t]*:(\d{2}[A-Z]?):[ \t]*(.*)$")
# Legacy whitelist kept only as a secondary hint; the digit rule is primary.
_SWIFT_LABEL_CELLS = re.compile(
    r"(?i)^(credit\s+number|transshipment|transhipment|partial\s+shipments?|"
    r"date\s+and\s+place\s+of\s+expiry|date\s+of\s+issue|period\s+for\s+presentation|"
    r"applicant|beneficiary|description\s+of\s+goods|documents\s+required|"
    r"port\s+of\s+loading|port\s+of\s+discharge|amount|currency\s+code,?\s*amount|"
    r"currency\s+and\s+amount|form\s+of\s+credit|applicable\s+rules|"
    r"latest\s+date\s+of\s+shipment)$")
_SWIFT_FIELD_MAP = {"20": "lc_number", "31C": "lc_date", "31D": "expiry_date",
                    "32B": "lc_amount", "43P": "partial_shipment", "43T": "transshipment",
                    "44E": "port_of_loading", "44F": "port_of_discharge",
                    "45A": "goods_description", "50": "applicant", "59": "beneficiary"}
# G2: bounded, case-sensitive ISO currency + number (commas preserved).
_CUR_AMT_RE = re.compile(r"\b([A-Z]{3})\b\s*([0-9][0-9,\.]+)")
_CLAUSE_PAREN_RE = re.compile(r"\([^)]*(?:clause|terms|subject\s+to|see)[^)]*\)", re.I)
_DATE6 = re.compile(r"\b(\d{6})\b")
_GENERIC_DATE = re.compile(
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|[A-Za-z]+ \d{1,2}[.,]?\s*\d{4}"
    r"|\d{1,2}[\s\-/.][A-Za-z]{3,9}[\s\-/.]?\d{4})")


def clean_text(t: str) -> str:
    t = "" if t is None else str(t)
    return re.sub(r"[ \t]+", " ", unicodedata.normalize("NFKC", str(t or "")))


def strip_clause(val: str) -> str:
    val = "" if val is None else str(val)
    return _CLAUSE_PAREN_RE.sub(" ", str(val or "")).strip(" ,;")


def swift_date(val: str) -> Optional[str]:
    val = "" if val is None else str(val)
    m = _DATE6.search(str(val or ""))
    if m:
        s = m.group(1)
        yy, mm, dd = int(s[0:2]), int(s[2:4]), int(s[4:6])
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return f"{(2000 + yy if yy <= 50 else 1900 + yy):04d}-{mm:02d}-{dd:02d}"
        return None
    m = _GENERIC_DATE.search(str(val or ""))
    return m.group(1) if m else None


def _is_label_cell(cell: str) -> bool:
    """G1: a pipe cell is a label when it carries no digit (or is whitelisted)."""
    c = (cell or "").strip()
    if not c:
        return False
    if _SWIFT_LABEL_CELLS.match(c):
        return True
    return not re.search(r"\d", c)


def parse_mt700(text: str) -> Tuple[Dict[str, str], str]:
    text = "" if text is None else str(text)
    fields: Dict[str, str] = {}
    if not text or not _SWIFT_TAG_RE.search(text):
        return fields, text
    out: List[str] = []
    cur: Optional[str] = None
    buf: List[str] = []

    def flush() -> None:
        nonlocal cur, buf
        if cur is None:
            return
        cells = [c.strip() for c in "\n".join(buf).strip().split("|") if c.strip()]
        while len(cells) > 1 and _is_label_cell(cells[0]):
            cells.pop(0)
        val = " ".join(cells).strip()
        val = re.sub(r"(?i)^(credit\s+number|transshipment|transhipment|partial\s+shipments?|"
                     r"date\s+and\s+place\s+of\s+expiry|date\s+of\s+issue|period\s+for\s+"
                     r"presentation|currency\s+code,?\s*amount|currency\s+and\s+amount)"
                     r"\s*[:\-]?\s*", "", val).strip()
        if val:
            fields[cur] = val
        cur, buf = None, []

    for ln in text.splitlines():
        m = _SWIFT_TAG_RE.match(ln)
        if m:
            flush()
            cur = m.group(1)
            buf = [m.group(2).strip()] if m.group(2).strip() else []
        elif cur is not None:
            buf.append(ln)
        else:
            out.append(ln)
    flush()
    return fields, "\n".join(out)


def swift_to_canonical(fields: Dict[str, str]) -> Dict[str, str]:
    fields = fields if isinstance(fields, dict) else {}
    out: Dict[str, str] = {}
    for tag, val in (fields or {}).items():
        if tag in ("31C", "31D"):
            d = swift_date(val)
            if d:
                out["lc_date" if tag == "31C" else "expiry_date"] = d
            continue
        if tag == "32B":
            m = _CUR_AMT_RE.search(val)
            if m:
                out["currency"] = m.group(1).upper()
                out["lc_amount"] = m.group(2)   # commas preserved on purpose
            continue
        if tag == "44C":
            continue  # latest shipment date: intentionally unmapped
        if tag == "46A":
            up = val.upper()
            if "CERTIFICATE OF ORIGIN" in up:
                out["certificate_of_origin"] = "CERTIFICATE OF ORIGIN"
            if "INSPECTION" in up:
                out["inspection_certificate"] = "INSPECTION CERTIFICATE"
            continue
        f = _SWIFT_FIELD_MAP.get(tag)
        if f:
            out[f] = val
    return out


def _is_valueish(cell: str) -> bool:
    cell = "" if cell is None else str(cell)
    c = (cell or "").strip()
    if not c:
        return False
    if re.search(r"\d", c) or (":" in c and not c.endswith(":")):
        return True
    if c.upper() in _VALUE_WORDS or c.upper().startswith(("TO ORDER", "TO THE ORDER")):
        return True
    return False


def _pair_ok(header: str, cell: str) -> bool:
    header = "" if header is None else str(header); cell = "" if cell is None else str(cell)
    if not cell or not cell.strip():
        return False
    if _NUM_HEADER_RE.search(header or ""):
        return bool(_NUM_CELL_RE.match(cell))
    return not C.is_junk_value(cell)


def expand_pipes(lines: List[str]) -> List[str]:
    lines = [str(x) for x in (lines or [])]
    out: List[str] = []
    header: List[str] = []
    for ln in lines:
        if "|" not in ln:
            out.append(ln)
            if ln.strip():
                header = []
            continue
        cells = [c.strip() for c in ln.split("|") if c.strip()]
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
        out.extend(cells)
        header = []
    return out


def normalize_text(text: str) -> Tuple[str, Dict[str, str]]:
    text = "" if text is None else str(text)
    swift_raw, rest = parse_mt700(text or "")
    return "\n".join(expand_pipes(rest.splitlines())), swift_to_canonical(swift_raw)


def _self_test() -> None:
    exp, sw = normalize_text(":20: | Credit number | DEMO261102001\n:31C: 261102\n")
    assert sw["lc_number"] == "DEMO261102001" and sw["lc_date"] == "2026-11-02"
    # G1+G2: unknown/wordy labels can never swallow the value; comma preserved.
    exp2, sw2 = normalize_text(
        ":32B: | Currency and amount | USD 50,000.00\n"
        ":31D: | Date and place of expiry | 261221 ZURICH\n"
        ":43P: | Partial shipments | NOT ALLOWED\n"
        ":43T: | Transhipment | ALLOWED\n"
        ":59: | Beneficiary | ALPINE VALVE SA, ZURICH\n")
    assert sw2["lc_amount"] == "50,000.00", sw2
    assert sw2["currency"] == "USD"
    assert sw2["expiry_date"] == "2026-12-21"
    assert sw2["partial_shipment"] == "NOT ALLOWED"
    assert sw2["transshipment"] == "ALLOWED"
    assert sw2["beneficiary"] == "ALPINE VALVE SA, ZURICH"
    # digit-bearing first cell is a VALUE, never popped
    _, sw3 = normalize_text(":31C: 261102\n")
    assert sw3["lc_date"] == "2026-11-02"
    exp4, _ = normalize_text("Gross Weight | CBM\nITEM A | 4,550.00 KGS | 12.40 CBM\n")
    assert "Gross Weight: 4,550.00 KGS" in exp4 and "CBM: 12.40 CBM" in exp4
    exp5, _ = normalize_text("Net Weight: 4,200.00 KGS | Gross Weight: 4,550.00 KGS\n")
    assert "Net Weight: 4,200.00 KGS" in exp5
    assert strip_clause("MV X (see clause 16.1 of the B/L terms)") == "MV X"
    print("text_normalizer self-test OK")


if __name__ == "__main__":
    _self_test()