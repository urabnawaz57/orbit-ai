"""FalcTrust — field_recovery.py (Universal Field Recovery Net v1).

ONE job: after existing extraction, RECOVER fields that ARE present in the
document but were missed — on BOTH digital-PDF and scanned-OCR paths, for any
country, language or script.

GUARANTEES
 G1 FILL-ONLY   : a field holding a valid value is NEVER modified.
 G2 HARD VETO   : reference/tax identifiers never become invoice/party fields.
 G3 VALUE-TYPE  : every recovered value must pass its family validator.
 G4 LANG-FREE   : value shape, SWIFT tags, table geometry, ISO codes first.
 G5 PARITY      : one engine + one vocabulary => identical on both paths.
 G6 NO SILENT LOSS: still-missing required fields are reported with a reason.
 G7 NEVER RAISES.
 G8 RULES UNTOUCHED: only adds entries to the fields dict.

ROLLBACK: set env FALCTRUST_FIELD_RECOVERY=0 (instant), or delete this file.
"""
from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:
    from rapidfuzz import fuzz as _fuzz
except Exception:
    _fuzz = None

_HERE = os.path.dirname(os.path.abspath(__file__))
_VOCAB: Dict[str, Any] = {}
try:
    with open(os.path.join(_HERE, "field_vocabulary.json"), "r", encoding="utf-8") as _fh:
        _VOCAB = json.load(_fh).get("fields", {})
except Exception as _exc:
    logger.warning("[recovery] source=vocab confidence=0.00 decision_reason=%s | vocabulary unavailable", _exc)

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹０１２３４５６７８９", "012345678901234567890123456789")
_MONTHS: Dict[str, int] = {}
for _i, _grp in enumerate([
    "jan january janeiro janvier januar enero gennaio januari ocak январь january",
    "feb february fevereiro février februar febrero febbraio februari şubat февраль",
    "mar march março mars märz marzo marzo maret mart март",
    "apr april abril avril april abril aprile april nisan апрель",
    "may maio mai mai mayo maggio mei mayıs май",
    "jun june junho juin juni junio giugno juni haziran июнь",
    "jul july julho juillet juli julio luglio juli temmuz июль",
    "aug august agosto août august agosto agosto agustus ağustos август",
    "sep sept september setembro septembre septiembre settembre september eylül сентябрь",
    "oct october outubro octobre oktober octubre ottobre oktober ekim октябрь",
    "nov november novembro novembre noviembre novembre november kasım ноябрь",
    "dec december dezembro décembre dezember diciembre dicembre desember aralık декабрь",
], 1):
    for _w in _grp.split():
        _MONTHS.setdefault(_w.lower(), _i)

_SUFFIX = re.compile(
    r"(?i)\b(?:LTD|LIMITED|LLC|LLP|INC|INCORPORATED|CORP|CORPORATION|COMPANY|CO|PLC|PTY|PTE|"
    r"GMBH|MBH|AG|KG|SE|SA|S\.A|SARL|SAS|SPA|SRL|BV|NV|AB|AS|OY|APS|Z\s?O\.?O|OOO|AO|ZAO|PAO|"
    r"JSC|PJSC|TBK|PT|CV|SDN\s?BHD|BHD|KK|LTDA|EIRELI|ME|SAC|A\.?Ş|SAN\s?VE\s?TIC|"
    r"株式会社|有限会社|有限公司|股份有限公司|ذ\.م\.م|ش\.م\.م)\b")
_ISO_CONT = re.compile(r"^[A-Z]{4}\d{7}$")
_AWB = re.compile(r"^\d{3}-?\d{8}$")
_LOCODE = re.compile(r"^[A-Z]{5}$")
_IATA = re.compile(r"^[A-Z]{3}$")
_CUR = re.compile(r"^[A-Z]{3}$")
_NUM = re.compile(r"-?\d[\d.,]*")
_WEIGHT_UNIT = re.compile(r"(?i)\b(KGS?|KILOS?|LBS?|POUNDS?|MT|M/T|TONS?|T)\b")
_INCOTERM = re.compile(r"(?i)\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP|DAT)\b")

_SWIFT: Dict[str, str] = {
    "20": "lc_number", "31C": "lc_date", "31D": "expiry_date", "32B": "lc_amount",
    "43P": "partial_shipment", "43T": "transshipment", "44E": "port_of_loading",
    "44F": "port_of_discharge", "44C": "latest_shipment_date", "48": "presentation_date",
    "50": "applicant", "59": "beneficiary", "45A": "goods_description",
}
_TAG_RE = re.compile(r"(?m)^\s*:(\d{2}[A-Z]?):\s*([^\n]*)")

_TABLE_LABELS = {
    "gross weight": "gross_weight", "g.w.": "gross_weight", "gr. wt": "gross_weight",
    "net weight": "net_weight", "n.w.": "net_weight", "nt. wt": "net_weight",
    "chargeable weight": "chargeable_weight", "quantity": "quantity", "qty": "quantity",
    "unit price": "unit_price", "u/price": "unit_price", "amount": "line_amount",
    "cbm": "cbm", "measurement": "cbm", "hs code": "hs_code", "hs": "hs_code",
    "marks & numbers": "marks_and_numbers", "marks": "marks_and_numbers",
    "no. of packages": "number_of_packages", "packages": "number_of_packages",
    "pkgs": "number_of_packages", "cartons": "number_of_packages", "ctns": "number_of_packages",
}
_HEADER_REMNANT = {"no.", "no", "number", "num.", "ref.", "code", "(s)"}


def normalize_script(text: str) -> str:
    """NFKC + Arabic-Indic/full-width digits + full-width punctuation. Values keep
    their own characters; only comparison/shape reading uses this."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    return s.translate(_DIGITS).replace("：", ":").replace("，", ",").replace("＃", "#")


def _num(value: Any) -> Optional[float]:
    m = _NUM.search(str(value or ""))
    if not m:
        return None
    t = m.group(0).replace(",", "")
    if t.count(".") > 1:
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


def parse_date(value: Any) -> Optional[date]:
    """Calendar-validated; any separator/order; month names in 10+ languages; CJK."""
    t = normalize_script(value).strip()
    if not t:
        return None
    t = re.sub(r"(?i)\b(\d{1,2})(st|nd|rd|th)\b", r"\1", t)
    m = re.fullmatch(r"(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*日?", t)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    else:
        m = re.fullmatch(r"(\d{1,2})[./ -](\d{1,2})[./ -](\d{2,4})", t)
        if m:
            a, b, y = int(m[1]), int(m[2]), int(m[3])
            y = y + 2000 if y < 100 else y
            mo, d = (b, a) if a > 12 else (b, a)
            if b > 12 >= a:
                mo, d = a, b
        else:
            m = re.fullmatch(r"(?i)([A-Za-z]{3,12})\.?,?\s*(\d{1,2})[.,]?\s*(\d{4})", t)
            if m and m[1].lower() in _MONTHS:
                y, mo, d = int(m[3]), _MONTHS[m[1].lower()], int(m[2])
            else:
                m = re.fullmatch(r"(?i)(\d{1,2})[\s./-]*([A-Za-z]{3,12})\.?[\s./-]*(\d{2,4})", t)
                if not m or m[2].lower() not in _MONTHS:
                    return None
                y = int(m[3]); y = y + 2000 if y < 100 else y
                mo, d = _MONTHS[m[2].lower()], int(m[1])
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def valid(family: str, value: Any) -> bool:
    """Family validator — the gate every recovered value must pass."""
    s = str(value or "").strip()
    if not s or len(s) < 2:
        return False
    if family == "date":
        return parse_date(s) is not None
    if family == "money":
        n = _num(s)
        return n is not None and 0 < n < 1e9
    if family in ("weight", "volume"):
        n = _num(s)
        return n is not None and n > 0
    if family == "count":
        return bool(re.fullmatch(r"\d[\d,]*", s))
    if family == "currency":
        return bool(_CUR.fullmatch(s.upper()))
    if family == "hs":
        return 4 <= len(re.sub(r"\D", "", s)) <= 10
    if family == "container":
        return bool(_ISO_CONT.fullmatch(re.sub(r"[^A-Z0-9]", "", s.upper())))
    if family == "awb":
        return bool(_AWB.fullmatch(re.sub(r"\s", "", s)))
    if family == "party":
        return len(s.split()) >= 2 and bool(_SUFFIX.search(s) or s.upper().startswith("TO ORDER"))
    if family == "place":
        u = s.upper()
        return bool(_LOCODE.fullmatch(u) or _IATA.fullmatch(u) or len(s.split()) >= 1) and len(s) >= 3
    if family == "incoterm":
        return bool(_INCOTERM.search(s))
    if family == "unit":
        return bool(_WEIGHT_UNIT.search(s))
    if family in ("code", "seal", "flag", "text", "marks"):
        return len(s) >= 2
    return False


def _rows(text: str) -> List[List[str]]:
    out: List[List[str]] = []
    for line in normalize_script(text).splitlines():
        if "|" not in line:
            continue
        prot = line.replace("\\|", "\x00")
        cells = [c.replace("\x00", "|").strip() for c in prot.split("|")]
        cells = [c for c in cells if c]
        if len(cells) >= 2:
            out.append(cells)
    return out


def _label_key(s: str) -> str:
    s = normalize_script(s).lower()
    s = re.sub(r"[^a-z0-9\u00c0-\u024f\u0400-\u04ff\u3040-\u9fff\u0600-\u06ff ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _match_label(label: str, spec: Dict[str, Any]) -> Tuple[float, str]:
    """exact/alias -> 1.0 ; fuzzy -> score/100 with kind."""
    key = _label_key(label)
    if not key:
        return 0.0, "none"
    for alias in spec.get("aliases", []):
        ak = _label_key(alias)
        if key == ak:
            return 1.0, "exact"
    for alias in spec.get("aliases", []):
        ak = _label_key(alias)
        if ak and (key.startswith(ak + " ") or key == ak):
            return 0.98, "alias"
    if _fuzz is not None:
        best, kind = 0.0, "none"
        for alias in spec.get("aliases", []):
            sc = _fuzz.token_set_ratio(key, _label_key(alias)) / 100.0
            if sc > best:
                best, kind = sc, "fuzzy"
        return best, kind
    return 0.0, "none"


def _vetoed(label: str, value: str, spec: Dict[str, Any]) -> bool:
    blob = _label_key(label + " " + value)
    return any(_label_key(n) and _label_key(n) in blob for n in spec.get("negatives", []))


def recover(fields: Dict[str, Any], text: str, doc_type: str,
            allowed: Optional[set] = None, tables: Optional[Dict[str, Any]] = None
            ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Fill-only recovery. Returns (fields, report). Never raises."""
    report: Dict[str, Any] = {"filled": [], "skipped_valid": 0, "vetoed": 0, "still_missing": []}
    try:
        if not isinstance(fields, dict):
            return fields, report
        src = normalize_script(text or "")
        lines = src.splitlines()
        candidates: Dict[str, List[Tuple[float, str, str, str]]] = {}

        def offer(field: str, score: float, kind: str, value: str, label: str) -> None:
            spec = _VOCAB.get(field)
            if not spec or (allowed is not None and field not in allowed):
                return
            v = str(value or "").strip().strip("#").strip(" :;,.")
            if not v or _vetoed(label, v, spec) or not valid(spec["family"], v):
                report["vetoed"] += 1
                return
            candidates.setdefault(field, []).append((score, kind, v, label))

        # S1 SWIFT tags (language-free)
        for m in _TAG_RE.finditer(src):
            f = _SWIFT.get(m[1].upper())
            if f:
                offer(f, 1.0, "swift", m[2], ":" + m[1] + ":")

        # S2 table geometry (language-free column mapping)
        rows = _rows(src)
        for i, row in enumerate(rows):
            mapped = {}
            for j, cell in enumerate(row):
                ck = _label_key(cell)
                if ck in _TABLE_LABELS:
                    mapped[j] = _TABLE_LABELS[ck]
            if not mapped:
                continue
            for nxt in rows[i + 1:i + 3]:
                if len(nxt) != len(row):
                    continue
                for j, f in mapped.items():
                    offer(f, 0.99, "table", nxt[j], row[j])
                break

        # S3 label -> value (same line, or next non-remnant line)
        for i, line in enumerate(lines):
            if ":" not in line:
                continue
            head, _, tail = line.partition(":")
            for field, spec in _VOCAB.items():
                sc, kind = _match_label(head, spec)
                if sc < 0.90:
                    continue
                val = tail.strip()
                if val:
                    offer(field, sc, kind, val, head)
                else:
                    for nxt in lines[i + 1:i + 4]:
                        v = nxt.strip()
                        if not v or v.lower().rstrip(".") in _HEADER_REMNANT or ":" in v:
                            continue
                        offer(field, sc, kind, v, head)
                        break

        # S4 unambiguous value shapes (only when the field is still empty)
        for m in re.finditer(r"\b[A-Z]{4}\d{7}\b", src):
            offer("container_number", 0.96, "shape", m.group(0), "iso6346")
        for m in re.finditer(r"\b\d{3}-\d{8}\b", src):
            offer("mawb_number", 0.96, "shape", m.group(0), "awb-shape")

        # apply: FILL-ONLY, best score wins, fuzzy capped into review band
        for field, offers in candidates.items():
            cur = fields.get(field)
            if isinstance(cur, dict) and cur.get("value"):
                spec = _VOCAB.get(field, {})
                if valid(spec.get("family", "text"), cur["value"]):
                    report["skipped_valid"] += 1
                    continue
            offers.sort(key=lambda o: -o[0])
            sc, kind, val, label = offers[0]
            if kind == "fuzzy" and (len(offers) > 1 and sc - offers[1][0] < 0.08):
                continue
            conf = 0.97 if kind != "fuzzy" else 0.85
            fields[field] = {"value": val, "confidence": conf,
                             "source": "deterministic:recovery:" + kind,
                             "source_snippet": (label + ": " + val)[:120]}
            report["filled"].append({"field": field, "kind": kind, "score": round(sc, 2)})
            logger.info("[recovery] source=%s confidence=%.2f decision_reason=%s | %s=%s",
                        kind, conf, "fill-only recovery", field, val[:60])

        for field, spec in _VOCAB.items():
            if allowed is not None and field not in allowed:
                continue
            if field not in fields:
                report["still_missing"].append(field)
        if report["still_missing"]:
            logger.info("[recovery] source=audit confidence=0.00 decision_reason=no silent loss | missing=%s",
                        ",".join(report["still_missing"][:12]))
    except Exception as exc:
        logger.warning("[recovery] source=engine confidence=0.00 decision_reason=%s | recovery skipped", exc)
    return fields, report


def _self_test() -> None:
    """Offline: multi-script, multi-language, SWIFT, geometry, fill-only, veto."""
    assert parse_date("10-DEC-2026") == date(2026, 12, 10)
    assert parse_date("２０２６年１２月１０日") == date(2026, 12, 10)
    assert parse_date("١٠/١٢/٢٠٢٦") == date(2026, 12, 10)
    assert parse_date("15.12.2026") == date(2026, 12, 15)
    assert parse_date("31.02.2026") is None
    zh = "商业发票\n发票号码: BTM/EXP/2026/045\n日期: 2026年12月10日\n毛重: 175.00 KGS\n"
    f, r = recover({}, zh, "INVOICE")
    assert f["invoice_number"]["value"] == "BTM/EXP/2026/045", f.get("invoice_number")
    assert f["gross_weight"]["value"].startswith("175"), f.get("gross_weight")
    ar = "فاتورة تجارية\nرقم الفاتورة: INV-77\nالتاريخ: ١٠/١٢/٢٠٢٦\nالوزن الإجمالي: 200.00 KGS\n"
    f2, _ = recover({}, ar, "INVOICE")
    assert f2["invoice_number"]["value"] == "INV-77"
    assert f2["invoice_date"]["value"] == "١٠/١٢/٢٠٢٦" or parse_date(f2["invoice_date"]["value"])
    lc = ":20: DEMO261210001\n:31C: 261210\n:32B: USD 50,000.00\n:43P: NOT ALLOWED\n"
    f3, _ = recover({}, lc, "LETTER_OF_CREDIT")
    assert f3["lc_number"]["value"] == "DEMO261210001"
    assert f3["partial_shipment"]["value"] == "NOT ALLOWED"
    veto = "Exporter Ref: IEC-0394817265\nInvoice No: BTM/EXP/2026/045\n"
    f4, _ = recover({}, veto, "INVOICE")
    assert f4["invoice_number"]["value"] == "BTM/EXP/2026/045"
    keep = {"invoice_number": {"value": "AV-2026-991", "confidence": 0.97}}
    f5, r5 = recover(dict(keep), "Invoice No: OTHER-1\n", "INVOICE")
    assert f5["invoice_number"]["value"] == "AV-2026-991" and r5["skipped_valid"] >= 1
    tb = "| Gross Weight | Chargeable Weight |\n| 175.00 KGS | 200.00 KGS |\n"
    f6, _ = recover({}, tb, "AIR_WAYBILL")
    assert f6["gross_weight"]["value"].startswith("175")
    assert f6["chargeable_weight"]["value"].startswith("200")
    before, _ = recover({}, zh, "INVOICE")
    after, r7 = recover(dict(before), zh, "INVOICE")
    assert all(before[k]["value"] == after[k]["value"] for k in before) and not r7["filled"]
    assert isinstance(recover(None, None, None)[1], dict)
    print("field_recovery self-test OK (multi-script, SWIFT, geometry, fill-only, veto)")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()
