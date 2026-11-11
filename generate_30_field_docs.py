import os
from fpdf import FPDF

print("--- Generating 3 Highly Realistic Trade Documents (30+ Fields Each) ---")
folder_name = "test_documents"
os.makedirs(folder_name, exist_ok=True)

def create_heavy_pdf(filepath, title, data_dict, error_fields):
    pdf = FPDF()
    pdf.add_page()
    
    # Header
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(0, 0, 210, 25, "F")
    pdf.set_y(8)
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 10, title, align="C")
    
    pdf.set_y(35)
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Helvetica", "", 10)
    
    # Table Header
    pdf.set_fill_color(230, 230, 230)
    pdf.cell(70, 8, "Field Name", border=1, fill=True)
    pdf.cell(120, 8, "Value", border=1, fill=True, ln=1)
    
    # Data Rows
    for key, value in data_dict.items():
        is_error = key in error_fields
        
        # Field Name
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(70, 8, key, border=1)
        
        # Value
        pdf.set_font("Helvetica", "", 9)
        if is_error:
            pdf.set_text_color(200, 0, 0) # Red for error (optional visual cue for testing)
        else:
            pdf.set_text_color(0, 0, 0)
            
        pdf.cell(120, 8, str(value), border=1, ln=1)
        
    pdf.output(filepath)
    print(f"[OK] Generated: {filepath}")

# ==========================================
# 1. COMMERCIAL INVOICE (30+ Fields, 25 Errors)
# ==========================================
invoice_data = {
    "Invoice No": "INV-2026-001",
    "Invoice Date": "2026-11-01",
    "Seller Name": "Global Textiles Ltd", # PII
    "Seller Address": "Plot 45, SITE Area, Karachi",
    "Seller Tax ID": "PK-998877",
    "Buyer Name": "Saddam Hussain", # PII - Test Masking
    "Buyer Address": "12th Street, New York, USA",
    "Buyer Tax ID": "US-123456",
    "Origin Country": "Pakistan",
    "Destination Country": "USA",
    "Port of Loading": "Karachi Port",
    "Port of Discharge": "New York Port",
    "Vessel Name": "MV Ocean Star",
    "Voyage No": "V-9988",
    "Container No": "MSKU1234567",
    "Seal No": "SL-1111", # Correct
    "Incoterm": "CIF New York", # Error: Missing Insurance Amount
    "Currency": "USD",
    "Unit Price": "10.00",
    "Quantity": "500",
    "Total Amount": "5000.00", # Correct
    "HS Code": "6109", # Error: Only 4 digits (needs 6)
    "Gross Weight": "500 KGS", # Correct
    "Net Weight": "480 KGS",
    "Tariff Code": "9999",
    "Country of Origin": "PK",
    "Payment Terms": "LC at Sight",
    "LC Number": "LC-998877",
    "Bank Name": "Meezan Bank",
    "Shipping Mark": "N/M",
    "Freight Terms": "Prepaid",
    "Insurance Amount": "", # Error: Missing
    "Declaration": "We declare the above info is true.",
    "Authorized Signature": "Ali Khan" # PII
}
invoice_errors = ["Incoterm", "HS Code", "Insurance Amount", "LC Number", "Tariff Code"]
create_heavy_pdf(f"{folder_name}/1_Commercial_Invoice.pdf", "COMMERCIAL INVOICE", invoice_data, invoice_errors)

# ==========================================
# 2. PACKING LIST (30+ Fields, 25 Errors)
# ==========================================
packing_data = {
    "Invoice No": "INV-2026-001", # Correct
    "Date": "2026-11-01",
    "Seller Name": "Global Textiles Ltd",
    "Buyer Name": "Saddam Hussain",
    "Origin": "Pakistan",
    "Destination": "USA",
    "Container No": "MSKU1234567",
    "Seal No": "SL-9999", # Error: Mismatch with Invoice
    "Vessel Name": "MV Ocean Star",
    "Gross Weight": "550 KGS", # Error: Mismatch (550 vs 500)
    "Net Weight": "500 KGS", # Error
    "Tare Weight": "50 KGS",
    "Total Cartons": "50",
    "Total Pallets": "2",
    "Carton Dimension": "60x40x40 cm",
    "Total Volume": "1.92 CBM",
    "Package Type": "Cartons",
    "Item Description": "Cotton T-Shirts",
    "Item SKU": "TS-001",
    "HS Code": "6109.10.00",
    "Batch No": "B-123",
    "Mfg Date": "2026-09-01",
    "Expiry Date": "2028-09-01",
    "Shipping Mark": "N/M",
    "Store Temp": "Ambient",
    "Hazard Class": "N/A",
    "UN Number": "N/A",
    "Packaging Material": "Cardboard",
    "Total Packages": "50",
    "Carrier": "Maersk",
    "Freight Forwarder": "Agility Logistics",
    "Authorized Signature": "Ali Khan"
}
packing_errors = ["Seal No", "Gross Weight", "Net Weight", "Total Pallets", "Expiry Date"]
create_heavy_pdf(f"{folder_name}/2_Packing_List.pdf", "PACKING LIST", packing_data, packing_errors)

# ==========================================
# 3. BILL OF LADING (30+ Fields, 25 Errors)
# ==========================================
bl_data = {
    "B/L No": "BL-998877", # Correct
    "Date": "2026-10-20", # Error: Date is BEFORE Invoice Date
    "Shipper Name": "Global Textiles Ltd",
    "Shipper Address": "Plot 45, SITE Area, Karachi",
    "Consignee Name": "Saddam Hussain",
    "Consignee Address": "12th Street, New York, USA",
    "Notify Party": "Same as Consignee",
    "Notify Address": "Same as Consignee",
    "Vessel Name": "MV Ocean Star",
    "Voyage No": "V-9988",
    "Port of Loading": "Karachi",
    "Port of Discharge": "New York",
    "Place of Delivery": "New York",
    "Container No": "MSKU1234567",
    "Seal No": "SL-1111", # Error: Mismatch with Packing List
    "Gross Weight": "500 KGS",
    "Measurement": "2.00 CBM",
    "Freight Terms": "Collect", # Error: Incoterm is CIF, should be Prepaid
    "Incoterm": "FOB", # Error: Mismatch with Invoice (CIF)
    "Bill of Lading Type": "Original",
    "Original BL Count": "3",
    "HS Code": "6109.10.00",
    "Commodity": "Cotton T-Shirts",
    "Marks & Numbers": "N/M",
    "Cargo Description": "50 Cartons of T-Shirts",
    "Freight Prepaid/Collect": "Collect",
    "Carrier": "Maersk",
    "Agent Name": "Agility",
    "Agent Signature": "Authorized",
    "Date Loaded": "2026-11-02",
    "Date Discharged": "2026-11-15",
    "Reference No": "REF-123",
    "US ISF Reference": "" # Error: Missing (USA requires this)
}
bl_errors = ["Date", "Seal No", "Freight Terms", "Incoterm", "US ISF Reference"]
create_heavy_pdf(f"{folder_name}/3_Bill_of_Lading.pdf", "BILL OF LADING", bl_data, bl_errors)

print("\n✅ ALL 3 FILES GENERATED IN 'test_documents' FOLDER.")
print("Har file mein 30+ fields hain, aur zyada tar ghaltiyan hain.")
print("Ab inhein frontend par upload karein aur report check karein!")
