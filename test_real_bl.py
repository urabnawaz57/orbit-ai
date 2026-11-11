import os
import json
from fpdf import FPDF
from fastapi.testclient import TestClient

print("--- 1. Creating HIGHLY REALISTIC B/L ---")
def create_real_bl():
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(200, 10, txt="BILL OF LADING", ln=True, align='C')
    pdf.cell(200, 10, txt="B/L No: BL-999", ln=True, align='L')
    pdf.cell(200, 10, txt="Shipped on Board Date: 2026-10-20", ln=True, align='L')
    pdf.cell(200, 10, txt="Freight Terms: Collect", ln=True, align='L')
    pdf.cell(200, 10, txt="Gross Weight: 500 KGS", ln=True, align='L')
    pdf.cell(200, 10, txt="Seal No: SL-999", ln=True, align='L')
    pdf.output("test_bl_real.pdf")

def create_invoice():
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(200, 10, txt="COMMERCIAL INVOICE", ln=True, align='C')
    pdf.cell(200, 10, txt="Invoice Date: 2026-11-01", ln=True, align='L')
    pdf.cell(200, 10, txt="Incoterms: CIF", ln=True, align='L')
    pdf.cell(200, 10, txt="Gross Weight: 500 KGS", ln=True, align='L')
    pdf.output("test_inv_real.pdf")

create_real_bl()
create_invoice()

print("--- 2. Extracting Data ---")
try:
    from backend.main import app
    client = TestClient(app)
    
    with open("test_inv_real.pdf", "rb") as f1, open("test_inv_real.pdf", "rb") as f2, open("test_bl_real.pdf", "rb") as f3:
        files = {
            "invoice": ("test_inv_real.pdf", f1, "application/pdf"),
            "packing_list": ("test_inv_real.pdf", f2, "application/pdf"),
            "bill_of_lading": ("test_bl_real.pdf", f3, "application/pdf")
        }
        
        response = client.post("/api/ai-trade-integration/pipeline/stream", files=files, data={"destination_country": "US"})
        
        if response.status_code == 200:
            for line in response.iter_lines():
                if not line: continue
                decoded = line if isinstance(line, str) else line.decode('utf-8')
                
                if decoded.startswith("data: "):
                    try:
                        data = json.loads(decoded[6:])
                        if data.get("status") == "done" and "result" in data:
                            bl_data = data["result"].get("extracted", {}).get("bill_of_lading", {})
                            print("\n[BILL OF LADING DATA EXTRACTED]:")
                            print(json.dumps(bl_data, indent=2))
                    except: pass
except Exception as e:
    print(f"Error: {e}")

for f in ["test_inv_real.pdf", "test_bl_real.pdf"]:
    if os.path.exists(f): os.remove(f)
