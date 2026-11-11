import os
from fpdf import FPDF
from fastapi.testclient import TestClient
import json
import base64

print("--- STEP 1: Creating 3 Test PDFs ---")
def create_pdf(filename, title, content):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(200, 10, txt=title, ln=True, align='C')
    for line in content:
        pdf.cell(200, 10, txt=line, ln=True, align='L')
    pdf.output(filename)

create_pdf("test_invoice.pdf", "COMMERCIAL INVOICE", [
    "Invoice No: INV-999", "Date: 2026-11-01", "Seller: Karachi Textiles", 
    "Buyer: NY Apparel", "Gross Weight: 500 KGS", "HS Code: 6109.10.00", 
    "Value: 5000 USD", "Incoterm: CIF"
])
create_pdf("test_packing.pdf", "PACKING LIST", [
    "Invoice No: INV-999", "Gross Weight: 550 KGS", "Cartons: 50"
])
create_pdf("test_bl.pdf", "BILL OF LADING", [
    "B/L No: BL-999", "Date: 2026-11-02", "Vessel: MV Ocean", 
    "Seal No: SL-999", "Gross Weight: 500 KGS"
])
print("[OK] Test PDFs created.")

print("\n--- STEP 2: Testing Backend API ---")
try:
    from backend.main import app
    client = TestClient(app)
    
    with open("test_invoice.pdf", "rb") as f1, open("test_packing.pdf", "rb") as f2, open("test_bl.pdf", "rb") as f3:
        files = {
            "invoice": ("test_invoice.pdf", f1, "application/pdf"),
            "packing_list": ("test_packing.pdf", f2, "application/pdf"),
            "bill_of_lading": ("test_bl.pdf", f3, "application/pdf")
        }
        print("[...] Sending files to Pipeline...")
        
        # API Call
        response = client.post("/api/ai-trade-integration/pipeline/stream", files=files, data={"destination_country": "US"})
        
        print(f"[INFO] HTTP Status: {response.status_code}")
        
        if response.status_code == 200:
            report_bytes = None
            for line in response.iter_lines():
                if not line: continue
                decoded = line if isinstance(line, str) else line.decode('utf-8')
                
                # Print progress and errors from SSE
                if "data: " in decoded:
                    try:
                        data = json.loads(decoded.split("data: ")[1])
                        if "progress" in data:
                            print(f"Progress: {data['progress']}% - {data.get('message', data.get('status', ''))}")
                        if "error" in data:
                            print(f"[ERROR IN BACKEND]: {data['error']}")
                        if "FINAL_PDF_BASE64" in data:
                            report_bytes = base64.b64decode(data["FINAL_PDF_BASE64"])
                    except json.JSONDecodeError:
                        pass
            
            if report_bytes:
                with open("FINAL_REPORT.pdf", "wb") as out:
                    out.write(report_bytes)
                print("\n✅ [SUCCESS] Report generated! Check 'FINAL_REPORT.pdf' in your folder.")
            else:
                print("\n❌ [FAIL] Stream ended but no PDF was found. Check the logs above.")
        else:
            print(f"❌ [ERROR] API returned {response.status_code}: {response.text}")

except Exception as e:
    import traceback
    print(f"\n❌ [CRITICAL ERROR] {e}")
    traceback.print_exc()

# Cleanup test files
for f in ["test_invoice.pdf", "test_packing.pdf", "test_bl.pdf"]:
    if os.path.exists(f): os.remove(f)
