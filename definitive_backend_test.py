import os
import json
from fpdf import FPDF
from fastapi.testclient import TestClient

print("--- DEFINITIVE BACKEND TEST (Bypassing Frontend) ---")

# 1. Create 3 PDFs that SHOULD trigger 4 failures
def create_pdf(filename, title, content):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(200, 10, txt=title, ln=True, align='C')
    for line in content:
        pdf.cell(200, 10, txt=line, ln=True, align='L')
    pdf.output(filename)

create_pdf("test_inv.pdf", "COMMERCIAL INVOICE", [
    "Invoice No: INV-123", "Date: 2026-11-01", "Seller: A", "Buyer: B", 
    "Gross Weight: 500 KGS", "HS Code: 6109.10.00", "Incoterm: CIF"
])
create_pdf("test_pack.pdf", "PACKING LIST", [
    "Invoice No: INV-123", "Gross Weight: 550 KGS", "Seal No: SL-9999"
])
create_pdf("test_bl.pdf", "BILL OF LADING", [
    "B/L No: BL-123", "Date: 2026-10-20", "Vessel: MV Ocean", 
    "Seal No: SL-1111", "Gross Weight: 500 KGS", "Freight: Collect"
])
print("[OK] Test PDFs created.")

# 2. Send directly to Backend
try:
    from backend.main import app
    client = TestClient(app)
    
    with open("test_inv.pdf", "rb") as f1, open("test_pack.pdf", "rb") as f2, open("test_bl.pdf", "rb") as f3:
        files = {
            "invoice": ("test_inv.pdf", f1, "application/pdf"),
            "packing_list": ("test_pack.pdf", f2, "application/pdf"),
            "bill_of_lading": ("test_bl.pdf", f3, "application/pdf")
        }
        print("[...] Sending to Backend API...")
        response = client.post("/api/ai-trade-integration/pipeline/stream", files=files, data={"destination_country": "US"})
        
        if response.status_code == 200:
            for line in response.iter_lines():
                if not line: continue
                decoded = line if isinstance(line, str) else line.decode('utf-8')
                
                if "data: " in decoded:
                    try:
                        data = json.loads(decoded.split("data: ")[1])
                        
                        # Print the EXACT errors array returned by the backend
                        if "result" in data and "cross_match" in data["result"]:
                            print("\n--- RAW ERRORS FROM BACKEND ---")
                            errors = data["result"]["cross_match"].get("errors", [])
                            
                            for err in errors:
                                rule = err.get("rule", err.get("field", "Unknown"))
                                status = err.get("type", err.get("status", "Unknown"))
                                msg = err.get("message", "")
                                print(f"[{status}] {rule}: {msg}")
                                
                            print("\nTotal Errors Found:", len(errors))
                    except json.JSONDecodeError:
                        pass
        else:
            print(f"API Error: {response.status_code}")

except Exception as e:
    import traceback
    traceback.print_exc()

# Cleanup
for f in ["test_inv.pdf", "test_pack.pdf", "test_bl.pdf"]:
    if os.path.exists(f): os.remove(f)
