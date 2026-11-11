import sys
import os
from fpdf import FPDF
from fpdf.enums import XPos, YPos

sys.path.append(r"E:\orbit\backend\services")
from report_generator_v2 import generate_report

# FIX: Added set_font() to prevent FPDFException
def create_test_pdfs():
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12) # <--- Ye line miss ho gayi thi
    pdf.cell(200, 10, text="Test Invoice PDF", new_x=XPos.LMARGIN, new_y=YPos.NEXT, align='C')
    pdf.output("dummy_invoice.pdf")
    
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(200, 10, text="Test Packing List PDF", new_x=XPos.LMARGIN, new_y=YPos.NEXT, align='C')
    pdf.output("dummy_pl.pdf")
    
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(200, 10, text="Test B/L PDF", new_x=XPos.LMARGIN, new_y=YPos.NEXT, align='C')
    pdf.output("dummy_bl.pdf")
    print("[OK] Test PDFs created cleanly.")

create_test_pdfs()

print("\n--- STEP 2: Testing Backend API ---")
sample_data = {
    "analysis_id": "ORB-2026-TEST",
    "status": "CRITICAL_FAIL",
    "risk_score": 88,
    "executive_summary": {"passed": 14, "warnings": 1, "failures": 3},
    "errors": [
        {"rule": "JSON_CURRENCY", "type": "CRITICAL_FAIL", "message": "Missing currency."},
        {"rule": "DATE_HIERARCHY", "type": "CRITICAL_FAIL", "message": "B/L date before Invoice."}
    ]
}

res = generate_report(sample_data)
if isinstance(res, bytes) and len(res) > 1000:
    print(f"\n[SUCCESS] PDF generated in memory. Size: {len(res)} bytes.")
    print("Ab aap apna final_test.py chala sakte hain, sab theek chalega!")
else:
    print(f"\n[FAILED] Did not return bytes. Got: {type(res)}")