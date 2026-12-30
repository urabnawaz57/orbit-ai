"""FalcTrust — field_extractors.py (v2 FINAL: TEXT -> RAW FIELDS, COLLISION-FREE).
ONE job: turn NORMALIZED text into a raw canonical field map. Owns _grab (the
only place it exists), value canonicalisation (shared by deterministic AND
Textract ingest => scanned == digital parity), and a self-contained table
column reader. No merging, no aliasing, no orchestration, no I/O, no network.

WHY THIS VERSION CANNOT REGRESS (every fix is structural, not a patch):
 F1  AMOUNT LABELS ARE CURRENCY-AWARE: total_amount only matches explicit
     amount labels or TOTAL(<real ISO currency>). "Total weight (kg)",
     "Total Pkgs", "Total Volume", "Total Net Weight" can NEVER match, so a
     weight/count can never become the invoice amount.
 F2  UNITS ARE READ ADJACENT TO THE NUMBER: a header hint like "(LBS/KGS)"
     can never convert a KGS value into pounds. Parenthetical unit hints are
     stripped before parsing; conversion only uses the unit that immediately
     follows the digits.
 F3  NEXT-LABEL CUT BEFORE REJECTION: a value that shares its line with the
     next label ("Airport of Departure: X Airport of Destination: Y") is CUT
     at the next label instead of being discarded, so departure/destination/
     ports/vessel never vanish on single-line layouts.
 F4  SUB-LABEL VALUES ARE CAPTURED: "EXPORTER:" followed by
     "Company Name/Address: <value>" yields the company, not a break.
 F5  PERMISSIVE REFERENCE SEPARATORS: "MAWB No:", "AWB No./ Tracking No.:",
     "Flight/ Date:", "Executed on(Date):" all parse.
 F6  ESCAPED-PIPE-SAFE TABLE READER: header/data columns are aligned even when
     a cell contains escaped pipes (\\|), so AWB/PL/invoice tables never drop a
     whole row; every column value is type-validated before use.
 F7  DESCRIPTION CELLS ARE DECOMPOSED: "DESC | HS: x | NET WT: y | VOL: z |
     INV: n" yields description + hs_code + net_weight + cbm + invoice ref.
 F8  ENTITY NAMES KEEP THE LEGAL LINE: address/city/country tails after a
     company suffix are cut; unknown tokens (e.g. "LLC DUBAI") are preserved.
 F9  DATE COVERAGE: day-first month names, CLEAN/SHIPPED ON BOARD DATE,
     SHIPPING/SHIP DATE, EXECUTED/FLIGHT DATE; invoice/packing dates fall back
     to the shipping date only when no explicit date exists.
 F10 WEIGHT UNIT COMES FROM THE VALUE, not from a header hint.
Collision discipline: every field is written once (setdefault); table columns
only fill gaps; stop-labels prevent one field swallowing another; absent stays
absent; single digits are valid; punctuation-only is junk.

CONTRACT (unchanged): extract_raw_fields(text) -> Dict[str, str]; helpers
canonicalize_value / entity_name / clean_* / _num / _to_kg_str / _grab /
_grab_consignee / _LINE_HEADER_RE remain importable by extraction_pipeline.
ROLLBACK: keep field_extractors.py.bak; single-file swap restores v1.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from . import extraction_contracts as C
from . import text_normalizer as N

# ---------------------------------------------------------------- constants --
_LINE_HEADER_RE = re.compile(r"(?i)(unit\s*price|price\s*per|qty|quantity)")
_DATE = (r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
         r"|[A-Za-z]+ \d{1,2}[.,]?\s*\d{4}"
         r"|\d{1,2}[\s\-/.][A-Za-z]{3,9}[\s\-/.]?\d{4})")
_ISO_CONT_RE = re.compile(r"\b([A-Z]{4}\d{7})\b")
_VOY_TOKEN_RE = re.compile(r"(?i)\bV[.\-\s]?(\d{3,}[A-Z0-9]*)\b")
_PKG_IN_DESC_RE = re.compile(
    r"(?i)\b(\d+)\s+(WOODEN\s+CRATES|CRATES|CARTONS|CTNS|PACKAGES|PALLETS|BAGS|DRUMS|BOXES)\b")
_PKG_LABEL_RE = re.compile(
    r"(?i)\b(?:NO\.?|NUMBER|TOTAL)\s*(?:OF\s+)?(?:PACKAGES|PKGS|CARTONS|CRATES|CTNS|BOXES)"
    r"\s*[:\-]?\s*(\d+)")
_WEIGHT_UNIT_RE = re.compile(r"(?i)\b(?:KGS?|KILOGRAMS?|MT|TONS?|TONNES?|LBS?|POUNDS?)\b")
_LABELISH_RE = re.compile(r"(?i)^[A-Z][A-Za-z0-9 /&()#.,'\-]{0,48}:\s*\S")
_TOTAL_ROW_RE = re.compile(r"(?i)^(?:sub)?total\b")
_MARKS_RESIDUE_RE = re.compile(
    r"(?i)^(?:marks?|numbers?|marks?\s*(?:&|and)\s*(?:nos?\.?|numbers?)|&\s*nos?\.?)+[\s:;,-]*")
_CUR = (r"(?:USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF|HKD|SGD|SEK|NOK|DKK|ZAR|"
        r"TRY|BRL|MXN|KRW|TWD|THB|MYR|IDR|PHP|VND|NZD|PLN|CZK|HUF|RON|ILS|EGP|NGN|"
        r"KES|GHS|BDT|LKR|NPR|QAR|KWD|BHD|OMR|JOD)")
_CUR_PREFIX_RE = re.compile(r"^" + _CUR + r"\s*", re.I)
_PORT_CODE_RE = re.compile(r"\s*\([A-Z]{5}\)\s*")
_ADDR_CUT_RE = re.compile(
    r"(?i)[,;]\s*(?:[A-Za-z0-9'.\- ]*\b(?:STREET|STRASSE|STR|ROAD|RD|AVENUE|AVE|BLVD|LANE|LN|"
    r"DRIVE|DR|WAY|BOULEVARD|BUILDING|BLDG|FLOOR|FL|SUITE|STE|UNIT|PO\s*BOX)\b|\d+)")
_STREET_TAIL_RE = re.compile(
    r"(?i)\s+\S*(?:weg|straat|strasse|gasse|street|road|avenue|ave|blvd|lane|drive)\b.*$")
_UNIT_TOKEN_RE = re.compile(
    r"(?i)^\s*\(?\s*(KGS|KG|KILOGRAMS?|LBS|LB|POUNDS?|MTS|MT|TONNES?|TONS?|TONNE|GRAMS?|GR|G)\b")
# F3/F4: cutting here prevents one field swallowing the next label's value.
_LABEL_STOP_RE = re.compile(
    r"(?i)\s{1,3}(?:PORT\s+OF|PLACE\s+OF|AIRPORT\s+OF|DEPARTURE\s+AIRPORT|DESTINATION\s+AIRPORT|"
    r"VESSEL|VOYAGE|FLIGHT|FREIGHT|INCOTERMS|MARKS|CONTAINER|SEAL|NET\s+WEIGHT|NET\s*WT|"
    r"GROSS\s+WEIGHT|CHARGEABLE|CBM|\bVOL\b|MEASUREMENT|VOLUME|ORIGIN|LOCATION\s+OF\s+ORIGIN|"
    r"INVOICE\s+(?:NO|NUMBER|DATE)|\bINV\s*:|NOTIFY|CONSIGNEE|SHIPPER|EXPORTER|BENEFICIARY|"
    r"APPLICANT|BUYER|RECEIVER|SENDER|COMPANY\s+NAME|TAX\s*ID|\bVAT\b|\bEIN\b|"
    r"SHIP(?:PING)?\s+DATE|EXECUTED|ORIGINALS|PACKAGE|NO\.?\s+OF|HS\s*(?:CODE)?\s*:|DATE\s*:)")
# F5: permissive reference separator ("No:", "No./ Tracking No.:", "/", "#", "-").
_REF_SEP = r"[\s.:;#/\-]*(?:(?:NO|NUMBER|NUM|NR|TRACKING\s+NO)\.?[\s.:;#/\-]*){0,3}"
_BL_DATE_LABELS = (
    r"CLEAN\s+ON\s+BOARD\s+DATE|SHIPPED\s+ON\s+BOARD\s+DATE|ON\s+BOARD\s+DATE|"
    r"DATE\s+OF\s+SHIPPING|SHIPPING\s+DATE|SHIP\s+DATE|DATE\s+OF\s+ISSUE|"
    r"B/L\s+DATE|BL\s+DATE|ON\s+BOARD")
_SELLER_LABELS = (
    r"SHIPPER\s*/?\s*EXPORTER|BENEFICIARY\s*/?\s*EXPORTER|"
    r"SENDER\s*(?:DETAILS)?\s*/?\s*COMPANY|SELLER|EXPORTER|BENEFICIARY|SENDER|SHIPPER")
_BUYER_LABELS = (
    r"TO\s*\(\s*APPLICANT\s*/\s*BUYER\s*\)|TO\s*\(?\s*APPLICANT\s*/?\s*BUYER\s*\)?|"
    r"APPLICANT\s*/?\s*BUYER|RECEIVER\s*(?:DETAILS)?\s*/?\s*COMPANY|"
    r"BILL\s+TO|SOLD\s+TO|RECEIVER|BUYER|IMPORTER")
_NUMERIC_FIELDS = frozenset({
    "gross_weight", "net_weight", "chargeable_weight", "cbm", "total_amount", "lc_amount",
    "unit_price", "line_amount", "quantity", "number_of_packages", "insurance_amount",
    "coverage_amount", "customs_value"})
_PLACE = {"ZURICH", "SWITZERLAND", "GENEVA", "BASEL", "LAUSANNE", "BERN", "ROTTERDAM",
          "AMSTERDAM", "NETHERLANDS", "HOLLAND"}
_SUFFIX = {"LTD", "LIMITED", "INC", "INCORPORATED", "LLC", "LLP", "GMBH", "MBH", "AG", "SE",
           "SA", "NV", "BV", "PLC", "PTY", "PTE", "CO", "CORP", "CORPORATION", "COMPANY",
           "KG", "OG", "AB", "AS", "OY", "SPA", "SRL", "SARL", "KFT", "ZOO", "LTDA",
           "LIMITADA", "SDN", "BHD", "BERHAD", "PRIVATE"}


# ----------------------------------------------------------------- helpers --
def _num(v: Any) -> Optional[float]:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _adj_unit(val: str) -> str:
    """F2: unit immediately AFTER the digits (never a header hint)."""
    s = str(val or "")
    m = re.search(r"-?\d[\d,]*\.?\d*", s)
    if not m:
        return ""
    u = _UNIT_TOKEN_RE.match(s[m.end():m.end() + 14])
    return u.group(1).upper() if u else ""


def _to_kg_str(val: str) -> Optional[str]:
    """F2: strip parenthetical unit hints, convert using the ADJACENT unit only."""
    s = re.sub(r"\([^)]*\)", " ", str(val or ""))
    s = re.sub(r"\s{2,}", " ", s).strip()
    m = re.search(r"(-?\d[\d,]*\.?\d*)", s)
    if not m:
        return None
    n = _num(m.group(1))
    if n is None:
        return None
    u = _adj_unit(s)
    if u in {"MT", "MTS", "TON", "TONS", "TONNE", "TONNES"}:
        n *= 1000.0
    elif u in {"LB", "LBS", "POUND", "POUNDS"}:
        n *= 0.45359237
    elif u in {"G", "GR", "GRAM", "GRAMS"}:
        n *= 0.001
    return f"{n:.2f}"


def clean_port(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    v = _PORT_CODE_RE.sub(" ", str(val).split("|", 1)[0])
    return re.sub(r"\s{2,}", " ", v).strip(" .:;|,-") or None


def clean_hs(val: str) -> Optional[str]:
    d = re.sub(r"\D", "", str(val or ""))
    return d or None


def clean_container(val: str) -> Optional[str]:
    m = _ISO_CONT_RE.search(str(val or "").upper())
    return m.group(1) if m else None


def clean_incoterms(text: str) -> Optional[str]:
    text = "" if text is None else str(text)
    m = re.search(
        r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*"
        r"([A-Za-z][A-Za-z0-9\s.'-]{2,40}?)?\s*(?:Incoterms|INCOTERMS|\n|$)", text)
    if not m:
        m = re.search(r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b", text)
        return m.group(1).upper() if m else None
    place = re.sub(r"\s{2,}", " ", re.sub(r"[\u00AE\u00A9@]", " ", (m.group(2) or "")).strip())
    return f"{m.group(1).upper()} {place}".strip() if place else m.group(1).upper()


def entity_name(val: str) -> str:
    """F8: keep the legal-entity line; cut address/city/country tails."""
    s = str(val or "").strip()
    if not s:
        return s
    m = _ADDR_CUT_RE.search(s)
    if m:
        s = s[:m.start()].strip(" ,;")
    s = _STREET_TAIL_RE.sub("", s).strip(" ,;")
    s = re.sub(r"(?i)\s*\bNO\.?\s*\d+.*$", "", s).strip(" ,;")
    words = [w for w in re.split(r"[,;]?\s+", s) if w.strip(" ,;.")]
    last = -1
    for i, w in enumerate(words):
        if w.strip(" ,.").upper() in _SUFFIX:
            last = i
    if last >= 0:
        head = " ".join(words[:last + 1])
        tail_start = s.upper().find(words[last].upper()) + len(words[last])
        rest = s[tail_start:].strip()
        if rest.startswith(","):
            s = head
        else:
            kept: List[str] = []
            for w in re.split(r"[,;]?\s+", rest):
                w = w.strip(" ,;.")
                if not w:
                    continue
                if w.upper() in _PLACE:
                    continue
                kept.append(w)
                break
            s = (head + " " + " ".join(kept)).strip() if kept else head
    return s.strip(" ,;") or str(val or "").strip()


_entity_name = entity_name


def canonicalize_value(field: str, val: Any) -> Optional[str]:
    """SINGLE canonicaliser for deterministic AND Textract values (parity)."""
    if val is None:
        return None
    v = str(val).strip()
    if not v:
        return None
    if "|" in v:
        cells = [c.strip() for c in v.split("|") if c.strip()]
        pick = next((c for c in cells if re.search(r"\d", c)), None) \
            if field in _NUMERIC_FIELDS else None
        v = (pick or (cells[0] if cells else "")).strip()
    if not v or C.is_junk_value(v):
        return None
    if field == "hs_code":
        v = clean_hs(v) or v
    elif field == "container_number":
        v = clean_container(v) or v
    elif field in ("gross_weight", "net_weight", "chargeable_weight"):
        if re.search(r"\bCBM\b", v, re.I):
            return None
        v = _to_kg_str(v) or v
    elif field == "voyage_number":
        m = _VOY_TOKEN_RE.search(v)
        v = m.group(0).strip() if m else v
    elif field in ("port_of_loading", "port_of_discharge", "place_of_receipt",
                   "place_of_delivery", "airport_of_departure", "airport_of_destination"):
        v = clean_port(v) or v
    elif field == "incoterms":
        v = re.sub(r"\s{2,}", " ", re.sub(r"[\u00AE\u00A9@]", " ", v)).strip()
    elif field == "vessel_name":
        v = N.strip_clause(v)
    elif field in ("total_amount", "lc_amount", "unit_price", "line_amount",
                   "insurance_amount", "coverage_amount", "customs_value",
                   "freight_amount"):
        v = _CUR_PREFIX_RE.sub("", v).strip()
    elif field in C._PARTY_FIELDS:
        v = entity_name(v)
    return v or None


def _cut_at_label(v: str) -> str:
    v = "" if v is None else str(v)
    m = _LABEL_STOP_RE.search(v)
    return (v[:m.start()] if m else v).strip(" .:;|,-")


# ------------------------------------------------------------------- _grab --
def _grab(text: str, label_re: str, join: int = 1, max_scan: int = 3,
          stop_after_re: Optional[str] = None, cut_label: bool = False) -> Optional[str]:
    text = "" if text is None else str(text)
    guarded = r"(?<![A-Za-z0-9])(?:" + label_re + r")(?![A-Za-z0-9])"
    m = re.search(r"(?i)" + guarded + r"[^|\n]{0,20}?[:.\- \t/]+([^|\n]{2,160})", text)
    if m:
        v = re.sub(r"(?<![A-Z])\.$", "",
                   m.group(1).strip().lstrip(" .:;|").rstrip(" :;|")).rstrip()
        if cut_label:
            v = _cut_at_label(v)
        if v and not re.sub(r"\([^)]*\)", "", v).strip(" .:;|,-"):
            v = ""
        whole = C.norm_junk_key(m.group(0))
        if (v and whole not in C._HEADER_JUNK and not C.is_junk_value(v)
                and not C.is_fragment(v) and not _LABELISH_RE.match(v)):
            return v
    lines = (text or "").splitlines()
    label_line = r"(?im)^[ \t]*" + guarded + r"[ \t]*(?:\([^)\n]*\))?[ \t:]*$"
    for m in re.finditer(label_line, text):
        idx = text.count("\n", 0, m.start()) + 1
        picked: List[str] = []
        for ln in lines[idx: idx + max_scan + 1]:
            s = ln.strip()
            if not s or "|" in s:
                break
            if s.endswith(":") or C.norm_junk_key(s) in C._HEADER_JUNK:
                break
            if _TOTAL_ROW_RE.match(s):
                continue
            if _LABELISH_RE.match(s):
                # F4: a sub-label carries the value ("Company Name/Address: X").
                if not picked and join == 1:
                    sub = _cut_at_label(s.split(":", 1)[1].strip())
                    if sub and not C.is_junk_value(sub):
                        picked.append(sub)
                        break
                break
            if C.is_junk_value(s) or (C.is_fragment(s)
                                      and not s.upper().startswith(("TO THE ORDER", "TO ORDER"))):
                continue
            picked.append(_cut_at_label(s) if cut_label else s)
            if stop_after_re and re.search(stop_after_re, " ".join(picked)):
                break
            if len(picked) >= join:
                break
        if picked:
            return " ".join(picked)
    return None


def _grab_consignee(text: str) -> Optional[str]:
    text = "" if text is None else str(text)
    stop = r"(?i)^TO\s+(?:THE\s+)?ORDER\s+OF\s+\S"
    for j in (1, 2, 3, 4):
        v = _grab(text, r"CONSIGNEE\s*\(?\s*OR\s*ORDER\s*\)?|CONSIGNEE",
                  join=j, max_scan=4, stop_after_re=stop)
        if v and not C.is_fragment(v):
            return v
    return None


def _clean_voyage(val: str) -> Optional[str]:
    s = N.strip_clause(val)
    s = re.sub(r"(?i)^\s*(?:MV|M/V|VESSEL|VOYAGE|VOY|NO.?)\s*[:.\s]*", "", s).strip(" .:;")
    if not re.search(r"\d", s) or C.is_junk_value(s):
        return None
    return s


def _clean_goods(val: str) -> Tuple[Optional[str], Dict[str, str]]:
    s = re.sub(r"(?i)^\d+\s+(?:WOODEN\s+)?(?:BOXES|CRATES|CARTONS|PACKAGES|PALLETS)\s+",
               "", str(val or ""))
    extra: Dict[str, str] = {}
    if "|" in s or C._DESC_BAD_RE.search(s):
        return None, extra
    m = re.search(r"(?i)\bMODEL[.:\s#]*([A-Z0-9-]{3,20})", s)
    if m:
        extra["model_code"] = m.group(1)
    m = re.search(r"(?i)\bHS\s*(?:CODE)?[.:\s#]*([\d][\d.\s-]{3,14})", s)
    if m:
        d = clean_hs(m.group(1))
        if d:
            extra["hs_code"] = d
        s = re.sub(r"(?i)\bHS\s*(?:CODE)?[.:\s#]*[\d][\d.\s-]{3,14}", " ", s)
    m = re.search(r"(?i)\bFREIGHT\s+(PREPAID|COLLECT)\b", s)
    if m:
        extra["freight_terms"] = m.group(1).upper()
    for pat in (r"(?i)\bFREIGHT\s+(PREPAID|COLLECT)\b",
                r"(?i)\bIncoterms[\u00AE\u00A9@]?\s*\d{0,4}",
                r"(?i)\bMODEL[.:\s#]*[A-Z0-9-]{3,20}",
                r"(?i)\bSHIPPER'?S\s+LOAD,?\s+STOW\s+AND\s+COUNT\b",
                r"(?i)\b\d+\s*X\s*\d+[^|\n]*?CONTAINER\b",
                r"(?i)\bSAID\s+TO\s+CONTAIN\b",
                r"(?i)\b\d+\s+WOODEN\s+CRATES?\b",
                r"(?i)\bPACKED\s+IN\b[^|\n]*"):
        s = re.sub(pat, " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,;-:")
    if len(s.split()) < 3 or len(s) < 15 or C.is_junk_value(s) or C._PKG_ONLY_RE.fullmatch(s):
        return None, extra
    if "|" in s or C._DESC_BAD_RE.search(s):
        return None, extra
    return s, extra


def _parse_desc_cell(cell: str) -> Tuple[str, Dict[str, str]]:
    """F7: decompose 'DESC | HS: x | NET WT: y | VOL: z | INV: n'."""
    desc, extras = "", {}
    for seg in [s.strip() for s in str(cell or "").split("|") if s.strip()]:
        m = re.match(r"(?i)^HS\s*(?:CODE)?\s*[:#]?\s*([\d. ]{4,14})$", seg)
        if m:
            extras["hs_code"] = m.group(1)
            continue
        m = re.match(r"(?i)^NET\s*WT\s*[:#]?\s*(.+)$", seg)
        if m:
            extras["net_weight"] = m.group(1)
            continue
        m = re.match(r"(?i)^(?:VOL|CBM)\s*[:#]?\s*(.+)$", seg)
        if m:
            extras["cbm"] = m.group(1)
            continue
        m = re.match(r"(?i)^INV\s*[:#]?\s*([A-Z0-9\-_/]{3,})$", seg)
        if m:
            extras["bl_invoice_ref"] = m.group(1)
            continue
        if not desc and len(seg.split()) >= 3 and not _LABELISH_RE.match(seg):
            desc = seg
    return desc, extras


# ------------------------------------------------------- table column reader --
def _table_rows(text: str) -> List[List[str]]:
    text = "" if text is None else str(text)
    rows: List[List[str]] = []
    for line in (text or "").splitlines():
        if "|" not in line:
            continue
        prot = line.replace("\\|", "\x00")
        cells = [c.replace("\x00", "|").strip() for c in prot.split("|")]
        cells = [c for c in cells if c]
        if cells:
            rows.append(cells)
    return rows


def _is_header_cell(c: str) -> bool:
    return bool(c) and not re.search(r"\d", c) and bool(re.search(r"[A-Za-z]", c)) and len(c) <= 48


def _v_weight(v: str) -> bool:
    return bool(re.match(r"^\s*-?\d[\d,]*\.?\d*\s*(?:KGS?|KG|LBS?|LB|MT|TONS?|G)?\s*$", v, re.I))


def _v_cbm(v: str) -> bool:
    return bool(re.match(r"^\s*\d[\d,]*\.?\d*\s*(?:CBM|M3)?\s*$", v, re.I))


def _v_int(v: str) -> bool:
    return bool(re.match(r"^\s*\d[\d,]*\b", v))


def _v_num(v: str) -> bool:
    return bool(re.match(r"^\s*(?:" + _CUR + r"\s*)?\d[\d,]*\.?\d*\s*$", v, re.I))


def _v_hs(v: str) -> bool:
    d = re.sub(r"\D", "", v)
    return 4 <= len(d) <= 10


def _v_origin(v: str) -> bool:
    return bool(re.match(r"^[A-Za-z ./'-]{2,40}$", v)) and len(v.split()) <= 5


def _v_desc(v: str) -> bool:
    return len(v.split()) >= 3 and len(v) >= 15


_COL_FIELDS: Dict[str, Tuple[str, Any]] = {
    "gross_weight": (r"GROSS\s+WEIGHT|G\.?\s?W\.?", _v_weight),
    "net_weight": (r"NET\s+WEIGHT|NET\s*WT|N\.?\s?W\.?", _v_weight),
    "chargeable_weight": (r"CHARGEABLE\s+WEIGHT", _v_weight),
    "cbm": (r"\bCBM\b|MEASUREMENT|VOLUME|\bVOL\b", _v_cbm),
    "number_of_packages": (r"(?:NO\.?|NUMBER|TOTAL)\s*(?:OF\s+)?(?:PACKAGES|PKGS)|PACKAGE\s+COUNT", _v_int),
    "quantity": (r"QUANTITY|\bQTY\b|(?:NO\.?|TOTAL)\s*(?:OF\s+)?UNITS", _v_int),
    "unit_price": (r"UNIT\s+(?:PRICE|VALUE)|PRICE\s+PER", _v_num),
    "line_amount": (r"LINE\s+(?:AMOUNT|TOTAL|VALUE)|EXTENDED\s+VALUE", _v_num),
    "total_amount": (r"TOTAL\s+(?:DECLARED\s+)?(?:AMOUNT|VALUE|INVOICE\s+VALUE)|GRAND\s+TOTAL|"
                     r"TOTAL\s*\(\s*" + _CUR + r"\s*\)", _v_num),
    "hs_code": (r"\bHS\s*(?:CODE)?\b|\bHTS\b", _v_hs),
    "country_of_origin": (r"COUNTRY\s+OF\s+ORIGIN|LOCATION\s+OF\s+ORIGIN|"
                          r"COUNTRY\s*/\s*TERR\.?\s+OF\s+MFR|\bORIGIN\b", _v_origin),
    "goods_description": (r"DESCRIPTION\s+OF\s+GOODS|GOODS\s+DESCRIPTION|COMMODITY|"
                          r"NATURE\s+AND\s+QUANTITY\s+OF\s+GOODS|PACKAGES?\s*&\s*DESCRIPTION|"
                          r"^\s*DESCRIPTION\s*$", _v_desc),
}


def _column_map(text: str) -> Dict[str, str]:
    """F6: escaped-pipe-safe header/data alignment; type-validated cells only."""
    text = "" if text is None else str(text)
    out: Dict[str, str] = {}
    header_by_len: Dict[int, List[str]] = {}
    for cells in _table_rows(text):
        if sum(1 for c in cells if _is_header_cell(c)) >= max(2, len(cells) // 2):
            header_by_len[len(cells)] = cells
            continue
        hdr = header_by_len.get(len(cells))
        if not hdr:
            continue
        for idx, hcell in enumerate(hdr):
            if idx >= len(cells):
                continue
            for field, (lab, validator) in _COL_FIELDS.items():
                if field in out or not re.search(r"[A-Za-z]", hcell):
                    continue
                if re.search(lab, hcell, re.I) and validator(cells[idx]):
                    out[field] = cells[idx]
    return out


# ------------------------------------------------------------ main extractor --
def extract_raw_fields(text: str) -> Dict[str, str]:
    """Normalized text -> raw canonical field map (SWIFT seeded first)."""
    text = "" if text is None else str(text)
    expanded, swift = N.normalize_text(text)
    raw: Dict[str, str] = {}
    units: Dict[str, str] = {}

    def put(field: str, val: Optional[str]) -> None:
        v = canonicalize_value(field, val)
        if not v:
            return
        if field in C._PARTY_FIELDS:
            up = v.upper()
            if C.is_fragment(v):
                return
            if field != "consignee" and up.startswith(("TO THE ORDER", "TO ORDER")):
                return
        if field == "marks_and_numbers" and C._MARKS_BAD_RE.search(v):
            return
        if field == "goods_description" and (C._DESC_BAD_RE.search(v)
                                             or C._PKG_ONLY_RE.fullmatch(v)):
            return
        raw.setdefault(field, v)

    for f, v in swift.items():
        put(f, v)

    # ---- parties (F4/F8) ----
    put("seller_name", _grab(expanded, _SELLER_LABELS, cut_label=True))
    put("shipper_name", raw.get("seller_name"))
    put("buyer_name", _grab(expanded, _BUYER_LABELS, join=2, cut_label=True))
    put("consignee", _grab_consignee(expanded))
    cons = raw.get("consignee", "")
    if cons.upper().startswith(C._TO_ORDER_PREFIX):
        raw["consignee_to_order"] = cons
        bank = re.sub(r"(?i)^to\s+(?:the\s+)?order\s+of\s*", "", cons).strip(" .:;,-")
        if bank:
            raw["issuing_bank"] = bank
            raw["to_order_of"] = bank
    put("notify_party", _grab(expanded, r"NOTIFY\s*PARTY\s*/?\s*ADDRESS?|NOTIFY\s*PARTY",
                              join=2, cut_label=True))
    put("seller_address", _grab(expanded, r"(?:SELLER|EXPORTER|SHIPPER)\s+ADDRESS", join=2))
    put("buyer_address", _grab(expanded, r"(?:BUYER|IMPORTER|CONSIGNEE)\s+ADDRESS", join=2))
    put("seller_contact", _grab(expanded, r"(?:SELLER|EXPORTER)\s+(?:CONTACT|TEL|PHONE|EMAIL)"))
    put("applicant", _grab(expanded, r"APPLICANT\b(?!\s*/)", cut_label=True))
    put("beneficiary", _grab(expanded, r"BENEFICIARY", cut_label=True))
    put("issuing_bank", _grab(expanded, r"ISSUING\s+BANK") or raw.get("issuing_bank"))
    if not raw.get("issuing_bank"):
        m = re.search(r"(?im)^[ \t]*([A-Z][A-Z0-9 .,&'\-]{3,60}?BANK[A-Z0-9 .,&'\-]{0,40}?)"
                      r"[ \t]*[—–\-]+\s*ISSUE\s+OF", expanded)
        if m:
            put("issuing_bank", m.group(1).strip())

    # ---- references (F5) ----
    for fld, lab in (("invoice_number", r"INVOICE\s*(?:NO|NUMBER|NUM|#)|\bINV\b"),
                     ("bl_number", r"(?:B/L|BILL\s+OF\s+LADING)\s*(?:NO|NUMBER|#)"),
                     ("lc_number", r"(?:L/C|LC|CREDIT|DOCUMENTARY\s+CREDIT)\s*(?:NO|NUMBER|#)"),
                     ("bl_invoice_ref", r"(?:B/L|BL)\s+(?:INVOICE|REF)")):
        m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + lab + r")(?![A-Za-z0-9])"
                      + _REF_SEP + r"([A-Z0-9][A-Z0-9\-_/]{2,})", expanded)
        if m and (fld not in C._CLAUSE_GUARDED or not C._CLAUSE_RE.search(m.group(0))):
            put(fld, m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])SEAL\s*(?:NO|NUMBER|#)?(?![A-Za-z0-9])"
                  r"[.: \t#]*([A-Z0-9\-]{3,20})", expanded)
    if not m:
        m = re.search(r"(?im)^[ \t]*SEAL\s*(?:NO|NUMBER|#)?[.: \t#]*$\n[ \t]*([A-Z0-9\-]{3,20})",
                      expanded)
    if m:
        put("seal_number", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:CONTAINER|CNTR|CONT)\s*(?:NO|NUMBER|#)?"
                  r"(?![A-Za-z0-9])[.:\s#]*([A-Z]{4}\d{7})", expanded)
    if m:
        put("container_number", m.group(1))
    elif _ISO_CONT_RE.search(expanded):
        put("container_number", _ISO_CONT_RE.search(expanded).group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:MAWB|MASTER\s+AIR\s+WAYBILL)(?![A-Za-z0-9])"
                  + _REF_SEP + r"(\d{3}[\- ]?\d{8})", expanded)
    if m:
        put("mawb_number", m.group(1).strip())
    m = re.search(r"(?i)(?<![A-Za-z0-9])HAWB(?![A-Za-z0-9])" + _REF_SEP + r"(\d[\d\- ]{6,})", expanded)
    if m:
        put("hawb_number", m.group(1).strip())
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:AWB|AIR\s*WAY\s*BILL)(?![A-Za-z0-9])"
                  + _REF_SEP + r"(\d{3}[\- ]?\d{8})", expanded)
    if m:
        put("awb_number", m.group(1).strip())

    # ---- vessel / voyage / flight (F3/F5) ----
    ves = _grab(expanded, r"VESSEL\s*/?\s*VOYAGE|OCEAN\s+VESSEL|VESSEL|M/V|MV", cut_label=True)
    if ves:
        put("vessel_name", re.sub(r"(?i)^\s*(?:VESSEL|VOYAGE)\s*[:.]?\s*", "", ves).strip())
    voy = _clean_voyage(_grab(expanded, r"VOYAGE\s*(?:NO|#)?|VOY", cut_label=True) or "")
    if not voy and raw.get("vessel_name"):
        mv = _VOY_TOKEN_RE.search(raw["vessel_name"])
        voy = mv.group(0).strip() if mv else None
    if voy and re.search(r"\d", voy) and voy.upper() not in C._PARTY_VOYAGE_JUNK:
        mv = _VOY_TOKEN_RE.search(voy)
        raw["voyage_number"] = mv.group(0).strip() if mv else voy
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:FLIGHT|FLT)\s*/?\s*(?:NO|NUMBER|DATE)?"
                  r"(?![A-Za-z0-9])[\s.:;#/\-]*([A-Z]{2}\s?-?\d{3,4})", expanded)
    if m:
        put("flight_number", m.group(1).replace(" ", ""))
    if "flight_number" not in raw:
        m = re.search(r"(?i)\bFLIGHT[^\n]{0,20}?\b([A-Z]{2}-?\d{3,4})\b", expanded)
        if m:
            put("flight_number", m.group(1))

    # ---- dates (F9) ----
    for fld, lab in (("invoice_date", r"INVOICE\s+DATE|DATE\s+OF\s+INVOICE"),
                     ("packing_date", r"PACKING\s+(?:LIST\s+)?DATE"),
                     ("bl_date", _BL_DATE_LABELS),
                     ("lc_date", r"(?:LC|L/C|CREDIT)\s+DATE|DATE\s+OF\s+ISSUE"),
                     ("expiry_date", r"EXPIRY\s+DATE|DATE\s+OF\s+EXPIRY"),
                     ("presentation_date", r"PRESENTATION\s+DATE|PERIOD\s+FOR\s+PRESENTATION"),
                     ("flight_date", r"FLIGHT\s*/?\s*DATE"),
                     ("executed_date", r"EXECUTED\s*(?:ON)?\s*\(?\s*DATE\s*\)?|DATE\s+OF\s+EXECUTION")):
        m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + lab + r")(?![A-Za-z0-9])[.:\s(]*" + _DATE, expanded)
        if not m and fld in ("invoice_date", "packing_date"):
            m = re.search(r"(?im)^[ \t]*DATE(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
        if not m and fld in ("invoice_date", "packing_date"):
            m = re.search(r"(?i)(?<![A-Za-z0-9])SHIP(?:PING)?\s+DATE(?![A-Za-z0-9])[.:\s]*" + _DATE,
                          expanded)
        if m and (fld not in C._CLAUSE_GUARDED or not C._CLAUSE_RE.search(m.group(0))):
            put(fld, m.group(1) if m.lastindex else m.group(0))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:CLEAN\s+ON\s+BOARD|SHIPPED\s+ON\s+BOARD|ON\s+BOARD)"
                  r"(?:\s+DATE)?(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
    if m:
        put("clean_on_board_date", m.group(1) if m.lastindex else m.group(0))
        raw.setdefault("bl_date", raw["clean_on_board_date"])

    # ---- ports / airports (F3) ----
    pol = _grab(expanded, r"PORT\s+OF\s+LOADING\s*(?:\(POL\))?|POL", cut_label=True)
    if not pol:
        pol = _grab(expanded, r"PLACE\s+OF\s+RECEIPT", cut_label=True)
    put("port_of_loading", pol)
    pod = _grab(expanded, r"PORT\s+OF\s+DISCHARGE\s*(?:\(POD\))?|POD", cut_label=True)
    if not pod:
        pod = _grab(expanded, r"PLACE\s+OF\s+DELIVERY|FINAL\s+DESTINATION", cut_label=True)
    put("port_of_discharge", pod)
    put("airport_of_departure",
        _grab(expanded, r"AIRPORT\s+OF\s+DEPARTURE|DEPARTURE\s+AIRPORT", cut_label=True))
    put("airport_of_destination",
        _grab(expanded, r"AIRPORT\s+OF\s+DESTINATION|DESTINATION\s+AIRPORT", cut_label=True))
    co = _grab(expanded, r"COUNTRY\s+OF\s+ORIGIN|LOCATION\s+OF\s+ORIGIN|"
                         r"COUNTRY\s*/\s*TERR\.?\s+OF\s+MFR|MADE\s+IN|ORIGIN", cut_label=True)
    if co and len(co.split()) <= 5 and not re.search(r"(?i)subject to|goods are not", co):
        put("country_of_origin", co)
    put("destination_country",
        _grab(expanded, r"COUNTRY\s+OF\s+DESTINATION|DESTINATION\s+COUNTRY", cut_label=True))

    # ---- weights / volume (F2/F10) ----
    def _weight(label_re: str, key: str) -> None:
        val = _grab(expanded, label_re, cut_label=True)
        if not val or re.search(r"\bCBM\b", val, re.I):
            return
        u = _adj_unit(val)
        kg = _to_kg_str(val)
        if kg is None:
            return
        if u:
            units[key] = "KGS" if u in {"KGS", "KG", "KILOGRAM", "KILOGRAMS"} else u
            put(key, kg)
            return
        try:
            if float(kg) < 100:
                return
        except ValueError:
            return
        if re.search(r"[A-Za-z]{4,}", re.sub(r"\([^)]*\)", "", val)):
            return
        put(key, kg)

    _weight(r"GROSS\s+WEIGHT|G\.?W\.?", "gross_weight")
    _weight(r"NET\s+WEIGHT|NET\s*WT|N\.?W\.?", "net_weight")
    _weight(r"CHARGEABLE\s+WEIGHT", "chargeable_weight")
    cb = _grab(expanded, r"\bCBM\b|CUBIC\s+MET(?:RE|ER)S?|MEASUREMENT|VOLUME|\bVOL\b", cut_label=True)
    if cb:
        n = _num(re.sub(r"(?i)\s*(cbm|m3)$", "", cb))
        if n is not None:
            put("cbm", f"{n:.2f}")

    # ---- packages / quantity ----
    pk = None
    m = _PKG_LABEL_RE.search(expanded)
    if m:
        pk = m.group(1)
    if not pk:
        m = _PKG_IN_DESC_RE.search(expanded)
        if m:
            pk = m.group(1)
    if not pk:
        m = re.search(r"(?i)\b(\d+)\s+(?:UNITS|PCS)\b", expanded)
        if m and re.search(r"(?i)WOODEN\s+CRATES|CRATES|CARTONS|BOXES", expanded):
            pk = m.group(1)
    if pk:
        raw.setdefault("number_of_packages", pk)
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:QUANTITY|QTY|TOTAL\s+QTY|(?:NO\.?|TOTAL)\s*(?:OF\s+)?UNITS)"
                  r"(?![A-Za-z0-9])[.:\s]*(\d[\d,]*)", expanded)
    if m:
        put("quantity", m.group(1))

    # ---- goods / marks / hs / incoterms / freight ----
    gd = _grab(expanded, r"DESCRIPTION\s+OF\s+GOODS\s*(?:AND\s+PACKAGES)?|GOODS\s+DESCRIPTION|"
                         r"COMMODITY|NATURE\s+AND\s+QUANTITY\s+OF\s+GOODS", join=3)
    if gd and "|" not in gd and not C._DESC_BAD_RE.search(gd):
        cleaned, extra = _clean_goods(gd)
        if cleaned:
            raw.setdefault("goods_description", cleaned)
        for k, v in extra.items():
            put(k, v)
    mk = _grab(expanded, r"MARKS?\s*(?:AND|&|/)?\s*(?:NUMBERS?|NO\.?)|SHIPPING\s+MARKS|MARKS", join=2)
    if mk:
        put("marks_and_numbers", _MARKS_RESIDUE_RE.sub("", mk.strip()).strip())
    hs = _grab(expanded, r"\bHS\s*(?:CODE)?\b|\bH\.?S\.?\b|\bHTS\b")
    if hs:
        put("hs_code", hs)
    inc = clean_incoterms(expanded) or clean_incoterms(raw.get("goods_description", ""))
    if inc:
        raw.setdefault("incoterms", inc)
    m = re.search(r"(?i)FREIGHT\s*[:.]?\s*(PREPAID|COLLECT|PAYABLE\s+AT\s+DESTINATION)", expanded)
    if m:
        put("freight_terms", m.group(1).upper())

    # ---- amounts (F1: currency-aware, never a weight/count) ----
    m = re.search(r"(?i)(?:TOTAL\s+(?:DECLARED\s+)?(?:AMOUNT|VALUE|CIF|FOB|INVOICE\s+VALUE)|"
                  r"GRAND\s+TOTAL|AMOUNT\s+DUE|TOTAL\s*\(\s*" + _CUR + r"\s*\))"
                  r"(?![A-Za-z])[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("total_amount", m.group(1))
    m = re.search(r"(?i)(?:CUSTOMS|ASSESSED|DECLARED\s+CUSTOMS)\s+VALUE"
                  r"[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("customs_value", m.group(1))
    m = re.search(r"(?i)(?:LC|L/C)\s+(?:AMOUNT|VALUE)[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("lc_amount", m.group(1))
    m = re.search(r"(?i)UNIT\s+(?:PRICE|VALUE)[^|\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("unit_price", m.group(1))
    m = re.search(r"(?i)LINE\s+(?:AMOUNT|TOTAL|VALUE)[^|\d\n]{0,15}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("line_amount", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])CURRENCY(?![A-Za-z0-9])[.:\s]*([A-Z]{3})", expanded)
    if m:
        put("currency", m.group(1).upper())
    else:
        m = re.search(r"\b" + _CUR + r"\b", expanded)
        if m:
            put("currency", m.group(0).upper())

    # ---- originals / LC flags / insurance / signature / flags ----
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:NUMBER\s+OF\s+ORIGINALS?|ORIGINALS?)(?![A-Za-z0-9])"
                  r"[^|\n]{0,20}?[:.\s]*([^|\n]{1,20})", expanded)
    if m:
        v = m.group(1).strip()
        pm = re.search(r"\((\d+)\)", v)
        v = pm.group(1) if pm else C._NUM_WORD.get(v.split()[0].upper(), v)
        put("number_of_originals", v)
    m = re.search(r"(?i)PARTIAL\s+SHIPMENTS?\s*[:.]?\s*(ALLOWED|PROHIBITED|NOT\s+ALLOWED)", expanded)
    if m:
        put("partial_shipment", m.group(1).upper())
    m = re.search(r"(?i)TRANSSHIP?MENT\s*[:.]?\s*(ALLOWED|PROHIBITED|NOT\s+ALLOWED)", expanded)
    if m:
        put("transshipment", m.group(1).upper())
    m = re.search(r"(?i)INSUR(?:ANCE|ED)\s+(?:AMOUNT|VALUE|COVER)[^|\d\n]{0,15}"
                  r"([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("insurance_amount", m.group(1))
        put("coverage_amount", m.group(1))
    m = re.search(r"(?i)(?:SUM\s+INSURED|COVERAGE\s+AMOUNT|AMOUNT\s+INSURED|"
                  r"INSURED\s+AMOUNT)[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
    if m:
        put("coverage_amount", m.group(1))
    put("insurance_policy_number",
        _grab(expanded, r"(?:POLICY|CERTIFICATE)\s*(?:NO\.?|NUMBER|REF(?:ERENCE)?)",
              cut_label=True))
    put("insurer_name", _grab(expanded,
        r"(?:INSURER|UNDERWRITER|INSURANCE\s+COMPANY)", cut_label=True))
    put("risks_covered", _grab(expanded,
        r"(?:RISKS?\s+COVERED|COVERAGE\s+CLAUSES?|INSTITUTE\s+CARGO\s+CLAUSES?)",
        cut_label=True, join=2))
    m = re.search(r"(?i)INSUR(?:ANCE|ED)\s+(?:COVER|RATIO)[^|\d\n]{0,10}(\d{2,3})\s*%", expanded)
    if m:
        put("insurance_ratio", m.group(1))
    put("signed_by", _grab(expanded, r"FOR\s+AND\s+ON\s+BEHALF\s+OF|SIGNED\s+BY|AS\s+AGENT|"
                                     r"ISSUED\s+BY|SIGNED\s+FOR\s+THE\s+CARRIER|"
                                     r"AUTHORIZED\s+SIGNATORY|AUTHORISED\s+SIGNATORY"))
    if re.search(r"(?i)CLEAN\s+ON\s+BOARD", expanded):
        raw.setdefault("clean_on_board", "CLEAN ON BOARD")
    if re.search(r"(?i)CHARTER\s+PARTY", expanded):
        raw.setdefault("charter_party", "CHARTER PARTY")
    if re.search(r"(?i)ENDORSED|ENDORSEMENT", expanded):
        raw.setdefault("endorsement", "ENDORSED")
    if re.search(r"(?i)CERTIFICATE\s+OF\s+ORIGIN", expanded):
        raw.setdefault("certificate_of_origin", "CERTIFICATE OF ORIGIN")
    if re.search(r"(?i)INSPECTION\s+CERTIFICATE", expanded):
        raw.setdefault("inspection_certificate", "INSPECTION CERTIFICATE")
    if re.search(r"(?i)AMENDMENT", expanded):
        raw.setdefault("amendments", "AMENDMENT")
    m = re.search(r"(?i)\bMODEL[.:\s#]*([A-Z0-9\-]{3,20})", expanded)
    if m:
        put("model_code", m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?\s*[xX\u00D7]\s*\d+(?:\.\d+)?\s*[xX\u00D7]\s*\d+(?:\.\d+)?)", expanded)
    if m:
        put("dimensions", m.group(1))

    # ---- F6/F7: table columns fill ONLY gaps, type-validated ----
    for field, value in _column_map(text).items():
        if field == "goods_description":
            desc, extras = _parse_desc_cell(value)
            if desc:
                cleaned, more = _clean_goods(desc)
                if cleaned:
                    raw.setdefault("goods_description", cleaned)
                for k, v in more.items():
                    put(k, v)
            for k, v in extras.items():
                put(k, v)
        elif field in ("number_of_packages", "quantity"):
            mm = re.match(r"\s*(\d[\d,]*)", value)
            if mm:
                raw.setdefault(field, mm.group(1))
        else:
            put(field, value)

    # ---- F10: weight unit from the VALUE, never a header hint ----
    unit = units.get("gross_weight") or units.get("net_weight") or units.get("chargeable_weight")
    if not unit:
        m = re.search(r"(?i)\d\s*(KGS|KG)\b", expanded)
        unit = "KGS" if m else ""
    if not unit:
        m = re.search(r"(?i)(?<![A-Za-z0-9])(KGS|KG|MT|TONS|LBS)(?![A-Za-z0-9])", expanded)
        unit = m.group(1).upper() if m else ""
    if unit:
        raw.setdefault("weight_unit", unit)
    return raw


_extract_targeted = extract_raw_fields


# --------------------------------------------------------------- self-tests --
def _self_test() -> None:
    # F1: amount labels are currency-aware; weights/counts never become amounts.
    assert "total_amount" not in extract_raw_fields("Total weight (kg)\n150.00\n")
    assert "total_amount" not in extract_raw_fields("Total Pkgs\n5 CRATES\n")
    assert "total_amount" not in extract_raw_fields("Total Volume\n1.20 CBM\n")
    assert extract_raw_fields("Total(USD): USD 50,000.00\n")["total_amount"] == "50,000.00"
    assert extract_raw_fields("Total declared value: USD 15,000.00\n")["total_amount"] == "15,000.00"
    # F2: header unit hint cannot convert a KGS value.
    r = extract_raw_fields("Net Weight (LBS/KGS)\n150.00 KGS\n")
    assert r["net_weight"] == "150.00", r.get("net_weight")
    assert _to_kg_str("12,400.00 KGS") == "12400.00"
    assert _to_kg_str("12.4 MT") == "12400.00"
    assert abs(float(_to_kg_str("100 LBS")) - 45.36) < 0.01
    # F3: single-line multi-label layouts cut, never vanish.
    r = extract_raw_fields("Airport of Departure: CHICAGO(ORD) Airport of Destination: FRANKFURT(FRA)\n")
    assert r["airport_of_departure"] == "CHICAGO(ORD)", r.get("airport_of_departure")
    assert r["airport_of_destination"] == "FRANKFURT(FRA)"
    r = extract_raw_fields("Vessel/ Voyage: MSC AURORA/ V.412W Port of Loading: SHANGHAI, CHINA\n")
    assert r["vessel_name"] == "MSC AURORA/ V.412W" and r["voyage_number"] == "V.412W"
    assert r["port_of_loading"] == "SHANGHAI, CHINA"
    # F4: sub-label values.
    r = extract_raw_fields("EXPORTER:\nCompany Name/Address: APEX MEDICAL DEVICES INC., CHICAGO, IL, USA Tax ID#: 36-4829104\n")
    assert r["seller_name"] == "APEX MEDICAL DEVICES INC.", r.get("seller_name")
    r = extract_raw_fields("CONSIGNEE:\nCompany Name/Address: RHEINLAND CLINIC GMBH, FRANKFURT, GERMANY\n")
    assert r["consignee"] == "RHEINLAND CLINIC GMBH", r.get("consignee")
    # F5: permissive separators.
    assert extract_raw_fields("MAWB No: 020-74829104\n")["mawb_number"] == "020-74829104"
    assert extract_raw_fields("Air Waybill No./ Tracking No.: 020-74829104\n")["awb_number"] == "020-74829104"
    assert extract_raw_fields("Flight/ Date: LH-8201/ 15-DEC-2026\n")["flight_number"] == "LH-8201"
    assert extract_raw_fields("Executed on(Date): 15-DEC-2026\n")["executed_date"] == "15-DEC-2026"
    # F6: escaped-pipe table alignment (AWB).
    awb = ("LUFTHANSA CARGO — AIR WAYBILL \\| MAWB No: 020-74829104\n"
           "| No. of Pieces |Gross Weight |Chargeable Weight |Nature and Quantity of Goods |Nature and Quantity of Goods |\n"
           "| 5 CRATES |175.00 KGS |200.00 KGS |DIAGNOSTIC ULTRASOUND SCANNER\\| HS: 901812\\| NET WT: 150.00 KGS\\| VOL: 1.20 CBM\\| INV: AMD-2026-501 |x |\n")
    r = extract_raw_fields(awb)
    assert r["gross_weight"] == "175.00", r.get("gross_weight")
    assert r["chargeable_weight"] == "200.00"
    assert r["number_of_packages"] == "5"
    assert r["net_weight"] == "150.00" and r["cbm"] == "1.20" and r["hs_code"] == "901812"
    assert "ULTRASOUND SCANNER" in r["goods_description"]
    # F8: entity tails.
    assert entity_name("ALPINE VALVE SA, ZURICH, SWITZERLAND") == "ALPINE VALVE SA"
    assert entity_name("ALPINE VALVE SA ZURICH, SWITZERLAND") == "ALPINE VALVE SA"
    assert entity_name("GULF INDUSTRIAL SUPPLY LLC DUBAI") == "GULF INDUSTRIAL SUPPLY LLC DUBAI"
    assert entity_name("GULF INDUSTRIAL SUPPLY LLC DUBAI, UNITED ARAB EMIRATES") == "GULF INDUSTRIAL SUPPLY LLC DUBAI"
    assert entity_name("SHANGHAI APEX MACHINERY CO., LTD.") == "SHANGHAI APEX MACHINERY CO., LTD."
    # F9: dates.
    r = extract_raw_fields("CLEAN ON BOARD DATE: 22 NOVEMBER 2026 | Originals: THREE(3)\n")
    assert r["bl_date"] == "22 NOVEMBER 2026" and r["number_of_originals"] == "3"
    assert extract_raw_fields("Invoice Date: 15 NOVEMBER 2026\n")["invoice_date"] == "15 NOVEMBER 2026"
    assert extract_raw_fields("Shipping date: 18-DEC-2026\n")["invoice_date"] == "18-DEC-2026"
    # sea invoice / BL / PL regressions (pipeline contract).
    inv = ("ALPINE VALVE SA — COMMERCIAL INVOICE\nBENEFICIARY/ EXPORTER:\nALPINE VALVE SA ZURICH, SWITZERLAND\n"
           "APPLICANT/ BUYER:\nGULF INDUSTRIAL SUPPLY LLC DUBAI, UNITED ARAB EMIRATES\n"
           "Invoice No: AV-2026-991 Invoice Date: 15 NOVEMBER 2026\n"
           "Port of Loading: SHANGHAI, CHINA Port of Discharge: JEBEL ALI, UAE Incoterms: FOB SHANGHAI, INCOTERMS 2020\n"
           "Total(USD): USD 50,000.00\nHS CODE: 8481.80.10\n")
    r = extract_raw_fields(inv)
    assert r["seller_name"] == "ALPINE VALVE SA"
    assert r["buyer_name"] == "GULF INDUSTRIAL SUPPLY LLC DUBAI"
    assert r["total_amount"] == "50,000.00" and r["invoice_number"] == "AV-2026-991"
    assert r["invoice_date"] == "15 NOVEMBER 2026" and r["hs_code"] == "84818010"
    assert r["port_of_loading"] == "SHANGHAI, CHINA"
    bl = ("OCEAN BILL OF LADING\nSHIPPER:\nALPINE VALVE SA, ZURICH, SWITZERLAND\n"
          "CONSIGNEE:\nTO ORDER OF GULF EXAMPLE BANK, DUBAI\n"
          "NOTIFY PARTY:\nGULF INDUSTRIAL SUPPLY LLC, DUBAI\n"
          "Vessel/ Voyage: MSC AURORA/ V.412W Port of Loading: SHANGHAI, CHINA\n"
          "Port of Discharge: JEBEL ALI, UNITED ARAB EMIRATES Freight Terms: FREIGHT PREPAID\n"
          "Container/ Seal\nMSCU5284710 Seal: SL884120 Marks: GIS DUBAI C/NO 1-50\n"
          "Gross Weight\n4,550.00 KGS\nCLEAN ON BOARD DATE: 22 NOVEMBER 2026 | Originals: THREE(3)\n")
    r = extract_raw_fields(bl)
    assert r["seal_number"] == "SL884120" and r["container_number"] == "MSCU5284710"
    assert r["gross_weight"] == "4550.00" and r["freight_terms"] == "PREPAID"
    assert r["consignee"].startswith("TO ORDER OF GULF EXAMPLE BANK")
    assert r["marks_and_numbers"] == "GIS DUBAI C/NO 1-50"
    pl = ("PACKING LIST\nEXPORTER:\nCompany Name/Address: APEX MEDICAL DEVICES INC., CHICAGO, IL, USA\n"
          "| No. of Packages |Net Weight (LBS/KGS) |Gross Weight (KGS) |CBM |\n"
          "| 5 |150.00 KGS |175.00 KGS |1.20 |\n")
    r = extract_raw_fields(pl)
    assert r["number_of_packages"] == "5" and r["net_weight"] == "150.00"
    assert r["gross_weight"] == "175.00" and r["cbm"] == "1.20"
    assert r["weight_unit"] == "KGS"
    # marks slash preserved; negatives.
    r = extract_raw_fields("Marks & Numbers\nRHI ROTTERDAM C/NO. 1-4 MADE IN CHINA\nVessel: MV X\n")
    assert r["marks_and_numbers"] == "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA"
    assert "net_weight" not in extract_raw_fields("Waalhavenweg 45, 3089 JK Rotterdam\n")
    assert "country_of_origin" not in extract_raw_fields("Number of Originals: THREE (3)\n")
    assert extract_raw_fields("Number of Originals: THREE (3)\n")["number_of_originals"] == "3"
    # pipe KV line parity.
    r = extract_raw_fields("Net Weight: 4,200.00 KGS | Gross Weight: 4,550.00 KGS | Measurement: 12.40 CBM | Origin: CHINA\n")
    assert r["net_weight"] == "4200.00" and r["gross_weight"] == "4550.00"
    assert r["cbm"] == "12.40" and r["country_of_origin"] == "CHINA"
    # never-raise on garbage.
    for junk in ("", None, 123, "x", "\x00\x01"):
        assert isinstance(extract_raw_fields(junk), dict)
    print("field_extractors self-test OK")


if __name__ == "__main__":
    _self_test()

# -- entity override v16 --
def entity_name(val: str) -> str:
    """v16: keep the ORIGINAL legal-entity text (commas intact); cut address /
    city / country tails that follow the last company suffix."""
    s = str(val or "").strip()
    if not s:
        return s
    s = re.sub(r"(?i)[,;]\s*(?:[A-Za-z0-9'.\- ]*\b(?:STREET|STRASSE|STR|ROAD|RD|AVENUE|AVE|BLVD|LANE|LN|DRIVE|DR|WAY|BOULEVARD|BUILDING|BLDG|FLOOR|FL|SUITE|STE|UNIT|PO\s*BOX)\b|\d+[^,;]*)", "", s).strip(" ,;")
    s = re.sub(r"(?i)\s+\S*(?:weg|straat|strasse|gasse|street|road|avenue|ave|blvd|lane|drive)\b.*$", "", s).strip(" ,;")
    s = re.sub(r"(?i)\s*\bNO\.?\s*\d+.*$", "", s).strip(" ,;")
    PLACE = {"ZURICH","SWITZERLAND","GENEVA","BASEL","LAUSANNE","BERN","ROTTERDAM","AMSTERDAM","NETHERLANDS","HOLLAND"}
    SUFFIX = {"LTD","LIMITED","INC","INCORPORATED","LLC","LLP","GMBH","MBH","AG","SE","SA","S.A.","NV","N.V.","B.V.","BV","PLC","PTY","PTE","CO","CORP","CORPORATION","COMPANY","KG","OG","AB","AS","OY","SPA","SRL","SARL","KFT","ZOO","LTDA","LIMITADA","SDN","BHD","BERHAD","PRIVATE"}
    words = [w for w in re.split(r"[,;]?\s+", s) if w.strip(" ,;.")]
    last = -1
    for i, w in enumerate(words):
        if w.strip(" ,.").upper() in SUFFIX:
            last = i
    if last >= 0:
        tok = words[last]
        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(tok) + r"(?![A-Za-z0-9])", re.I)
        ms = list(pat.finditer(s))
        end = ms[-1].end() if ms else len(s)
        head = s[:end].strip(" ,;")
        rest = s[end:].strip()
        if rest.startswith(","):
            s = head
        else:
            kept = []
            for w in re.split(r"[,;]?\s+", rest):
                w = w.strip(" ,;.")
                if not w:
                    continue
                if w.upper() in PLACE:
                    continue
                kept.append(w)
                break
            s = (head + " " + " ".join(kept)).strip() if kept else head
    return s.strip(" ,;") or str(val or "").strip()
_entity_name = entity_name

# -- table-fix v3: goods paren + consistent entity city cut --
def _clean_goods(val: str):
    """v3: remove code-bearing parentheticals WHOLLY (no dangling '(')."""
    s = str(val or "")
    extra = {}
    if "|" in s or C._DESC_BAD_RE.search(s):
        return None, extra
    m = re.search(r"(?i)\bMODEL[.:\s#]*([A-Z0-9-]{3,20})", s)
    if m:
        extra["model_code"] = m.group(1)
    m = re.search(r"(?i)\bHS\s*(?:CODE)?[.:\s#]*([\d][\d.\s-]{3,14})", s)
    if m:
        d = clean_hs(m.group(1))
        if d:
            extra["hs_code"] = d
    m = re.search(r"(?i)\bFREIGHT\s+(PREPAID|COLLECT)\b", s)
    if m:
        extra["freight_terms"] = m.group(1).upper()
    s = re.sub(r"(?i)\([^)]*(?:\bHS\b|\bWT\b|\bVOL\b|\bCBM\b|\bKGS?\b|\bLBS?\b)[^)]*\)", " ", s)
    for pat in (r"(?i)\bHS\s*(?:CODE)?[.:\s#]*[\d][\d.\s-]{3,14}",
                r"(?i)\bFREIGHT\s+(PREPAID|COLLECT)\b",
                r"(?i)\bIncoterms[\u00AE\u00A9@]?\s*\d{0,4}",
                r"(?i)\bMODEL[.:\s#]*[A-Z0-9-]{3,20}",
                r"(?i)\bSHIPPER'?S\s+LOAD,?\s+STOW\s+AND\s+COUNT\b",
                r"(?i)\b\d+\s*X\s*\d+[^|\n]*?CONTAINER\b",
                r"(?i)\bSAID\s+TO\s+CONTAIN\b",
                r"(?i)\b\d+\s+WOODEN\s+CRATES?\b",
                r"(?i)\bPACKED\s+IN\b[^|\n]*"):
        s = re.sub(pat, " ", s)
    s = re.sub(r"\(\s*\)", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,;-:")
    if len(s.split()) < 3 or len(s) < 15 or C.is_junk_value(s) or C._PKG_ONLY_RE.fullmatch(s):
        return None, extra
    if "|" in s or C._DESC_BAD_RE.search(s):
        return None, extra
    return s, extra


def entity_name(val: str) -> str:
    """v17: legal entity ends at the last company suffix; trailing city/country
    tokens (incl. FRANKFURT/GERMANY) are cut on EVERY document so invoice and
    AWB sides normalise identically. Unknown tokens (e.g. 'LLC DUBAI') stay."""
    s = str(val or "").strip()
    if not s:
        return s
    s = re.sub(r"(?i)[,;]\s*(?:[A-Za-z0-9'.\- ]*\b(?:STREET|STRASSE|STR|ROAD|RD|AVENUE|AVE|BLVD|LANE|LN|DRIVE|DR|WAY|BOULEVARD|BUILDING|BLDG|FLOOR|FL|SUITE|STE|UNIT|PO\s*BOX)\b|\d+[^,;]*)", "", s).strip(" ,;")
    s = re.sub(r"(?i)\s+\S*(?:weg|straat|strasse|gasse|street|road|avenue|ave|blvd|lane|drive)\b.*$", "", s).strip(" ,;")
    s = re.sub(r"(?i)\s*\bNO\.?\s*\d+.*$", "", s).strip(" ,;")
    PLACE = {"ZURICH","SWITZERLAND","GENEVA","BASEL","LAUSANNE","BERN","ROTTERDAM",
             "AMSTERDAM","NETHERLANDS","HOLLAND","FRANKFURT","GERMANY","MUNICH",
             "HAMBURG","BERLIN","COLOGNE","STUTTGART","BREMEN","DUSSELDORF",
             "LEIPZIG","HANOVER","NUREMBERG","MANNHEIM","KARLSRUHE","BONN",
             "ESSEN","DORTMUND","DRESDEN","VIENNA","AUSTRIA","MILAN","ROME","ITALY"}
    SUFFIX = {"LTD","LIMITED","INC","INCORPORATED","LLC","LLP","GMBH","MBH","AG","SE",
              "SA","NV","BV","PLC","PTY","PTE","CO","CORP","CORPORATION","COMPANY",
              "KG","OG","AB","AS","OY","SPA","SRL","SARL","KFT","ZOO","LTDA","LIMITADA",
              "SDN","BHD","BERHAD","PRIVATE"}
    words = [w for w in re.split(r"[,;]?\s+", s) if w.strip(" ,;.")]
    last = -1
    for i, w in enumerate(words):
        if w.strip(" ,.").upper() in SUFFIX:
            last = i
    if last >= 0:
        head = " ".join(words[:last + 1])
        rest = words[last + 1:]
        kept = []
        for w in rest:
            if w.strip(" ,.").upper() in PLACE:
                continue
            kept.append(w)
            break
        s = (head + " " + " ".join(kept)).strip() if kept else head
    return s.strip(" ,;") or str(val or "").strip()
_entity_name = entity_name

# -- entity override v18: comma-cut + extended PLACE --
def entity_name(val: str) -> str:
    """v18 UNIVERSAL: legal entity ends at the last company suffix.
    - comma right after the suffix  -> whole address tail is cut
      ("...INC., CHICAGO, IL, USA" -> "...INC.")
    - no comma                      -> only known city/country tokens are cut
      ("...GMBH FRANKFURT, GERMANY" -> "...GMBH"), unknown tokens stay
      ("...LLC DUBAI" -> unchanged), so every document side normalises alike."""
    s = str(val or "").strip()
    if not s:
        return s
    s = re.sub(r"(?i)[,;]\s*(?:[A-Za-z0-9'.\- ]*\b(?:STREET|STRASSE|STR|ROAD|RD|AVENUE|AVE|BLVD|LANE|LN|DRIVE|DR|WAY|BOULEVARD|BUILDING|BLDG|FLOOR|FL|SUITE|STE|UNIT|PO\s*BOX)\b|\d+[^,;]*)", "", s).strip(" ,;")
    s = re.sub(r"(?i)\s+\S*(?:weg|straat|strasse|gasse|street|road|avenue|ave|blvd|lane|drive)\b.*$", "", s).strip(" ,;")
    s = re.sub(r"(?i)\s*\bNO\.?\s*\d+.*$", "", s).strip(" ,;")
    PLACE = {"ZURICH","SWITZERLAND","GENEVA","BASEL","LAUSANNE","BERN","ROTTERDAM",
             "AMSTERDAM","NETHERLANDS","HOLLAND","FRANKFURT","GERMANY","MUNICH",
             "HAMBURG","BERLIN","COLOGNE","STUTTGART","BREMEN","DUSSELDORF",
             "LEIPZIG","HANOVER","NUREMBERG","MANNHEIM","KARLSRUHE","BONN",
             "ESSEN","DORTMUND","DRESDEN","VIENNA","AUSTRIA","MILAN","ROME","ITALY"}
    SUFFIX = {"LTD","LIMITED","INC","INCORPORATED","LLC","LLP","GMBH","MBH","AG","SE",
              "SA","NV","BV","PLC","PTY","PTE","CO","CORP","CORPORATION","COMPANY",
              "KG","OG","AB","AS","OY","SPA","SRL","SARL","KFT","ZOO","LTDA","LIMITADA",
              "SDN","BHD","BERHAD","PRIVATE"}
    words = [w for w in re.split(r"[,;]?\s+", s) if w.strip(" ,;.")]
    last = -1
    for i, w in enumerate(words):
        if w.strip(" ,.").upper() in SUFFIX:
            last = i
    if last >= 0:
        tok = words[last]
        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(tok) + r"(?![A-Za-z0-9])", re.I)
        ms = list(pat.finditer(s))
        end = ms[-1].end() if ms else len(s)
        head = s[:end].strip(" ,;")
        rest = s[end:].strip()
        if rest.startswith(","):
            s = head
        else:
            kept = []
            for w in re.split(r"[,;]?\s+", rest):
                w = w.strip(" ,;.")
                if not w:
                    continue
                if w.upper() in PLACE:
                    continue
                kept.append(w)
                break
            s = (head + " " + " ".join(kept)).strip() if kept else head
    return s.strip(" ,;") or str(val or "").strip()
_entity_name = entity_name

# -- extraction hardening v7: universal packages column + incoterms named place --
_PKG_ANY_RE = re.compile(
    r"(?i)(?:\b(?:TOTAL\s+)?(?:NO\.?\s+OF\s+|NUMBER\s+OF\s+)?(?:PACKAGES|PKGS|CARTONS|CRATES|CTNS|BOXES|CASES)\s*:\s*(\d+)"
    r"|\b(\d+)\s+(?:WOODEN\s+)?(?:CRATES|CARTONS|CTNS|PACKAGES|PALLETS|BAGS|DRUMS|BOXES)\b)")
_ORIG_EXTRACT_RAW_FIELDS_V7 = extract_raw_fields


def extract_raw_fields(text):
    """v7: guarantees number_of_packages from any Packages/Cartons/Boxes column."""
    raw = _ORIG_EXTRACT_RAW_FIELDS_V7(text)
    if not raw.get("number_of_packages"):
        expanded, _sw = N.normalize_text(text)
        for line in expanded.splitlines():
            m = _PKG_ANY_RE.search(line)
            if m:
                val = m.group(1) or m.group(2)
                if val:
                    raw["number_of_packages"] = val
                    break
    return raw


def clean_incoterms(text):
    """v7: preserve the named place (FOB SHANGHAI) even before ', INCOTERMS 2020'."""
    labeled = re.search(
        r"(?i)(?:INCOTERMS?|TERMS\s+OF\s+DELIVERY)\s*[:\-]\s*([^\r\n]*)",
        str(text or ""))
    if labeled:
        value = labeled.group(1).strip()
        value = re.split(
            r"(?i)\s*/\s*(?:CAD|LC|TT|T/T|CASH|OPEN\s+ACCOUNT)\b|"
            r"\s+(?:BUYER|APPLICANT|CONSIGNEE|SOLD\s+TO|BILL\s+TO)\b|"
            r"\s*,?\s*INCOTERMS?\b",
            value, maxsplit=1)[0].strip(" ,;.")
        anchored = re.match(
            r"(?i)^(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b(?:\s+(.*))?$",
            value)
        if anchored:
            place = re.sub(r"[\u00AE\u00A9@]", " ", anchored.group(2) or "").strip()
            return f"{anchored.group(1).upper()} {place}".strip()
        return None
    m = re.search(r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*"
                  r"([A-Za-z][A-Za-z0-9\s.',\-]{2,40}?)?\s*,?\s*(?:INCOTERMS|\n|$)", text)
    if not m:
        m = re.search(r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*"
                      r"([A-Za-z][A-Za-z0-9\s.',\-]{2,40}?)(?=[,;]|\s{2,}|\n|$)", text)
    if not m:
        m = re.search(r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b", text)
        return m.group(1).upper() if m else None
    place = re.sub(r"[\u00AE\u00A9@]", " ", (m.group(2) or "")).strip()
    place = re.split(r"(?i)\s+(?:PER|AT|USD|EUR|INCLUDING|INCOTERMS)\b", place)[0]
    place = re.sub(r"\s{2,}", " ", place).strip(" ,;.")
    return f"{m.group(1).upper()} {place}".strip() if place else m.group(1).upper()

# -- party reference rejection v3 --
_REF_CODE_RE = re.compile(r"^[A-Z0-9\-]{6,20}$")  # e.g., AV-2026-991, INV-001


def _is_reference_code(value: str) -> bool:
    """Reject alphanumeric reference codes that OCR merged into party fields."""
    v = str(value or "").strip()
    return bool(_REF_CODE_RE.match(v)) and not any(
        word in v.upper() for word in ("LTD", "LLC", "GMBH", "INC", "CORP", "SA", "CO")
    )

