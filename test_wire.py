import os, sys
from dotenv import load_dotenv
load_dotenv(); sys.path.insert(0, os.getcwd())
import backend.services.ingestion_pipeline as ig
import backend.services.combined_analysis_service as cb
print("PASS imports: ingestion + combined")
from backend.services import extraction_pipeline as xpipe
from backend.services import cross_matcher as cm
BASE = r"Real_Trade_Documents"
files = {"invoice":"01_Commercial_Invoice.html.pdf","packing_list":"02_Packing_List.html.pdf","bill_of_lading":"03_Bill_of_Lading.html.pdf"}
data, bad = {}, False
def chk(n, c, g):
    global bad
    print(("PASS " if c else "FAIL ") + n + " = " + str(g)[:60])
    if not c: bad = True
for slot, fn in files.items():
    p = os.path.join(BASE, fn)
    if not os.path.exists(p): print("SKIP " + fn); continue
    r = xpipe.extract_document(path=p); data[slot] = r
    g = lambda k: (r.get(k) or {}).get("value")
    print("--- " + slot + " path=" + str((r.get("_pipeline") or {}).get("value", {}).get("path")))
    if slot == "invoice":
        chk("inv.total", "185700" in str(g("total_amount")).replace(",", ""), g("total_amount"))
        chk("inv.currency", g("currency") == "USD", g("currency"))
    if slot == "bill_of_lading":
        chk("bl.seal", g("seal_number") == "SL9928174", g("seal_number"))
        chk("bl.shipper", "LTD" in str(g("shipper_name")).upper(), g("shipper_name"))
    if slot == "packing_list":
        chk("pl.gross", str(g("gross_weight")).startswith("12400"), g("gross_weight"))
out = cm.run_cross_match(data, all_text="")
fails = [c for c in out["checks"] if c.get("status") == "CRITICAL_FAIL"]
print("ENGINE:", out.get("status"), out.get("executive_summary"))
for c in fails: print("  FAIL:", c.get("code"), c.get("message","")[:80])
chk("no MISSING-vs false fails", not any("MISSING vs" in c.get("message","") for c in fails), len(fails))
chk("failures <= 2", len(fails) <= 2, len(fails))
print("RESULT:", "ALL GREEN" if not bad else "NOT READY")
sys.exit(1 if bad else 0)
