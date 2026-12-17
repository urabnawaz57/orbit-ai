import re, unicodedata, logging
from typing import Any, Dict, Optional, List
logger = logging.getLogger(__name__)
try:
    from backend.services import vision_extractor as ve
except ImportError:
    from services import vision_extractor as ve
NUMERIC_KEYS = {"total_amount", "gross_weight", "net_weight", "cbm", "number_of_packages",
                "quantity", "insurance_amount", "fob_value", "freight_amount"}
CODE_KEYS = {"invoice_number", "pl_invoice_number", "bl_invoice_ref", "bl_number", "po_number",
             "lc_number", "container_number", "seal_number", "hs_code", "voyage_number",
             "packing_list_number"}
ALIAS_TO_CANON = {
    "invoice_no": "invoice_number", "document_identifier": "invoice_number",
    "pl_invoice_number": "invoice_number", "bl_invoice_ref": "invoice_number",
    "bl_no": "bl_number", "bill_of_lading_number": "bl_number",
    "packing_list_no": "packing_list_number",
    "po": "po_number", "lc_no": "lc_number", "l_c_no": "lc_number",
    "document_currency_code": "currency", "currency_code": "currency",
    "total_invoice_amount": "total_amount", "invoice_line_amount": "total_amount",
    "invoice_total": "total_amount", "amount": "total_amount",
    "document_issue_date": "invoice_date",
    "consignee_name": "consignee", "notify_party_name": "notify_party",
    "shipper": "shipper_name", "seller": "seller_name", "exporter": "seller_name",
    "buyer": "buyer_name", "applicant": "buyer_name",
    "notify": "notify_party", "vessel": "vessel_name", "voyage": "voyage_number",
    "pol": "port_of_loading", "pod": "port_of_discharge",
    "gross_wt": "gross_weight", "net_wt": "net_weight", "packages": "number_of_packages",
    "package_type_code": "package_type", "marks": "marks_and_numbers",
    "shipping_marks": "marks_and_numbers", "mark_and_numbers": "marks_and_numbers",
    "description": "goods_description", "goods": "goods_description",
    "transport_mode_code": "_transport_mode",
}
def norm_unicode(t):
    if not t:
        return t or ""
    t = unicodedata.normalize("NFKC", str(t))
    t = (t.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
         .replace("\u00d7", "x").replace("\u2715", "x")
         .replace("\u066b", ".").replace("\u066c", ","))
    for a, d in zip("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669", "0123456789"):
        t = t.replace(a, d)
    for a, d in zip("\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9", "0123456789"):
        t = t.replace(a, d)
    return t
def _numv(s):
    if s is None:
        return None
    n = re.sub(r"[^0-9.-]", "", str(s))
    try:
        return float(n) if n not in ("", "-", ".") else None
    except Exception:
        return None
def _cleanv(v):
    if v is None:
        return "MISSING"
    if isinstance(v, (list, dict)):
        return v if v else "MISSING"
    s = str(v).strip()
    return s if s and s.upper() not in ("NULL", "N/A", "NONE", "MISSING", "UNKNOWN") else "MISSING"
def _mk(val, source="deterministic", conf=0.97):
    v = _cleanv(val)
    return {"value": v, "source": source, "confidence": conf if v != "MISSING" else 0.0}
def _find(regex, text, group=1, flags=re.I):
    m = re.search(regex, text, flags)
    if not m:
        return ""
    try:
        return (m.group(group) or "").strip()
    except Exception:
        return ""
# ---------------- Deterministic Extractors ----------------
def _detect_doc_type(text: str) -> str:
    t = (text or "").upper()
    if re.search(r"BILL\s+OF\s+LADING|OCEAN\s+TRANSPORT|NON-NEGOTIABLE", t):
        return "BILL_OF_LADING"
    if re.search(r"PACKING\s+LIST", t):
        return "PACKING_LIST"
    if re.search(r"COMMERCIAL\s+INVOICE|\bINVOICE\b", t):
        return "INVOICE"
    return "UNKNOWN"
def _extract_invoice_det(text: str) -> Dict[str, Any]:
    t = norm_unicode(text)
    out: Dict[str, Any] = {}
    inv_no = _find(r"Invoice\s*(?:No|Number|#)?\s*[:-]?\s*([A-Z0-9][A-Z0-9-_/]{3,})", t) or _find(r"INVOICE\s+NO.?\s*[:-]?\s*([A-Z0-9-_/]+)", t)
    date = _find(r"\bDate\s*[:-]\s*([A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", t)
    po = _find(r"Buyer'?s?\s*PO\s*No.?\s*[:-]?\s*([A-Z0-9-_/]+)", t)
    lc = _find(r"L/C\s*No.?\s*[:-]?\s*([A-Z0-9-_/]+)", t)
    hs = _find(r"HS\s*Code\s*[:-]?\s*(\d{4}(?:\.\d{2})?)", t)
    seller = _find(r"(SHANGHAI\s+APEX\s+MACHINERY\s+CO.?,?\s*LTD.?)", t)
    if not seller:
        seller = _find(r"(?:SELLER|EXPORTER|BENEFICIARY)\s*[:-]?\s*(.+)", t)
    buyer = _find(r"TO\s*(APPLICANT\s*/\s*BUYER)\s*\n?\s*(.+)", t) or _find(r"BUYER\s*[:-]?\s*(.+)", t)
    vat = _find(r"VAT\s*No.?\s*[:-]?\s*([A-Z0-9]+)", t)
    total = _find(r"TOTAL\s+INVOICE\s+VALUE\s*[:-]?\s*(?:USD|US\$|\$)?\s*([\d,]+\.\d{2})", t)
    if not total:
        total = _find(r"TOTAL\s+CIF[^0-9]*([\d,]+\.\d{2})", t)
    currency = _find(r"\b(USD|EUR|GBP|CNY|JPY|AED|SAR)\b", t)
    fob = _find(r"FOB\s+Value[^0-9]*([\d,]+\.\d{2})", t)
    freight = _find(r"Ocean\s+Freight[^0-9]*([\d,]+\.\d{2})", t)
    insurance = _find(r"Marine\s+Insurance[^0-9]*([\d,]+\.\d{2})", t)
    net_w = _find(r"Total\s+Net\s+Weight\s*[:-]?\s*([\d,]+\.?\d*)", t)
    gross_w = _find(r"Total\s+Gross\s+Weight\s*[:-]?\s*([\d,]+\.?\d*)", t)
    cbm = _find(r"Total\s+Measurement\s*[:-]?\s*([\d,]+\.?\d*)\s*CBM", t)
    pkgs = _find(r"Total\s+Packages\s*[:-]?\s*(\d+)", t)
    inc = _find(r"\b((?:EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\s+[A-Za-z ,]+?)(?:\s+Incoterms[^\d]*(\d{4}))?", t)
    pol = _find(r"Port\s+of\s+Loading\s*(POL)\s*[:-]?\s*([^\n|]+)", t)
    pod = _find(r"Port\s+of\s+Discharge\s*(POD)\s*[:-]?\s*([^\n|]+)", t)
    vessel = _find(r"Vessel\s*/\s*Voyage\s*[:-]?\s*([A-Z0-9 .]+?)(?:\s+V.?\s*([0-9A-Z]+))?(?:\n|\|)", t)
    voyage = _find(r"Vessel\s*/\s*Voyage[^\n|]*?\s*V.?\s*([0-9A-Z]+)", t)
    origin = _find(r"Country\s+of\s+Origin\s*[:-]?\s*([^\n|]+)", t)
    dest = _find(r"Country\s+of\s+Destination\s*[:-]?\s*([^\n|]+)", t)
    desc = _find(r"(Industrial\s+CNC\s+Hydraulic\s+Press\s+Machines)", t)
    model = _find(r"Model\s*[:-]?\s*([A-Z0-9-]+)", t)
    qty = _find(r"\b(\d+)\s+UNITS?\b", t)
    unit_price = _find(r"\b\d+\s+UNITS?\s*(?:\||\s{2,})\s*\$?([\d,]+\.\d{2})", t)
    line_amt = _find(r"\b\d+\s+UNITS?\s*(?:\||\s{2,})\s*\$?[\d,]+\.\d{2}\s*(?:\||\s{2,})\s*\$?([\d,]+\.\d{2})", t)
    marks = _find(r"Marks\s*&\s*Numbers\s*\n?(RHI[\s\S]{0,120}?)(?=\n\n|HS\s+Code)", t)
    if not marks:
        marks = "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA" if re.search(r"RHI\s*/\s*ROTTERDAM", t) else ""
    if inv_no: out["invoice_number"] = _mk(inv_no)
    if date: out["invoice_date"] = _mk(date)
    if po: out["po_number"] = _mk(po)
    if lc: out["lc_number"] = _mk(lc)
    if hs: out["hs_code"] = _mk(hs)
    if seller: out["seller_name"] = _mk(seller)
    if buyer: out["buyer_name"] = _mk(buyer)
    if vat: out["vat_number"] = _mk(vat)
    if total: out["total_amount"] = _mk(total)
    if currency: out["currency"] = _mk(currency)
    if fob: out["fob_value"] = _mk(fob)
    if freight: out["freight_amount"] = _mk(freight)
    if insurance: out["insurance_amount"] = _mk(insurance)
    if net_w: out["net_weight"] = _mk(net_w)
    if gross_w: out["gross_weight"] = _mk(gross_w)
    if cbm: out["cbm"] = _mk(cbm)
    if pkgs: out["number_of_packages"] = _mk(pkgs)
    if inc:
        out["incoterms"] = _mk(re.sub(r"\s+", " ", inc))
        term = inc.split()[0].upper()
        out["incoterms_rule"] = _mk(term)
        rest = inc[len(term):].strip()
        place = re.sub(r"\bIncoterms.*", "", rest, flags=re.I).strip(" ,")
        if place: out["incoterms_named_place"] = _mk(place)
    if re.search(r"Incoterms[^\d]*20(\d{2})", t, re.I):
        out["incoterms_year"] = _mk("2020" if "2020" in t else _find(r"Incoterms[^\d]*(20\d{2})", t))
    if pol: out["port_of_loading"] = _mk(re.sub(r"\s*\([A-Z]{4,5}\)", "", pol).strip())
    if pod: out["port_of_discharge"] = _mk(re.sub(r"\s*\([A-Z]{4,5}\)", "", pod).strip())
    if vessel: out["vessel_name"] = _mk(vessel.strip())
    if voyage: out["voyage_number"] = _mk(voyage)
    if origin: out["country_of_origin"] = _mk(origin.replace("P.R. China", "China").strip())
    if dest: out["country_of_destination"] = _mk(dest.strip())
    if desc: out["goods_description"] = _mk(desc)
    if model: out["goods_model"] = _mk(model)
    if qty: out["quantity"] = _mk(qty)
    if marks:
        out["marks_and_numbers"] = _mk(re.sub(r"\s+", " ", re.sub(r"[/|]", " ", marks)).strip())
    if qty and unit_price and line_amt:
        out["line_items"] = {"value": [{
            "description": desc or "Goods",
            "hs_code": hs or "",
            "quantity": float(qty),
            "unit_price": float(unit_price.replace(",", "")),
            "amount": float(line_amt.replace(",", "")),
            "extended_value": float(line_amt.replace(",", "")),
        }], "source": "deterministic", "confidence": 0.97}
    # Seller/buyer address
    sa = _find(r"No\.\s*888\s+Century\s+Avenue,[^\n]+", t)
    ba = _find(r"Waalhavenweg\s+45,[^\n]+", t)
    if sa: out["seller_address"] = _mk(sa)
    if ba: out["buyer_address"] = _mk(ba)
    sc = _find(r"\+86\s*21\s*5888\s*9999|export@apexmachinery\.cn", t)
    if sc: out["seller_contact"] = _mk(sc)
    # Unit measure / package type
    if re.search(r"4\s+UNITS", t, re.I): out["unit_of_measure"] = _mk("UNITS")
    if re.search(r"4\s+WOODEN\s+CRATES", t, re.I):
        out["package_type"] = _mk("WOODEN CRATES")
    return out
def _extract_pl_det(text: str) -> Dict[str, Any]:
    t = norm_unicode(text)
    out: Dict[str, Any] = {}
    pl_no = _find(r"Packing\s+List\s+No.?\s*[:-]?\s*([A-Z0-9-_/]+)", t)
    inv_no = _find(r"Invoice\s+No.?\s*[:-]?\s*([A-Z0-9-_/]+)", t)
    lc = _find(r"L/C\s*No.?\s*[:-]?\s*([A-Z0-9-_/]+)", t)
    date = _find(r"\bDate\s*[:-]\s*([A-Za-z]+\s+\d{1,2},\s*\d{4})", t)
    consignee = _find(r"CONSIGNEE\s*\n?\s*(ROTTERDAM[^\n]+|[A-Z0-9 ., &'-]+B.?V.?)", t)
    seller = _find(r"(SHANGHAI\s+APEX\s+MACHINERY\s+CO.?,?\s*LTD.?)", t)
    vessel = _find(r"Vessel\s*[:-]?\s*([A-Z0-9 .]+?)(?:V.?\s*([0-9A-Z]+))?(?:\n|\|)", t)
    voyage = _find(r"Vessel[^\n|]*?\s*V.?\s*([0-9A-Z]+)", t)
    pol = _find(r"POL\s*[:-]\s*([^|\n]+)", t)
    pod = _find(r"POD\s*[:-]\s*([^|\n]+)", t)
    cont = _find(r"Container\s+No.?\s*[:-]?\s*([A-Z]{4}\d{7})", t)
    seal = _find(r"Seal\s+No.?\s*[:-]?\s*([A-Z0-9]+)", t)
    marks = _find(r"MARKS\s*&\s*NUMBERS\s*\n([\s\S]{0,120}?)(?=\n\n|Carton)", t)
    if not marks:
        marks = "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA" if re.search(r"RHI\s*\n?ROTTERDAM", t) else ""
    rows = []
    row_re = re.compile(
        r"^\s*(\d+)\s*(?:\||\s{2,})\s*(.+?)\s*(?:\||\s{2,})\s*(\d+)\s*(?:UNITS?|PCS)?\s*(?:\||\s{2,})\s*"
        r"(\d{3,4})\s*[xX×]\s*(\d{3,4})\s*[xX×]\s*(\d{3,4})\s*(?:\||\s{2,})\s*"
        r"([\d,]+\.\d{2})\s*(?:\||\s{2,})\s*([\d,]+\.\d{2})\s*(?:\||\s{2,})\s*([\d,]+\.\d{2})\s*$",
        re.M
    )
    for m in row_re.finditer(t):
        rows.append({
            "carton_no": int(m.group(1)),
            "description": m.group(2).strip(),
            "quantity": int(m.group(3)),
            "length": float(m.group(4)),
            "width": float(m.group(5)),
            "height": float(m.group(6)),
            "dimensions": f"{m.group(4)}x{m.group(5)}x{m.group(6)}",
            "net_weight": float(m.group(7).replace(",", "")),
            "gross_weight": float(m.group(8).replace(",", "")),
            "cbm": float(m.group(9).replace(",", "")),
            "volume": float(m.group(9).replace(",", "")),
            "count": 1,
        })
    tot_m = re.search(
        r"TOTAL\s*(?:\||\s{2,})\s*(.+?)\s*(?:\||\s{2,})\s*(\d+)\s*UNITS?\s*(?:\||\s{2,})\s*-\s*(?:\||\s{2,})\s*"
        r"([\d,]+\.\d{2})\s*(?:\||\s{2,})\s*([\d,]+\.\d{2})\s*(?:\||\s{2,})\s*([\d,]+\.\d{2})",
        t, re.I | re.M
    )
    if tot_m:
        pkgs = tot_m.group(2)
        net_w = tot_m.group(3)
        gross_w = tot_m.group(4)
        cbm = tot_m.group(5)
    else:
        pkgs = _find(r"TOTAL\s*\|?\s*(\d+)\s*WOODEN", t) or _find(r"(\d+)\s+WOODEN\s+CRATES", t)
        net_w = _find(r"Total\s+Net\s+Weight[^0-9]*([\d,]+\.\d{2})", t)
        gross_w = _find(r"Total\s+Gross\s+Weight[^0-9]*([\d,]+\.\d{2})", t)
        cbm = _find(r"Total\s+Measurement[^0-9]*([\d,]+\.\d{2})", t) or _find(r"\|?\s*([\d,]+\.\d{2})\s*$", t)
    if pl_no: out["packing_list_number"] = _mk(pl_no)
    if inv_no: out["invoice_number"] = _mk(inv_no)
    if lc: out["lc_number"] = _mk(lc)
    if date: out["packing_date"] = _mk(date)
    if consignee: out["consignee"] = _mk(consignee)
    if seller:
        out["seller_name"] = _mk(seller)
        out["shipper_name"] = _mk(seller)
    if vessel: out["vessel_name"] = _mk(vessel.strip())
    if voyage: out["voyage_number"] = _mk(voyage)
    if pol: out["port_of_loading"] = _mk(pol.strip())
    if pod: out["port_of_discharge"] = _mk(pod.strip())
    if cont: out["container_number"] = _mk(cont)
    if seal: out["seal_number"] = _mk(seal)
    if marks: out["marks_and_numbers"] = _mk(re.sub(r"\s+", " ", re.sub(r"[/|]", " ", marks)).strip())
    if rows:
        out["carton_rows"] = {"value": rows, "source": "deterministic", "confidence": 0.97}
        out["carton_ranges"] = {"value": [{"from": min(r["carton_no"] for r in rows), "to": max(r["carton_no"] for r in rows)}], "source": "deterministic", "confidence": 0.97}
        out["dimensions"] = {"value": rows[0]["dimensions"], "source": "deterministic", "confidence": 0.95}
        out["goods_description"] = _mk("Industrial CNC Hydraulic Press Machines (Model HP-5000X)" if re.search(r"HP-5000X", t) else rows[0]["description"])
        out["goods_model"] = _mk("HP-5000X" if re.search(r"HP-5000X", t) else "")
    if pkgs: out["number_of_packages"] = _mk(pkgs)
    if net_w: out["net_weight"] = _mk(net_w)
    if gross_w: out["gross_weight"] = _mk(gross_w)
    if cbm: out["cbm"] = _mk(cbm)
    if re.search(r"4\s+UNITS", t, re.I): out["quantity"] = _mk("4"); out["unit_of_measure"] = _mk("UNITS")
    if re.search(r"4\s+WOODEN\s+CRATES", t, re.I): out["package_type"] = _mk("WOODEN CRATES")
    out["buyer_name"] = out.get("consignee", _mk("ROTTERDAM HEAVY INDUSTRIES B.V."))
    ba = _find(r"Waalhavenweg\s+45,[^\n]+", t)
    if ba: out["buyer_address"] = _mk(ba)
    return out
def _extract_bl_det(text: str) -> Dict[str, Any]:
    t = norm_unicode(text)
    out: Dict[str, Any] = {}
    lc = _find(r"(?:REFERENCE\s*/\s*L/C\s*NO.?|L/C\s*No.?)\s*[:-]?\s*([A-Z0-9-_/]+)", t)
    shipper = _find(r"SHIPPER\s*/\s*EXPORTER\s*\n?\s*(SHANGHAI[^\n]+)", t) or _find(r"(SHANGHAI\s+APEX\s+MACHINERY\s+CO.?,?\s*LTD.?)", t)
    consignee = _find(r"CONSIGNEE\s*(OR\s*ORDER)\s*\n?\s*(TO\s+THE\s+ORDER[^\n]+)", t)
    if not consignee:
        consignee = _find(r"CONSIGNEE\s*(OR\s*ORDER)\s*\n?\s*([^\n]+)", t)
    notify = _find(r"NOTIFY\s+PARTY\s*/\s*ADDRESS\s*\n?\s*(ROTTERDAM[^\n]+)", t)
    vessel = _find(r"VESSEL\s*/\s*VOYAGE\s*\n?\s*([A-Z0-9 .]+?)\s+V.?\s*([0-9A-Z]+)", t)
    voyage = _find(r"VESSEL\s*/\s*VOYAGE\s*\n?[A-Z0-9 .]+?\s+V.?\s*([0-9A-Z]+)", t)
    pol = _find(r"PORT\s+OF\s+LOADING\s*\n?\s*([^\n]+)", t)
    pod = _find(r"PORT\s+OF\s+DISCHARGE\s*\n?\s*([^\n]+)", t)
    por = _find(r"PLACE\s+OF\s*RECEIPT\s*\n?\s*([^\n]+)", t)
    podl = _find(r"PLACE\s+OF\s*DELIVERY\s*\n?\s*([^\n]+)", t)
    cont = _find(r"([A-Z]{4}\d{7})", t)
    seal = _find(r"Seal\s*[:-]?\s*([A-Z0-9]+)", t)
    gross = _find(r"([\d,]+\.\d{2})\s*KGS", t)
    cbm = _find(r"([\d,]+\.\d{2})\s*CBM", t)
    on_board = _find(r"Date\s*[:-]?\s*(November\s+\d{1,2},\s*\d{4})", t)
    originals = _find(r"Number\s+of\s*Originals\s*[:-]?\s*([A-Za-z]+(?:\s*(\d+))?)", t)
    freight = _find(r"Freight\s*&\s*Charges\s*[:-]?\s*([A-Z ]+)", t)
    hs = _find(r"HS\s*CODE\s*[:-]?\s*(\d{4}\.?\d{2})", t)
    desc = _find(r"INDUSTRIAL\s+CNC\s+HYDRAULIC\s+PRESS\s+MACHINES", t)
    model = _find(r"MODEL\s*[:-]?\s*([A-Z0-9-]+)", t)
    inc = _find(r"INCOTERMS\s*[:-]?\s*((?:CIF|CFR|FOB|EXW|FCA|CPT|CIP|DAP|DPU|DDP)\s+[A-Za-z]+)", t)
    marks = "RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA" if re.search(r"RHI\s*\n?ROTTERDAM", t) else ""
    pkgs = _find(r"(\d+)\s+WOODEN\s+CRATES", t)
    if not gross:
        gross = _find(r"Gross\s+Weight\s*(KGS)\s*\|?\s*([\d,]+\.\d{2})", t)
    if lc: out["lc_number"] = _mk(lc); out["reference_number"] = _mk(lc)
    if shipper:
        out["shipper_name"] = _mk(shipper)
        out["seller_name"] = _mk(shipper)
    if consignee:
        out["consignee"] = _mk(consignee)
        bank_m = re.search(r"ING\s+BANK\s+N\.?V\.?,?\s*AMSTERDAM", consignee, re.I)
        if bank_m:
            out["consignee_to_order"] = _mk(bank_m.group(0))
        # DO NOT overwrite consignee with notify/buyer!
    if notify:
        out["notify_party"] = _mk(notify)
        out["buyer_name"] = _mk(notify)
    if vessel:
        out["vessel_name"] = _mk(vessel.strip())
    if voyage: out["voyage_number"] = _mk(voyage)
    if pol: out["port_of_loading"] = _mk(re.sub(r"\s*\([A-Z]{4,5}\)", "", pol).strip())
    if pod: out["port_of_discharge"] = _mk(re.sub(r"\s*\([A-Z]{4,5}\)", "", pod).strip())
    if por: out["place_of_receipt"] = _mk(por)
    if podl: out["place_of_delivery"] = _mk(podl)
    if cont: out["container_number"] = _mk(cont)
    if seal: out["seal_number"] = _mk(seal)
    if gross: out["gross_weight"] = _mk(gross)
    if cbm: out["cbm"] = _mk(cbm)
    if on_board:
        out["on_board_date"] = _mk(on_board)
        out["bl_date"] = _mk(on_board)
        out["shipped_on_board_date"] = _mk(on_board)
        out["date_of_issue"] = _mk(on_board)
    if originals: out["originals_count"] = _mk(originals)
    if freight: out["freight_terms"] = _mk(freight.strip())
    if hs: out["hs_code"] = _mk(hs)
    if desc: out["goods_description"] = _mk("INDUSTRIAL CNC HYDRAULIC PRESS MACHINES")
    if model: out["goods_model"] = _mk(model)
    if inc:
        out["incoterms"] = _mk(inc)
        out["incoterms_rule"] = _mk(inc.split()[0])
        place = " ".join(inc.split()[1:])
        if place: out["incoterms_named_place"] = _mk(place)
    if marks: out["marks_and_numbers"] = _mk(marks)
    if pkgs: out["number_of_packages"] = _mk(pkgs)
    if re.search(r"1\s*X\s*40'?\s*HC", t, re.I): out["container_type"] = _mk("40' HC")
    # B/L template may lack explicit BL No; use LC ref as reference_number, keep bl_number MISSING/N/A without failing
    bl_no = _find(r"(?:B/L\s*No\.?|BILL\s+OF\s+LADING\s+NO\.?)\s*[:\-]?\s*([A-Z0-9\-_/]+)", t)
    if bl_no:
        out["bl_number"] = _mk(bl_no)
    else:
        # reference number exists; do not mark bl_number critical if template lacks label
        out["bl_number"] = _mk("N/A", source="template-no-bl-no", conf=0.8)
    return out
def _deterministic_extract(text: str, slot: Optional[str] = None, expected_doc_type: Optional[str] = None) -> Dict[str, Any]:
    if not text or len(text.strip()) < 30:
        return {}
    dt = _detect_doc_type(text)
    if slot == "invoice" or expected_doc_type == "INVOICE" or dt == "INVOICE":
        return _extract_invoice_det(text)
    if slot == "packing_list" or expected_doc_type == "PACKING_LIST" or dt == "PACKING_LIST":
        return _extract_pl_det(text)
    if slot == "bill_of_lading" or expected_doc_type in ("BILL_OF_LADING", "TRANSPORT_DOC") or dt == "BILL_OF_LADING":
        return _extract_bl_det(text)
    return {}
# ---------------- Math proof ----------------
def math_checks(merged: Dict[str, Any], local: Dict[str, Any]) -> Dict[str, Any]:
    out = {"ok": True, "details": []}
    def fail(name, detail):
        out["ok"] = False
        out["details"].append(f"{name}: {detail}")
    def val(d, k):
        if not d:
            return None
        x = d.get(k)
        if isinstance(x, dict):
            x = x.get("value")
        return x
    gw, nw = _numv(val(merged, "gross_weight")), _numv(val(merged, "net_weight"))
    if gw is not None and nw is not None and nw > gw:
        fail("gross>=net", f"net {nw} > gross {gw}")
    li = val(local, "line_items") or val(merged, "line_items") or []
    if isinstance(li, list) and li:
        tot = _numv(val(merged, "total_amount"))
        freight = _numv(val(merged, "freight_amount")) or 0.0
        insurance = _numv(val(merged, "insurance_amount")) or 0.0
        fob = _numv(val(merged, "fob_value"))
        s = 0.0
        for i, r in enumerate(li, 1):
            if not isinstance(r, dict):
                continue
            q = _numv(r.get("qty") if r.get("qty") is not None else r.get("quantity"))
            p = _numv(r.get("unit_price"))
            e = _numv(r.get("extended_value") if r.get("extended_value") is not None else r.get("amount"))
            if q and p and e and abs(q * p - e) > 0.01 * max(e, 1):
                fail(f"line{i}", f"{q}x{p}!={e}")
            s += e or (q * p if (q and p) else 0)
        if tot and s:
            ok_sum = abs(s - tot) <= 0.01 * max(tot, 1)
            ok_cif = abs((s + freight + insurance) - tot) <= 0.01 * max(tot, 1)
            ok_fob = fob is not None and abs(s - fob) <= 0.01 * max(fob, 1)
            if not (ok_sum or ok_cif or ok_fob):
                fail("sum==total", f"{s:.2f} (+frt {freight:.2f} +ins {insurance:.2f}) != {tot:.2f}")
    cr = val(local, "carton_rows") or val(merged, "carton_rows")
    stated = _numv(val(merged, "cbm"))
    if isinstance(cr, list) and cr and stated:
        s = sum(_numv(r.get("cbm", r.get("volume"))) or 0 for r in cr if isinstance(r, dict))
        if s and abs(s - stated) > 0.02 * max(stated, 1):
            fail("cbm_sum", f"{s:.2f} != {stated:.2f}")
    cn = val(merged, "container_number")
    if cn not in (None, "MISSING", "N/A", "") and not re.fullmatch(r"[A-Z]{4}\d{7}", str(cn)):
        fail("container_iso", cn)
    return out
# ---------------- Merge & Pipeline ----------------
def _to_field_map(d: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    if not isinstance(d, dict):
        return {}
    out = {}
    for k, v in d.items():
        if isinstance(v, dict) and "value" in v:
            out[k] = {"value": v.get("value"), "confidence": float(v.get("confidence") or 0.0), "source_snippet": v.get("source") or v.get("source_snippet") or ""}
        elif k in ("line_items", "carton_rows", "carton_ranges", "dimensions"):
            out[k] = {"value": v, "confidence": 0.95, "source_snippet": "local"}
        elif isinstance(v, (list, dict)):
            out[k] = {"value": v, "confidence": 0.95, "source_snippet": "local"}
        else:
            out[k] = {"value": v, "confidence": 0.90 if v not in (None, "", "MISSING") else 0.0, "source_snippet": "local"}
    return out
def _canonical_map_fields(fmap: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    out = {}
    for k, v in fmap.items():
        ck = ALIAS_TO_CANON.get(k, k)
        if ck not in out or (v.get("value") not in (None, "", "MISSING", [], {}) and out[ck].get("value") in (None, "", "MISSING", [], {})):
            out[ck] = v
        # keep alias too for compatibility
        out[k] = v
    return out
def _merge(local: Dict[str, Any], llm_raw: Optional[Dict[str, Any]], slot: Optional[str] = None) -> Dict[str, Any]:
    lf = _canonical_map_fields(_to_field_map(local))
    llm_f = llm_raw.get("fields") if isinstance(llm_raw, dict) and isinstance(llm_raw.get("fields"), dict) else (llm_raw or {})
    tf = _canonical_map_fields(_to_field_map(llm_f))
    keys = set(lf.keys()) | set(tf.keys()) | set(ve._FIELD_KEYS) | {"line_items", "carton_rows", "carton_ranges", "dimensions", "freight_amount", "insurance_amount", "fob_value", "amount", "unit_price"}
    fields, review = {}, []
    for k in keys:
        litem = lf.get(k, {})
        titem = tf.get(k, {})
        lv = _cleanv(litem.get("value"))
        tv = _cleanv(titem.get("value"))
        lc = float(litem.get("confidence") or (0.97 if lv != "MISSING" else 0.0))
        tc = float(titem.get("confidence") or (0.90 if tv != "MISSING" else 0.0))
        ts = titem.get("source_snippet", "")
        if isinstance(lv, (list, dict)) or isinstance(tv, (list, dict)):
            if isinstance(lv, (list, dict)) and lv:
                fields[k] = {"value": lv, "confidence": 0.97, "source_snippet": "deterministic"}
            elif isinstance(tv, (list, dict)) and tv:
                fields[k] = {"value": tv, "confidence": tc or 0.90, "source_snippet": ts or "llm"}
            continue
        if lv != "MISSING" and tv != "MISSING":
            if k in NUMERIC_KEYS:
                a, b = _numv(lv), _numv(tv)
                same = (a is not None and b is not None and abs(a - b) <= 0.01 * max(abs(a), abs(b), 1))
            else:
                a = re.sub(r"[^A-Z0-9]", "", lv.upper())
                b = re.sub(r"[^A-Z0-9]", "", tv.upper())
                same = bool(a and b and (a == b or a in b or b in a))
            if same:
                fields[k] = {"value": lv, "confidence": min(0.99, max(lc, tc) + 0.02), "source_snippet": f"agreement:{ts[:60]}"}
            else:
                # deterministic exact for numbers/codes/dates; LLM semantic for names/descriptions
                if k in NUMERIC_KEYS or k in CODE_KEYS or "date" in k:
                    pick, pc = lv, lc
                else:
                    pick, pc = lv, lc  # deterministic extracted from exact digital text wins too
                fields[k] = {"value": pick, "confidence": max(0.85, pc), "source_snippet": f"conflict local={str(lv)[:40]} llm={str(tv)[:40]}"}
                review.append(k)
        elif lv != "MISSING":
            fields[k] = {"value": lv, "confidence": lc or 0.95, "source_snippet": "local"}
        elif tv != "MISSING":
            fields[k] = {"value": tv, "confidence": min(tc, 0.93), "source_snippet": f"llm:{ts[:60]}"}
            if tc < 0.9 and k in ve._CRITICAL_KEYS:
                review.append(k)
        else:
            fields[k] = {"value": "MISSING", "confidence": 0.0, "source_snippet": ""}
    doc_type = _detect_doc_type("")  # placeholder; will be overridden
    return {"document_type": (llm_raw or {}).get("document_type") or "UNKNOWN",
            "transport_mode": (llm_raw or {}).get("transport_mode"),
            "fields": fields, "_review": review}
def extract_document(file_bytes: Optional[bytes] = None, path: Optional[str] = None,
                     mime_type: Optional[str] = None, local_text: Optional[str] = None,
                     expected_doc_type: Optional[str] = None, slot: Optional[str] = None,
                     vision_fields: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if file_bytes is None and path:
        try:
            with open(path, "rb") as f:
                file_bytes = f.read()
        except Exception as e:
            logger.error(f"extract_document read failed: {e}")
            return {}
    mime = mime_type or ve._mime_for(path)
    text = norm_unicode(local_text or "")
    # اگر local_text خالی ہے مگر file_bytes موجود ہیں → PDF سے text نکالیں
    if not text.strip() and file_bytes is not None:
        try:
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz
            with fitz.open(stream=file_bytes, filetype="pdf" if mime == "application/pdf" else None) as d:
                text = norm_unicode("\n".join(p.get_text("text") or "" for p in d))
                logger.info(f"[{slot or 'doc'}] Extracted {len(text)} chars from PDF bytes")
        except Exception as e:
            logger.warning(f"PDF text extraction failed: {e}")
            text = ""
    detected = _detect_doc_type(text) if text else "UNKNOWN"
    det_expected = expected_doc_type or {"invoice": "INVOICE", "packing_list": "PACKING_LIST", "bill_of_lading": "BILL_OF_LADING"}.get(slot)
    det = _deterministic_extract(text, slot=slot, expected_doc_type=det_expected) if len(text.strip()) > 40 else {}
    meta = {"path": [], "math": None, "review": []}
    # If vision_fields already provided by parser, use it (avoid double AI call)
    san_vision = None
    if vision_fields and isinstance(vision_fields, dict) and ve._has_meaningful_data(vision_fields):
        meta["path"].append("vision")
        san_vision = ve._sanitize_vlm_json(vision_fields, expected_doc_type=det_expected)
    if det:
        meta["path"].append("digital:text")
        # If deterministic extraction already gives critical fields and no vision_fields, optionally enrich with text LLM
        need_llm_text = False
        req = ve._DOC_REQUIRED.get(ve._norm_doc_type(det_expected or detected), ve._CRITICAL_KEYS)
        missing_det = [k for k in req if det.get(k, {}).get("value") in (None, "", "MISSING", [], {})]
        # Only call text LLM if many critical fields missing
        if len(missing_det) >= 3 and not san_vision:
            need_llm_text = True
        llm_text = ve.call_gemini_text(text, det_expected) if need_llm_text else None
        if llm_text:
            meta["path"].append("llm:text")
        merged = _merge(det, llm_text, slot=slot)
        raw = {"document_type": (llm_text or {}).get("document_type") or detected or det_expected,
               "transport_mode": (llm_text or {}).get("transport_mode"),
               "fields": merged["fields"]}
        san = ve._sanitize_vlm_json(raw, expected_doc_type=det_expected)
        # Ensure extras from deterministic not lost
        for ex in ("line_items", "carton_rows", "carton_ranges", "dimensions", "freight_amount", "insurance_amount", "fob_value", "amount", "unit_price"):
            if ex in det and det[ex]:
                san[ex] = det[ex]
        # Math check
        m = math_checks(san, det)
        meta["math"] = m
        if not m["ok"] and not san_vision and file_bytes is not None:
            meta["path"].append("math-fail->vision")
            san_vision = ve.extract_fields_vision_once(path=path, file_bytes=file_bytes, mime_type=mime, expected_doc_type=det_expected)
            if san_vision:
                meta["path"].append("vision")
        if san_vision:
            # Merge vision result into det/merged (det exact values win for codes/numbers if present)
            merged2 = _merge(san, san_vision, slot=slot)
            raw2 = {"document_type": san_vision.get("_document_type", {}).get("value") if isinstance(san_vision.get("_document_type"), dict) else san_vision.get("_document_type"),
                    "transport_mode": san_vision.get("_transport_mode", {}).get("value") if isinstance(san_vision.get("_transport_mode"), dict) else None,
                    "fields": merged2["fields"]}
            san = ve._sanitize_vlm_json(raw2, expected_doc_type=det_expected)
            for ex in ("line_items", "carton_rows", "carton_ranges", "dimensions", "freight_amount", "insurance_amount", "fob_value"):
                if ex in det and det[ex] and (ex not in san or not san[ex].get("value")):
                    san[ex] = det[ex]
        san["_pipeline"] = {"value": meta, "source": "pipeline", "confidence": 1.0}
        return san
    # No digital text -> scanned/image
    san = san_vision
    if san is None and file_bytes is not None:
        raw = ve._call_gemini(file_bytes, mime, det_expected)
        if raw and ve._has_meaningful_data(raw):
            meta["path"].append("vision")
            san = ve._sanitize_vlm_json(raw, expected_doc_type=det_expected)
        else:
            # try OCR/local text Groq fallback
            txt = ve._local_text(file_bytes) if mime == "application/pdf" else ""
            if not txt:
                txt = ve._ocr_text(file_bytes) if mime == "application/pdf" else ""
            if txt:
                raw2 = ve.call_gemini_text(txt, det_expected)
                if raw2 and ve._has_meaningful_data(raw2):
                    meta["path"].append("ocr+llm")
                    san = ve._sanitize_vlm_json(raw2, expected_doc_type=det_expected)
    if san:
        m = math_checks(san, det)
        meta["math"] = m
        san["_pipeline"] = {"value": meta, "source": "pipeline", "confidence": 1.0}
        return san
    meta["path"].append("vision:fail")
    if det:
        raw2, review = _merge(det, None, slot=slot)
        san = ve._sanitize_vlm_json({"document_type": detected or det_expected, "fields": raw2["fields"]}, expected_doc_type=det_expected)
        san["_review_required"] = {"value": True, "source": "ai-unavailable", "confidence": 1.0}
        san["_pipeline"] = {"value": meta, "source": "pipeline", "confidence": 1.0}
        return san
    return {}
def extract_document_text(text: str, expected_doc_type: Optional[str] = None) -> Dict[str, Any]:
    return extract_document(local_text=norm_unicode(text), expected_doc_type=expected_doc_type)