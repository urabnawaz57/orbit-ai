"""FalcTrust — field_recovery.py (Universal Field Recovery Net v2).

Fills fields that ARE present but were missed, on BOTH digital and OCR paths.

G1 FILL-ONLY      : a valid existing value is never modified.
G2 SCOPED VETO    : MASTER negatives minus the field's own identity words,
                    plus that field's CSV negatives + bleed guard.
G3 BLEED SCOPE    : same-line bleed guard applies ONLY to the label path.
                    SWIFT-tag and table/stacked geometry are column-based and
                    therefore exempt (otherwise two-column headers break).
G4 VALUE-TYPE     : every recovered value must pass its family validator.
G5 LANG-FREE      : shape, SWIFT tags, geometry, ISO codes first; fuzzy last.
G6 NO SILENT LOSS : still-missing fields are reported with a reason.
G7 NEVER RAISES.  G8 RULES UNTOUCHED (only adds entries to `fields`).

ROLLBACK: env FALCTRUST_FIELD_RECOVERY=0, or delete this file + its hook.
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
_DOC: Dict[str, Any] = {}
try:
    with open(os.path.join(_HERE, "field_vocabulary.json"), "r", encoding="utf-8") as _fh:
        _DOC = json.load(_fh)
except Exception as _exc:
    logger.warning("[recovery] source=vocab confidence=0.00 decision_reason=%s | unavailable", _exc)
_VOCAB: Dict[str, Any] = _DOC.get("fields", {})
_MASTER: List[str] = _DOC.get("master_negative", [])
_SUFFIXES: List[str] = _DOC.get("company_suffixes", [])

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹０１２３４５６７８９", "012345678901234567890123456789")
_MONTHS: Dict[str, int] = {}
for _i, _grp in enumerate([
    "jan january janeiro janvier januar enero gennaio januari ocak",
    "feb february fevereiro février februar febrero febbraio februari şubat",
    "mar march março mars märz marzo marzo maret mart",
    "apr april abril avril april abril aprile april nisan",
    "may maio mai mai mayo maggio mei mayıs",
    "jun june junho juin juni junio giugno juni haziran",
    "jul july julho juillet juli julio luglio juli temmuz",
    "aug august agosto août august agosto agosto agustus ağustos",
    "sep sept september setembro septembre septiembre settembre september eylül",
    "oct october outubro octobre oktober octubre ottobre oktober ekim",
    "nov november novembro novembre noviembre novembre november kasım",
    "dec december dezembro décembre dezember diciembre dicembre desember aralık",
], 1):
    for _w in _grp.split():
        _MONTHS.setdefault(_w.lower(), _i)

_ESC = sorted((re.escape(s) for s in _SUFFIXES), key=len, reverse=True)
_SUFFIX_RE = re.compile("(?i)(?:" + "|".join(_ESC) + ")") if _ESC else re.compile(r"(?!)")
_CJK_OR_AR = re.compile(r"[\u3040-\u9fff\u0600-\u06ff]")
_ISO_CONT = re.compile(r"^[A-Z]{4}\d{7}$")
_AWB = re.compile(r"^\d{3}-?\d{8}$")
_CUR = re.compile(r"^[A-Z]{3}$")
_NUM = re.compile(r"-?\d[\d.,]*")
_WUNIT = re.compile(r"(?i)\b(KGS?|KILOS?|LBS?|POUNDS?|MT|M/T|TONS?|T)\b")
_INCOTERM = re.compile(r"(?i)\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP|DAT)\b")
_SWIFT = {"20": "lc_number", "31C": "lc_date", "31D": "expiry_date", "32B": "lc_amount",
          "43P": "partial_shipment", "43T": "transshipment", "44E": "port_of_loading",
          "44F": "port_of_discharge", "44C": "latest_shipment_date", "48": "presentation_date",
          "50": "applicant", "59": "beneficiary", "45A": "goods_description"}
_TAG_RE = re.compile(r"(?m)^\s*:(\d{2}[A-Z]?):\s*([^\n]*)")
_TLABELS = {"gross weight": "gross_weight", "g.w.": "gross_weight", "gr. wt": "gross_weight",
            "net weight": "net_weight", "n.w.": "net_weight", "nt. wt": "net_weight",
            "chargeable weight": "chargeable_weight", "quantity": "quantity", "qty": "quantity",
            "unit price": "unit_price", "u/price": "unit_price", "amount": "line_amount",
            "cbm": "cbm", "measurement": "cbm", "hs code": "hs_code", "hs": "hs_code",
            "marks & numbers": "marks_and_numbers", "marks": "marks_and_numbers",
            "no. of packages": "number_of_packages", "packages": "number_of_packages",
            "pkgs": "number_of_packages", "cartons": "number_of_packages", "ctns": "number_of_packages"}
_REMNANT = {"no.", "no", "number", "num.", "ref.", "code", "(s)"}


def normalize_script(text: str) -> str:
    """NFKC + Arabic-Indic/full-width digits + full-width punctuation."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    return s.translate(_DIGITS).replace("：", ":").replace("，", ",").replace("＃", "#")


def _key(s: str) -> str:
    s = normalize_script(s).lower()
    s = re.sub(r"[^a-z0-9\u00c0-\u024f\u0400-\u04ff\u3040-\u9fff\u0600-\u06ff ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def company_key(name: str) -> str:
    """Comparison key only: legal suffix + punctuation removed so
    'ABC Trading PVT LTD' == 'ABC Trading Pvt. Ltd.'. Stored value untouched."""
    return _key(_SUFFIX_RE.sub(" ", normalize_script(name)))


def _identity(field: str) -> set:
    out = set()
    for a in _VOCAB.get(field, {}).get("aliases", []):
        out.update(_key(a).split())
    out.update(_key(field).split())
    return out


def negatives_for(field: str) -> set:
    """MASTER minus this field's own identity words, plus its CSV negatives."""
    spec = _VOCAB.get(field, {})
    own = _identity(field)
    master = {_key(m) for m in _MASTER if _key(m) and _key(m) not in own}
    extra = {_key(n) for n in spec.get("negatives", []) if _key(n)}
    return {m for m in (master | extra) if m}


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
            mo, d = (a, b) if b > 12 >= a else (b, a)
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
    """Family validator; party accepts international suffixes and CJK/Arabic names."""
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
        if s.upper().startswith("TO ORDER") or s.upper().startswith("TO THE ORDER"):
            return True
        if _SUFFIX_RE.search(s):
            return True
        return len(s.split()) >= 2 and bool(_CJK_OR_AR.search(s)) is False and len(s) >= 6
    if family == "org":
        return len(s) >= 3 and not re.fullmatch(r"[\d\W]+", s)
    if family == "place":
        return len(s) >= 3
    if family == "incoterm":
        return bool(_INCOTERM.search(s))
    if family == "unit":
        return bool(_WUNIT.search(s))
    return len(s) >= 2


def _rows(text: str) -> List[List[str]]:
    out: List[List[str]] = []
    for line in text.splitlines():
        if "|" not in line:
            continue
        prot = line.replace("\\|", "\x00")
        cells = [c.replace("\x00", "|").strip() for c in prot.split("|")]
        cells = [c for c in cells if c]
        if len(cells) >= 2:
            out.append(cells)
    return out


def _match(label: str, spec: Dict[str, Any]) -> Tuple[float, str, str]:
    """(score, kind, matched_alias). exact > alias-prefix > fuzzy."""
    k = _key(label)
    if not k:
        return 0.0, "none", ""
    best = (0.0, "none", "")
    for a in spec.get("aliases", []):
        ak = _key(a)
        if not ak:
            continue
        if k == ak:
            return 1.0, "exact", a
        if k.startswith(ak + " ") and 0.98 > best[0]:
            best = (0.98, "alias", a)
    if best[0] == 0.0 and _fuzz is not None:
        for a in spec.get("aliases", []):
            sc = _fuzz.token_set_ratio(k, _key(a)) / 100.0
            if sc > best[0]:
                best = (sc, "fuzzy", a)
    return best


def _alias_tail(label: str, alias: str) -> str:
    """Line remainder AFTER the matched alias — this is what the bleed guard scans."""
    k, ak = _key(label), _key(alias)
    if ak and k.startswith(ak):
        return k[len(ak):].strip()
    return k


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
        offers: Dict[str, List[Tuple[float, str, str, str]]] = {}

        def offer(field: str, score: float, kind: str, value: str, tail: str, bleed: bool) -> None:
            spec = _VOCAB.get(field)
            if not spec or (allowed is not None and field not in allowed):
                return
            v = str(value or "").strip().strip("#").strip(" :;,.")
            if not v or not valid(spec["family"], v):
                return
            negs = negatives_for(field)
            hay = _key(tail) + " " + _key(v)
            if any(n and n in hay for n in {_key(x) for x in spec.get("negatives", [])}):
                report["vetoed"] += 1
                return
            if bleed and any(n in _key(tail) for n in negs):
                report["vetoed"] += 1
                return
            offers.setdefault(field, []).append((score, kind, v, tail))

        for m in _TAG_RE.finditer(src):
            f = _SWIFT.get(m[1].upper())
            if f:
                offer(f, 1.0, "swift", m[2], "", False)

        rows = _rows(src)
        for i, row in enumerate(rows):
            mapped = {j: _TLABELS[_key(c)] for j, c in enumerate(row) if _key(c) in _TLABELS}
            if not mapped:
                continue
            for nxt in rows[i + 1:i + 3]:
                if len(nxt) != len(row):
                    continue
                for j, f in mapped.items():
                    offer(f, 0.99, "table", nxt[j], "", False)
                break

        for i, line in enumerate(lines):
            segs = [s.strip() for s in re.findall(r"([^:]+):", line)]
            tail_after = line[line.rfind(":") + 1:].strip() if ":" in line else ""
            if len(segs) >= 2 and not tail_after:
                vals = [x.strip() for x in lines[i + 1:i + 5] if x.strip() and ":" not in x]
                slots: List[List[str]] = []
                for seg in segs:
                    cur: List[str] = []
                    for comp in re.split(r"\s*(?:&|and)\s*", seg):
                        bf, bs = "", 0.0
                        for f, sp in _VOCAB.items():
                            sc, _, _ = _match(comp, sp)
                            if sc > bs:
                                bf, bs = f, sc
                        cur.append(bf if bs >= 0.90 else "")
                    slots.append(cur)
                for v in vals:
                    toks = re.split(r"\s{2,}", v)
                    if len(toks) < len(segs):
                        toks = v.split()
                    if len(toks) == len(segs):
                        for k2, cur in enumerate(slots):
                            if cur and cur[0]:
                                offer(cur[0], 0.99, "stacked", toks[k2], "", False)
                    elif parse_date(v):
                        for cur in slots:
                            for f in cur:
                                if f.endswith("_date") and f not in offers:
                                    offer(f, 0.98, "stacked", v, "", False)
                continue
            if ":" not in line:
                continue
            head, _, val = line.partition(":")
            for field, spec in _VOCAB.items():
                sc, kind, alias = _match(head, spec)
                if sc < 0.90:
                    continue
                tail = _alias_tail(head, alias)
                if val.strip():
                    offer(field, sc, kind, val, tail, True)
                else:
                    for nxt in lines[i + 1:i + 4]:
                        v = nxt.strip()
                        if not v or v.lower().rstrip(".") in _REMNANT or ":" in v:
                            continue
                        offer(field, sc, kind, v, tail, True)
                        break

        for m in re.finditer(r"\b[A-Z]{4}\d{7}\b", src):
            offer("container_number", 0.96, "shape", m.group(0), "", False)
        for m in re.finditer(r"\b\d{3}-\d{8}\b", src):
            offer("mawb_number", 0.96, "shape", m.group(0), "", False)

        for field, lst in offers.items():
            cur = fields.get(field)
            spec = _VOCAB.get(field, {})
            if isinstance(cur, dict) and cur.get("value") and valid(spec.get("family", "text"), cur["value"]):
                report["skipped_valid"] += 1
                continue
            lst.sort(key=lambda o: -o[0])
            sc, kind, val, _ = lst[0]
            if kind == "fuzzy" and len(lst) > 1 and sc - lst[1][0] < 0.08:
                continue
            conf = 0.85 if kind == "fuzzy" else 0.97
            fields[field] = {"value": val, "confidence": conf,
                             "source": "deterministic:recovery:" + kind,
                             "source_snippet": val[:120]}
            report["filled"].append({"field": field, "kind": kind, "score": round(sc, 2)})
            logger.info("[recovery] source=%s confidence=%.2f decision_reason=%s | %s=%s",
                        kind, conf, "fill-only recovery", field, val[:60])

        report["still_missing"] = [f for f in _VOCAB
                                   if (allowed is None or f in allowed) and f not in fields]
        if report["still_missing"]:
            logger.info("[recovery] source=audit confidence=0.00 decision_reason=no silent loss | missing=%d",
                        len(report["still_missing"]))
    except Exception as exc:
        logger.warning("[recovery] source=engine confidence=0.00 decision_reason=%s | skipped", exc)
    return fields, report


def _self_test() -> None:
    """MASTER scoped, bleed guard, geometry exemption, CJK party, fill-only."""
    assert "container" not in negatives_for("container_number")
    assert "seal" not in negatives_for("seal_number")
    assert "gross" not in negatives_for("gross_weight")
    assert "total" not in negatives_for("total_amount")
    assert "exporter ref" in negatives_for("invoice_number")
    assert "ref" not in negatives_for("invoice_number")
    assert "ref" in negatives_for("seller_name")
    f, _ = recover({}, "Reference No: INV-1\n", "INVOICE")
    assert f["invoice_number"]["value"] == "INV-1", f.get("invoice_number")
    f2, r2 = recover({}, "Invoice No: Exporter Ref: IEC-0394817265\n", "INVOICE")
    assert "invoice_number" not in f2 and r2["vetoed"] >= 1
    f3, _ = recover({}, "Invoice No. & Date: Exporter Ref:\nBTM/EXP/2026/045 IEC-0394817265\n10-DEC-2026\n", "INVOICE")
    assert f3["invoice_number"]["value"] == "BTM/EXP/2026/045", f3.get("invoice_number")
    assert f3["invoice_date"]["value"] == "10-DEC-2026"
    f4, _ = recover({}, "Total Amount: Unit Price 500.00\nGrand Total: USD 25,000.00\n", "INVOICE")
    assert f4["total_amount"]["value"].startswith("USD 25,000") or "25,000" in f4["total_amount"]["value"]
    assert company_key("ABC Trading PVT LTD") == company_key("ABC Trading Pvt. Ltd.")
    assert valid("party", "上海阀门有限公司") and valid("party", "شركة الخليج ذ.م.م")
    assert valid("party", "Cong Ty TNHH ABC")
    zh = "商业发票\n发票号码: BTM/EXP/2026/045\n日期: 2026年12月10日\n毛重: 175.00 KGS\n"
    fz, _ = recover({}, zh, "INVOICE")
    assert fz["invoice_number"]["value"] == "BTM/EXP/2026/045"
    ar = "فاتورة\nرقم الفاتورة: INV-77\nالتاريخ: ١٠/١٢/٢٠٢٦\n"
    fa, _ = recover({}, ar, "INVOICE")
    assert fa["invoice_number"]["value"] == "INV-77"
    lc = ":20: DEMO261210001\n:32B: USD 50,000.00\n:43P: NOT ALLOWED\n"
    fl, _ = recover({}, lc, "LETTER_OF_CREDIT")
    assert fl["lc_number"]["value"] == "DEMO261210001" and fl["partial_shipment"]["value"] == "NOT ALLOWED"
    tb = "| Gross Weight | Chargeable Weight |\n| 175.00 KGS | 200.00 KGS |\n"
    ft, _ = recover({}, tb, "AIR_WAYBILL")
    assert ft["gross_weight"]["value"].startswith("175") and ft["chargeable_weight"]["value"].startswith("200")
    keep = {"invoice_number": {"value": "AV-2026-991", "confidence": 0.97}}
    fk, rk = recover(dict(keep), "Invoice No: OTHER-1\n", "INVOICE")
    assert fk["invoice_number"]["value"] == "AV-2026-991" and rk["skipped_valid"] >= 1
    b1, _ = recover({}, zh, "INVOICE")
    b2, r = recover(dict(b1), zh, "INVOICE")
    assert not r["filled"] and all(b1[k]["value"] == b2[k]["value"] for k in b1)
    assert isinstance(recover(None, None, None)[1], dict)
    print("field_recovery v2 self-test OK (scoped MASTER, bleed, geometry, CJK, fill-only)")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _self_test()
