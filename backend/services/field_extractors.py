"""FalcTrust — field_extractors.py (v1: TEXT -> RAW FIELDS ONLY).
One job: declarative label/regex extraction over NORMALIZED text. Owns _grab
(the only place it exists), value canonicalisation (_canonicalize_value, used
by BOTH deterministic and Textract ingest for scanned=digital parity), and the
raw field map. No merging, no aliasing, no orchestration, no I/O.
"""
from __future__ import annotations
import re
from typing import Any, Dict, Optional, Tuple

from . import extraction_contracts as C
from . import text_normalizer as N

_LINE_HEADER_RE = re.compile(r"(?i)(unit\s*price|price\s*per|qty|quantity)")
_DATE = (r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
         r"|[A-Za-z]+ \d{1,2}[.,]?\s*\d{4}|\d{1,2}[\s\-/.][A-Za-z]{3,9}[\s\-/.]?\d{4})")
_ISO_CONT_RE = re.compile(r"\b([A-Z]{4}\d{7})\b")
_VOY_TOKEN_RE = re.compile(r"(?i)\bV[.\-\s]?(\d{3,}[A-Z0-9]*)\b")
_PKG_IN_DESC_RE = re.compile(r"(?i)\b(\d+)\s+(WOODEN\s+CRATES|CRATES|CARTONS|CTNS|PACKAGES|PALLETS|BAGS|DRUMS|BOXES)\b")
_PKG_TOTAL_RE = re.compile(r"(?i)(?:TOTAL|NUMBER|NO)\s+(?:OF\s+)?(?:PACKAGES|CARTONS|CRATES|CTNS|PALLETS|BAGS|DRUMS|BOXES)[^|\d\n]{0,10}(\d+)")
_WEIGHT_UNIT_RE = re.compile(r"(?i)\b(?:KGS?|KILOGRAMS?|MT|TONS?|TONNES?|LBS?|POUNDS?)\b")
_LABELISH_RE = re.compile(r"(?i)^[A-Z][A-Za-z0-9 /&()#.,'\-]{0,48}:\s*\S")
_TOTAL_ROW_RE = re.compile(r"(?i)^(?:sub)?total\b")
_MARKS_RESIDUE_RE = re.compile(r"(?i)^(?:marks?|numbers?|marks?\s*(?:&|and)\s*(?:nos?\.?|numbers?)|&\s*nos?\.?)+[\s:;,-]*")
_LABEL_STOP_RE = re.compile(
    r"(?i)\s{1,3}(?:PORT\s+OF|PLACE\s+OF|VESSEL|VOYAGE|FREIGHT|INCOTERMS|MARKS|CONTAINER|"
    r"SEAL|NET\s+WEIGHT|GROSS\s+WEIGHT|CBM|MEASUREMENT|ORIGIN|INVOICE\s+(?:NO|DATE)|"
    r"NOTIFY|CONSIGNEE|SHIPPER|EXPORTER|BENEFICIARY|APPLICANT|BUYER|DATE\s*:)")
_PORT_CODE_RE = re.compile(r"\s*\([A-Z]{5}\)\s*")
_CUR_PREFIX_RE = re.compile(r"^(?:USD|EUR|GBP|AED|SAR|CNY|JPY|PKR|INR|CAD|AUD|CHF)\s*", re.I)
_ADDR_CUT_RE = re.compile(
    r"(?i)[,;]\s*(?:[A-Za-z0-9'.\- ]*\b(?:STREET|STRASSE|STR|ROAD|RD|AVENUE|AVE|BLVD|LANE|LN|"
    r"DRIVE|DR|WAY|BOULEVARD|BUILDING|BLDG|FLOOR|FL|SUITE|STE|UNIT|PO\s*BOX)\b|\d+)")
_STREET_TAIL_RE = re.compile(r"(?i)\s+\S*(?:weg|straat|strasse|gasse|street|road|avenue|ave|blvd|lane|drive)\b.*$")
_NUMERIC_FIELDS = frozenset({"gross_weight", "net_weight", "cbm", "total_amount", "lc_amount",
                             "unit_price", "line_amount", "quantity", "number_of_packages",
                             "insurance_amount", "chargeable_weight"})
_BL_DATE_LABELS = (r"CLEAN\s+ON\s+BOARD\s+DATE|SHIPPED\s+ON\s+BOARD\s+DATE|ON\s+BOARD\s+DATE|"
                   r"DATE\s+OF\s+SHIPPING|SHIPPING\s+DATE|DATE\s+OF\s+ISSUE|B/L\s+DATE|BL\s+DATE|ON\s+BOARD")


def _num(v: Any) -> Optional[float]:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _to_kg_str(val: str) -> Optional[str]:
    m = re.search(r"(-?[0-9][0-9,]*\.?[0-9]*)", str(val or ""))
    if not m:
        return None
    n = _num(m.group(1))
    if n is None:
        return None
    up = str(val).upper()
    if re.search(r"\b(?:MT|TONS?|TONNES?)\b", up):
        n *= 1000.0
    elif re.search(r"\b(?:LBS?|POUNDS?)\b", up):
        n *= 0.4536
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
    m = re.search(r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b\s*"
                  r"([A-Za-z][A-Za-z0-9\s.'-]{2,40}?)?\s*(?:Incoterms|INCOTERMS|\n|$)", text)
    if not m:
        m = re.search(r"(?i)\b(EXW|FCA|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b", text)
        return m.group(1).upper() if m else None
    place = re.sub(r"\s{2,}", " ", re.sub(r"[\u00AE\u00A9@]", " ", (m.group(2) or "")).strip())
    return f"{m.group(1).upper()} {place}".strip() if place else m.group(1).upper()


def entity_name(val: str) -> str:
    s = str(val or "").strip()
    if not s:
        return s
    m = _ADDR_CUT_RE.search(s)
    if m:
        s = s[:m.start()].strip(" ,;")
    s = _STREET_TAIL_RE.sub("", s).strip(" ,;")
    s = re.sub(r"(?i)\s*\bNO\.?\s*\d+.*$", "", s).strip(" ,;")
    return s or str(val or "").strip()


def canonicalize_value(field: str, val: Any) -> Optional[str]:
    """SINGLE canonicaliser for deterministic AND Textract values (parity)."""
    if val is None:
        return None
    v = str(val).strip()
    if not v:
        return None
    if "|" in v:
        cells = [c.strip() for c in v.split("|") if c.strip()]
        pick = next((c for c in cells if re.search(r"\d", c)), None) if field in _NUMERIC_FIELDS else None
        v = (pick or (cells[0] if cells else "")).strip()
    if not v or C.is_junk_value(v):
        return None
    if field in ("hs_code",):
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
    elif field in ("vessel_name",):
        v = N.strip_clause(v)
    elif field in ("total_amount", "lc_amount", "unit_price", "line_amount",
                   "insurance_amount", "freight_amount"):
        v = _CUR_PREFIX_RE.sub("", v).strip()
    elif field in C._PARTY_FIELDS:
        v = entity_name(v)
    return v or None


def _cut_at_label(v: str) -> str:
    m = _LABEL_STOP_RE.search(v)
    return (v[:m.start()] if m else v).strip(" .:;|,-")


def _grab(text: str, label_re: str, join: int = 1, max_scan: int = 3,
          stop_after_re: Optional[str] = None, cut_label: bool = False) -> Optional[str]:
    guarded = r"(?<![A-Za-z0-9])(?:" + label_re + r")(?![A-Za-z0-9])"
    m = re.search(r"(?i)" + guarded + r"[^|\n]{0,20}?[:.\- \t]+([^|\n]{2,160})", text)
    if m:
        v = re.sub(r"(?<![A-Z])\.$", "", m.group(1).strip().lstrip(" .:;|").rstrip(" :;|")).rstrip()
        if cut_label:
            v = _cut_at_label(v)
        whole = C.norm_junk_key(m.group(0))
        if (v and whole not in C._HEADER_JUNK and not C.is_junk_value(v)
                and not C.is_fragment(v) and not _LABELISH_RE.match(v)):
            return v
    lines = (text or "").splitlines()
    label_line = r"(?im)^[ \t]*" + guarded + r"[ \t]*(?:\([^)\n]*\))?[ \t:]*$"
    for m in re.finditer(label_line, text):
        idx = text.count("\n", 0, m.start()) + 1
        picked = []
        for ln in lines[idx: idx + max_scan + 1]:
            s = ln.strip()
            if not s or "|" in s:
                break
            if s.endswith(":") or C.norm_junk_key(s) in C._HEADER_JUNK:
                break
            if _TOTAL_ROW_RE.match(s):
                continue
            if _LABELISH_RE.match(s):
                break
            if C.is_junk_value(s) or (C.is_fragment(s)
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
    stop = r"(?i)^TO\s+(?:THE\s+)?ORDER\s+OF\s+\S"
    for j in (1, 2, 3, 4):
        v = _grab(text, r"CONSIGNEE\s*\(?\s*OR\s*ORDER\s*\)?|CONSIGNEE",
                  join=j, max_scan=4, stop_after_re=stop)
        if v and not C.is_fragment(v):
            return v
    return None


def _clean_goods(val: str) -> Tuple[Optional[str], Dict[str, str]]:
    s = str(val or "")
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
    for pat in (r"(?i)\bFREIGHT\s+(PREPAID|COLLECT)\b", r"(?i)\bIncoterms[\u00AE\u00A9@]?\s*\d{0,4}",
                r"(?i)\bMODEL[.:\s#]*[A-Z0-9-]{3,20}", r"(?i)\bSHIPPER'?S\s+LOAD,?\s+STOW\s+AND\s+COUNT\b",
                r"(?i)\b\d+\s*X\s*\d+[^|\n]*?CONTAINER\b", r"(?i)\bSAID\s+TO\s+CONTAIN\b",
                r"(?i)\b\d+\s+WOODEN\s+CRATES?\b", r"(?i)\bPACKED\s+IN\b[^|\n]*"):
        s = re.sub(pat, " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,;-:")
    if len(s.split()) < 3 or len(s) < 15 or C.is_junk_value(s) or C._PKG_ONLY_RE.fullmatch(s):
        return None, extra
    if "|" in s or C._DESC_BAD_RE.search(s):
        return None, extra
    return s, extra


def _clean_voyage(val: str) -> Optional[str]:
    s = N.strip_clause(val)
    s = re.sub(r"(?i)^\s*(?:MV|M/V|VESSEL|VOYAGE|VOY|NO.?)\s*[:.\s]*", "", s).strip(" .:;")
    if not re.search(r"\d", s) or C.is_junk_value(s):
        return None
    return s


def extract_raw_fields(text: str) -> Dict[str, str]:
    """Normalized text -> raw canonical field map (SWIFT seeded first)."""
    expanded, swift = N.normalize_text(text)
    raw: Dict[str, str] = {}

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
        if field == "goods_description" and (C._DESC_BAD_RE.search(v) or C._PKG_ONLY_RE.fullmatch(v)):
            return
        raw.setdefault(field, v)

    for f, v in swift.items():
        put(f, v)

    put("seller_name", _grab(expanded, r"SHIPPER\s*/?\s*EXPORTER|BENEFICIARY\s*/?\s*EXPORTER|"
                                       r"SELLER|EXPORTER|BENEFICIARY|SENDER|SHIPPER"))
    put("shipper_name", raw.get("seller_name"))
    put("buyer_name", _grab(expanded, r"TO\s*\(\s*APPLICANT\s*/\s*BUYER\s*\)|"
                                      r"TO\s*\(?\s*APPLICANT\s*/?\s*BUYER\s*\)?|"
                                      r"APPLICANT\s*/?\s*BUYER|BILL\s+TO|RECEIVER|SOLD\s+TO|BUYER|IMPORTER", join=2))
    put("consignee", _grab_consignee(expanded))
    cons = raw.get("consignee", "")
    if cons.upper().startswith(C._TO_ORDER_PREFIX):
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
    put("beneficiary", _grab(expanded, r"BENEFICIARY"))
    put("issuing_bank", _grab(expanded, r"ISSUING\s+BANK") or raw.get("issuing_bank"))
    if not raw.get("issuing_bank"):
        m = re.search(r"(?im)^[ \t]*([A-Z][A-Z0-9 .,&'\-]{3,60}?BANK[A-Z0-9 .,&'\-]{0,40}?)[ \t]*"
                      r"[—–\-]+\s*ISSUE\s+OF", expanded)
        if m:
            put("issuing_bank", m.group(1).strip())

    for fld, lab in (("invoice_number", r"INVOICE\s*(?:NO|NUMBER|NUM|#)"),
                     ("bl_number", r"(?:B/L|BILL\s+OF\s+LADING)\s*(?:NO|NUMBER|#)"),
                     ("lc_number", r"(?:L/C|LC|CREDIT)\s*(?:NO|NUMBER|#)"),
                     ("awb_number", r"(?:AWB|AIR\s+WAYBILL)\s*(?:NO|NUMBER|#)"),
                     ("bl_invoice_ref", r"(?:B/L|BL)\s+(?:INVOICE|REF)")):
        m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + lab + r")(?![A-Za-z0-9])[.:\s#]*([A-Z0-9][A-Z0-9\-_/]{2,})", expanded)
        if m and (fld not in C._CLAUSE_GUARDED or not C._CLAUSE_RE.search(m.group(0))):
            put(fld, m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])SEAL\s*(?:NO|NUMBER|#)?(?![A-Za-z0-9])[.: \t#]*([A-Z0-9\-]{3,20})", expanded)
    if not m:
        m = re.search(r"(?im)^[ \t]*SEAL\s*(?:NO|NUMBER|#)?[.: \t#]*$\n[ \t]*([A-Z0-9\-]{3,20})", expanded)
    if m:
        put("seal_number", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:CONTAINER|CNTR|CONT)\s*(?:NO|NUMBER|#)?(?![A-Za-z0-9])[.:\s#]*([A-Z]{4}\d{7})", expanded)
    if m:
        put("container_number", m.group(1))
    elif _ISO_CONT_RE.search(expanded):
        put("container_number", _ISO_CONT_RE.search(expanded).group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:AWB|AIR\s+WAYBILL)(?![A-Za-z0-9])[.:\s#]*(\d{3}-?\d{8})", expanded)
    if m:
        put("awb_number", m.group(1))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:MAWB|MASTER\s+AIR\s+WAYBILL)(?![A-Za-z0-9])[.:\s#]*([\d][\d\- ]{8,})", expanded)
    if m:
        put("mawb_number", m.group(1).strip())
    m = re.search(r"(?i)(?<![A-Za-z0-9])HAWB(?![A-Za-z0-9])[.:\s#]*([\d][\d\- ]{6,})", expanded)
    if m:
        put("hawb_number", m.group(1).strip())

    ves = _grab(expanded, r"VESSEL\s*/?\s*VOYAGE|OCEAN\s+VESSEL|VESSEL|M/V|MV", cut_label=True)
    if ves:
        put("vessel_name", re.sub(r"(?i)^\s*(?:VESSEL|VOYAGE)\s*[:.]?\s*", "", ves).strip())
    voy = _clean_voyage(_grab(expanded, r"VOYAGE\s*(?:NO|#)?|VOY") or "")
    if not voy and raw.get("vessel_name"):
        mv = _VOY_TOKEN_RE.search(raw["vessel_name"])
        voy = mv.group(0).strip() if mv else None
    if voy and re.search(r"\d", voy) and voy.upper() not in C._PARTY_VOYAGE_JUNK:
        mv = _VOY_TOKEN_RE.search(voy)
        raw["voyage_number"] = (mv.group(0).strip() if mv else voy)
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:FLIGHT|FLT)\s*(?:NO)?(?![A-Za-z0-9])[.:\s#]*([A-Z0-9]{2,10})", expanded)
    if m:
        put("flight_number", m.group(1))

    for fld, lab in (("invoice_date", r"INVOICE\s+DATE|DATE\s+OF\s+INVOICE"),
                     ("packing_date", r"PACKING\s+(?:LIST\s+)?DATE"),
                     ("bl_date", _BL_DATE_LABELS),
                     ("lc_date", r"(?:LC|L/C|CREDIT)\s+DATE|DATE\s+OF\s+ISSUE"),
                     ("expiry_date", r"EXPIRY\s+DATE|DATE\s+OF\s+EXPIRY"),
                     ("presentation_date", r"PRESENTATION\s+DATE")):
        m = re.search(r"(?i)(?<![A-Za-z0-9])(?:" + lab + r")(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
        if not m and fld in ("invoice_date", "packing_date"):
            m = re.search(r"(?im)^[ \t]*DATE(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
        if m and (fld not in C._CLAUSE_GUARDED or not C._CLAUSE_RE.search(m.group(0))):
            put(fld, m.group(1) if m.lastindex else m.group(0))
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:CLEAN\s+ON\s+BOARD|SHIPPED\s+ON\s+BOARD|ON\s+BOARD)"
                  r"(?:\s+DATE)?(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
    if m:
        put("clean_on_board_date", m.group(1) if m.lastindex else m.group(0))
        raw.setdefault("bl_date", raw["clean_on_board_date"])
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:EXECUTED|ISSUE|FLIGHT)\s+DATE(?![A-Za-z0-9])[.:\s]*" + _DATE, expanded)
    if m:
        put("executed_date", m.group(1) if m.lastindex else m.group(0))

    pol = _grab(expanded, r"PORT\s+OF\s+LOADING\s*(?:\(POL\))?|POL", cut_label=True)
    if not pol:
        pol = _grab(expanded, r"PLACE\s+OF\s+RECEIPT", cut_label=True)
    put("port_of_loading", pol)
    pod = _grab(expanded, r"PORT\s+OF\s+DISCHARGE\s*(?:\(POD\))?|POD", cut_label=True)
    if not pod:
        pod = _grab(expanded, r"PLACE\s+OF\s+DELIVERY|FINAL\s+DESTINATION", cut_label=True)
    put("port_of_discharge", pod)
    put("airport_of_departure", _grab(expanded, r"AIRPORT\s+OF\s+DEPARTURE|DEPARTURE\s+AIRPORT", cut_label=True))
    put("airport_of_destination", _grab(expanded, r"AIRPORT\s+OF\s+DESTINATION|DESTINATION\s+AIRPORT", cut_label=True))
    co = _grab(expanded, r"COUNTRY\s+OF\s+ORIGIN|ORIGIN|MADE\s+IN", cut_label=True)
    if co and len(co.split()) <= 5 and not re.search(r"(?i)subject to|goods are not", co):
        put("country_of_origin", co)
    put("destination_country", _grab(expanded, r"COUNTRY\s+OF\s+DESTINATION|DESTINATION\s+COUNTRY", cut_label=True))

    def _weight(label_re: str) -> Optional[str]:
        val = _grab(expanded, label_re, cut_label=True)
        if not val or re.search(r"\bCBM\b", val, re.I):
            return None
        kg = _to_kg_str(val)
        if not kg:
            return None
        if _WEIGHT_UNIT_RE.search(val):
            return kg
        try:
            if float(kg) < 100:
                return None
        except ValueError:
            return None
        return None if re.search(r"[A-Za-z]{4,}", val) else kg

    gw = _weight(r"GROSS\s+WEIGHT|G\.?W\.?")
    if gw:
        put("gross_weight", gw)
    nw = _weight(r"NET\s+WEIGHT|N\.?W\.?")
    if nw:
        put("net_weight", nw)
    wu = re.search(r"(?i)(?<![A-Za-z0-9])(KGS|KG|MT|TONS|LBS)(?![A-Za-z0-9])", expanded)
    if wu:
        put("weight_unit", wu.group(1).upper())
    cb = _grab(expanded, r"CBM|CUBIC\s+MET(?:RE|ER)S?|MEASUREMENT|VOLUME", cut_label=True)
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
        m = re.search(r"(?i)\bPACKAGES\s*[:]\s*(\d+)", expanded)
        if m:
            pk = m.group(1)
    if not pk:
        m = re.search(r"(?i)\b(\d+)\s+(?:UNITS|PCS)\b", expanded)
        if m and re.search(r"(?i)WOODEN\s+CRATES|CRATES|CARTONS|BOXES", expanded):
            pk = m.group(1)
    if pk:
        raw["number_of_packages"] = pk
    m = re.search(r"(?i)(?<![A-Za-z0-9])(?:QUANTITY|QTY|TOTAL\s+QTY)(?![A-Za-z0-9])[.:\s]*(\d[\d,]*)", expanded)
    if m:
        put("quantity", m.group(1))

    gd = _grab(expanded, r"DESCRIPTION\s+OF\s+GOODS\s*(?:AND\s+PACKAGES)?|GOODS\s+DESCRIPTION|COMMODITY", join=3)
    if gd and "|" not in gd and not C._DESC_BAD_RE.search(gd):
        cleaned, extra = _clean_goods(gd)
        if cleaned and "goods_description" not in raw:
            raw["goods_description"] = cleaned
        for k, v in extra.items():
            put(k, v)
    mk = _grab(expanded, r"MARKS?\s*(?:AND|&|/)?\s*(?:NUMBERS?|NO\.?)|SHIPPING\s+MARKS|MARKS", join=2)
    if mk:
        put("marks_and_numbers", _MARKS_RESIDUE_RE.sub("", mk.strip()).strip())
    hs = _grab(expanded, r"HS\s*(?:CODE)?|H\.?S\.?|HTS")
    if hs:
        put("hs_code", hs)
    inc = clean_incoterms(expanded) or clean_incoterms(raw.get("goods_description", ""))
    if inc:
        raw["incoterms"] = inc
    m = re.search(r"(?i)FREIGHT\s+(PREPAID|COLLECT|PAYABLE\s+AT\s+DESTINATION)", expanded)
    if m:
        put("freight_terms", m.group(1).upper())

    m = re.search(r"(?i)(?:TOTAL\s+(?:AMOUNT|VALUE|CIF|FOB|INVOICE\s+VALUE)|GRAND\s+TOTAL|AMOUNT\s+DUE|"
                  r"TOTAL\s*\(?[A-Z]{3}\)?)[^|\d\n]{0,20}([0-9][0-9,]*\.?[0-9]{0,2})", expanded)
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
        v = pm.group(1) if pm else C._NUM_WORD.get(v.split()[0].upper(), v)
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
    put("signed_by", _grab(expanded, r"FOR\s+AND\s+ON\s+BEHALF\s+OF|SIGNED\s+BY|AS\s+AGENT|ISSUED\s+BY|"
                                     r"SIGNED\s+FOR\s+THE\s+CARRIER|AUTHORIZED\s+SIGNATORY"))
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
    return raw


def _self_test() -> None:
    r = extract_raw_fields("Net Weight: 4,200.00 KGS | Gross Weight: 4,550.00 KGS | Measurement: 12.40 CBM | Origin: CHINA\n")
    assert r["net_weight"] == "4200.00" and r["gross_weight"] == "4550.00"
    assert r["cbm"] == "12.40" and r["country_of_origin"] == "CHINA"
    r2 = extract_raw_fields("Vessel/ Voyage: MSC AURORA/ V.412W Port of Loading: SHANGHAI, CHINA\n")
    assert r2["vessel_name"] == "MSC AURORA/ V.412W" and r2["port_of_loading"] == "SHANGHAI, CHINA"
    assert r2["voyage_number"] == "V.412W"
    r3 = extract_raw_fields("Total(USD): USD 50,000.00\n")
    assert r3["total_amount"] == "50,000.00"
    r4 = extract_raw_fields("CLEAN ON BOARD DATE: 22 NOVEMBER 2026 | Originals: THREE(3)\n")
    assert r4["bl_date"] == "22 NOVEMBER 2026" and r4["number_of_originals"] == "3"
    r5 = extract_raw_fields("BENEFICIARY/ EXPORTER: ALPINE VALVE SA, ZURICH, SWITZERLAND\n")
    assert r5["seller_name"] == "ALPINE VALVE SA"
    r6 = extract_raw_fields("Marks & Numbers\nRHI ROTTERDAM C/NO. 1-4 MADE IN CHINA\nVessel: MV X\n")
    assert r6["marks_and_numbers"] == "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA"
    assert "net_weight" not in extract_raw_fields("Waalhavenweg 45, 3089 JK Rotterdam\n")
    print("field_extractors self-test OK")


if __name__ == "__main__":
    _self_test()

# -- entity override v15 --
def entity_name(val: str) -> str:
    """v15: cut street/number tails AND a trailing known city/country that follows
    a company suffix; never cut unknown tokens (so 'LLC DUBAI' stays intact)."""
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
        keep = words[:last+1]
        for w in words[last+1:]:
            if w.strip(" ,.").upper() in PLACE:
                continue
            keep.append(w)
            break
        s2 = " ".join(keep).strip(" ,;")
        if s2:
            s = s2
    return s.strip(" ,;") or str(val or "").strip()
_entity_name = entity_name

