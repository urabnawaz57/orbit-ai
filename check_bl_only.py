import os
import json
from fpdf import FPDF
from fastapi.testclient import TestClient

print("--- 1. Creating Test PDFs ---")
def create_pdf(filename, title, content):
    pdf = FPDF(); pdf.add_page(); pdf.set_font("Helvetica", size=12)
    pdf.cell(200, 10, txt=title, ln=True, align='C')
    for line in content: pdf.cell(200, 10, txt=line, ln=True, align='L')
    pdf.output(filename)

create_pdf("test_invoice.pdf", "INVOICE", ["Invoice Date: 2026-11-01", "Incoterm: CIF"])
create_pdf("test_packing.pdf", "PACKING LIST", ["Gross Weight: 500 KGS"])
create_pdf("test_bl.pdf", "BILL OF LADING", ["B/L Date: 2026-10-20", "Freight: Collect"])

print("--- 2. Extracting Full Data ---")
try:
    from backend.main import app
    client = TestClient(app)
    
    with open("test_invoice.pdf", "rb") as f1, open("test_packing.pdf", "rb") as f2, open("test_bl.pdf", "rb") as f3:
        files = {
            "invoice": ("test_invoice.pdf", f1, "application/pdf"),
            "packing_list": ("test_packing.pdf", f2, "application/pdf"),
            "bill_of_lading": ("test_bl.pdf", f3, "application/pdf")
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
                            
                            print("\n==================================================")
                            print("🔍 BILL OF LADING - RAW EXTRACTED DATA:")
                            print("==================================================")
                            print(json.dumps(bl_data, indent=2))
                            
                            if not bl_data:
                                print("❌ ERROR: B/L se koi data extract nahi hua!")
                    except json.JSONDecodeError:
                        pass
except Exception as e:
    print(f"Error: {e}")

for f in ["test_invoice.pdf", "test_packing.pdf", "test_bl.pdf"]:
    if os.path.exists(f): os.remove(f)
