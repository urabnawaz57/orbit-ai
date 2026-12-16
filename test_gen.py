import os, sys, shutil, tempfile, traceback
from dotenv import load_dotenv
load_dotenv(); sys.path.insert(0, os.getcwd())
from fpdf import FPDF

def chk_digit(stem):
    vals = []
    for i, ch in enumerate(stem):
        v = ord(ch) - 55 if ch.isalpha() else int(ch)
        vals.append(v * (2 ** i))
    r = sum(vals) % 11
    return 0 if r == 10 else r

CONT = "MSKU789456" + str(chk_digit("MSKU789456"))
tmp = tempfile.mkdtemp(prefix="ftgen_")

def make(path, lines):
    p = FPDF(); p.add_page(); p.set_font("Helvetica", size=9)
    for ln in lines:
        p.set_x(10)
        p.cell(0, 5, txt=ln, ln=True)
    p.output(path)

inv = [
 "SHANGHAI APEX MACHINERY CO., LTD.",
 "No.888 Century Avenue, Pudong, Shanghai, China 200120",
 "COMMERCIAL INVOICE",
 "Invoice No: APEX-2026-1142",
 "Invoice Date: November 15, 2026",
 "L/C No: ING-NL-2026-8839201",
 "Country of Origin: China",
 "Seller: SHANGHAI APEX MACHINERY CO., LTD.",
 "Buyer: ROTTERDAM HEAVY INDUSTRIES B.V.",
 "Port of Loading: Shanghai, China",
 "Port of Discharge: Rotterdam, Netherlands",
 "Vessel: MV MAERSK EDINBURGH",
 "Voyage: 2611W",
 "Incoterms: CIF Rotterdam Incoterms 2020",
 "Payment Terms: 100% Irrevocable L/C at Sight",
 "Currency: USD",
 "Description of Goods: Industrial CNC Hydraulic Press Machines Model: HP-5000X",
 "HS Code: 8428.90",
 "Quantity: 4",
 "Unit Price: 46425.00",
 "Total Packages: 4",
 "Gross Weight: 12400.00 KGS",
 "Net Weight: 11800.00 KGS",
 "Measurement: 47.06 CBM",
 "Shipping Marks: RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA",
 "TOTAL INVOICE VALUE: USD 185700.00",
]
pl = [
 "SHANGHAI APEX MACHINERY CO., LTD.",
 "PACKING LIST",
 "Packing List No: PL-2026-1142",
 "Invoice No: APEX-2026-1142",
 "Shipper: SHANGHAI APEX MACHINERY CO., LTD.",
 "Consignee: ROTTERDAM HEAVY INDUSTRIES B.V.",
 "Port of Loading: Shanghai, China",
 "Port of Discharge: Rotterdam, Netherlands",
 "Container No: " + CONT,
 "Seal No: SL9928174",
 "Shipping Marks: RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA",
 "Description of Goods: Industrial CNC Hydraulic Press Machines Model: HP-5000X",
 "Carton / Crate No | Description | Qty | Dimensions | Net Weight | Gross Weight | Volume",
 "1 | Hydraulic Press | 1 | 300x200x210 | 2950.00 | 3100.00 | 12.60",
 "2 | Hydraulic Press | 1 | 300x200x200 | 2950.00 | 3100.00 | 12.00",
 "3 | Hydraulic Press | 1 | 290x200x200 | 2950.00 | 3100.00 | 11.60",
 "4 | Hydraulic Press | 1 | 280x195x200 | 2950.00 | 3100.00 | 10.86",
 "TOTAL 4 WOODEN CRATES | 4 | | 11800.00 | 12400.00 | 47.06",
 "Total Packages: 4",
 "Gross Weight: 12400.00 KGS",
 "Net Weight: 11800.00 KGS",
 "Measurement: 47.06 CBM",
]
bl = [
 "MAERSK LINE A/S",
 "BILL OF LADING",
 "SHIPPER / EXPORTER",
 "SHANGHAI APEX MACHINERY CO., LTD.",
 "No.888 Century Avenue, Shanghai, China",
 "CONSIGNEE (OR ORDER)",
 "TO THE ORDER OF ING BANK N.V., AMSTERDAM",
 "NOTIFY PARTY",
 "ROTTERDAM HEAVY INDUSTRIES B.V.",
 "Waalhavenweg 45, 3089 JK Rotterdam, Netherlands",
 "REFERENCE / L/C NO: ING-NL-2026-8839201",
 "VESSEL / VOYAGE: MV MAERSK EDINBURGH V.2611W",
 "PORT OF LOADING: Shanghai, China",
 "PORT OF DISCHARGE: Rotterdam, Netherlands",
 "Container No / Seal No / Marks: " + CONT + " Seal: SL9928174 Marks: RHI ROTTERDAM C/NO. 1-4 MADE IN CHINA",
 "SAID TO CONTAIN: 4 WOODEN CRATES INDUSTRIAL CNC HYDRAULIC PRESS MACHINES MODEL: HP-5000X",
 "HS CODE: 8428.90",
 "Gross Weight: 12400.00 KGS",
 "Measurement: 47.06 CBM",
 "FREIGHT PREPAID",
 "SHIPPED ON BOARD Date: November 20, 2026",
 "Number of Originals: THREE (3)",
]
paths = {}
for slot, lines in (("invoice", inv), ("packing_list", pl), ("bill_of_lading", bl)):
    fp = os.path.join(tmp, slot + ".pdf")
    make(fp, lines); paths[slot] = fp
print("GENERATED 3 PDFs | container =", CONT)

from backend.services import combined_analysis_service as cas
try:
    res = cas.analyze_documents(paths["invoice"], paths["packing_list"], paths["bill_of_lading"],
                                "US", disabled_rules=[], lc_mode="auto")
except Exception:
    traceback.print_exc(); sys.exit(1)

ex = res.get("extracted") or {}
print("SLOTS:", list(ex.keys()))
bad = []
def chk(name, cond, got):
    print(("PASS " if cond else "FAIL ") + name + " = " + str(got)[:70])
    if not cond: bad.append(name)

for s, d in ex.items():
    n = len([k for k, v in d.items() if isinstance(v, dict) and v.get("value") not in (None, "", "MISSING")])
    print("  ", s, "->", n, "fields")

g = lambda s, k: ((ex.get(s) or {}).get(k) or {}).get("value")
if "invoice" in ex:
    chk("inv.number", "APEX-2026-1142" in str(g("invoice","invoice_number")), g("invoice","invoice_number"))
    chk("inv.total", "185700" in str(g("invoice","total_amount")).replace(",",""), g("invoice","total_amount"))
    chk("inv.currency", g("invoice","currency") == "USD", g("invoice","currency"))
    chk("inv.gross", str(g("invoice","gross_weight")).startswith("12400"), g("invoice","gross_weight"))
if "packing_list" in ex:
    chk("pl.gross", str(g("packing_list","gross_weight")).startswith("12400"), g("packing_list","gross_weight"))
    chk("pl.net", str(g("packing_list","net_weight")).startswith("11800"), g("packing_list","net_weight"))
    chk("pl.seal", g("packing_list","seal_number") == "SL9928174", g("packing_list","seal_number"))
if "bill_of_lading" in ex:
    chk("bl.shipper", "LTD" in str(g("bill_of_lading","shipper_name")).upper(), g("bill_of_lading","shipper_name"))
    chk("bl.vessel", "MAERSK EDINBURGH" in str(g("bill_of_lading","vessel_name")).upper(), g("bill_of_lading","vessel_name"))
    chk("bl.pol", "Shanghai" in str(g("bill_of_lading","port_of_loading")), g("bill_of_lading","port_of_loading"))
    chk("bl.gross", str(g("bill_of_lading","gross_weight")).startswith("12400"), g("bill_of_lading","gross_weight"))
    chk("bl.seal", g("bill_of_lading","seal_number") == "SL9928174", g("bill_of_lading","seal_number"))

print("OVERALL:", res.get("overall"), "| RISK:", res.get("risk_score"), "| DOCS:", res.get("documents_count"))
cm = res.get("cross_match") or {}
print("CROSS_MATCH KEYS:", list(cm.keys()))
checks = []
for k, v in cm.items():
    if isinstance(v, list) and v and isinstance(v[0], dict):
        checks = v; print("CHECKS FROM KEY:", k, "COUNT:", len(v)); break
for c in checks:
    st = str(c.get("status", "")).upper()
    if "FAIL" in st:
        print("  FAIL:", c.get("code") or c.get("rule"), str(c.get("message"))[:90])
print("RESULT:", "ENGINE OK" if (len(ex) == 3 and not bad) else ("ISSUES: " + ", ".join(bad) if bad else "SLOTS MISSING"))
