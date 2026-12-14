import os
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib import colors

# --- مشترکہ ڈیٹا (تمام فائلوں میں ایک جیسا) ---
SHIPPER = "BluePeak Manufacturing Co.\n123 Industrial Zone, Shanghai, China"
CONSIGNEE = "Pharmacia & Upjohn Co.\n456 Pharma Drive, Los Angeles, CA 90001, USA"
NOTIFY = "Global Freight Handlers Inc.\n789 Port Road, Long Beach, CA 90802, USA"
INV_NO = "INV-2026-0042"
INV_DATE = "2026-11-15"
PL_DATE = "2026-11-18"
BL_DATE = "2026-11-20"
POL = "Port of Shanghai, China"
POD = "Port of Los Angeles, USA"
VESSEL = "MV PACIFIC LOADING"
VOYAGE = "V-2026-042"
CONTAINER = "MSCU7382910"
MARKS = "SF-2026-042 / LOS ANGELES / 1 OF 1"
GOODS = "Pharmaceutical raw materials - Ibuprofen API 99% purity"
HS_CODE = "2916.31.00"
INCOTERMS = "CIF Los Angeles"
FREIGHT = "Prepaid"
CURRENCY = "USD"
TOTAL = "48,750.00"
GROSS_WT = "1,225.00 KG"
NET_WT = "1,000.00 KG"
PACKAGES = "40 drums"
CBM = "2.40 CBM"

# --- سٹائلز ---
styles = getSampleStyleSheet()
title_style = ParagraphStyle('Title', parent=styles['Heading1'], fontSize=16, spaceAfter=10)
body_style = ParagraphStyle('Body', parent=styles['Normal'], fontSize=10, spaceAfter=4)

def make_table(data, widths):
    t = Table(data, colWidths=widths)
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.Color(0.05, 0.1, 0.2)),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    return t

def create_invoice(path, seal):
    doc = SimpleDocTemplate(path, pagesize=A4, topMargin=15*mm, bottomMargin=15*mm)
    story = [
        Paragraph("COMMERCIAL INVOICE", title_style), Spacer(1, 6*mm),
        make_table([
            ["Invoice No:", INV_NO, "Date:", INV_DATE],
            ["Currency:", CURRENCY, "Total:", f"{CURRENCY} {TOTAL}"],
            ["Incoterms:", INCOTERMS, "Freight:", FREIGHT],
            ["HS Code:", HS_CODE, "Origin:", "China"],
        ], [35*mm, 55*mm, 30*mm, 50*mm]),
        Spacer(1, 6*mm),
        make_table([["SHIPPER", "CONSIGNEE"], [SHIPPER.replace('\n','<br/>'), CONSIGNEE.replace('\n','<br/>')]], [90*mm, 90*mm]),
        Spacer(1, 6*mm),
        make_table([
            ["#", "Description", "HS Code", "Qty", "Unit Price", "Total"],
            ["1", GOODS, HS_CODE, "40", f"{CURRENCY} 1,218.75", f"{CURRENCY} {TOTAL}"],
            ["", "", "", "", "TOTAL:", f"{CURRENCY} {TOTAL}"],
        ], [10*mm, 70*mm, 25*mm, 20*mm, 30*mm, 25*mm]),
        Spacer(1, 6*mm),
        make_table([
            ["Net Weight:", NET_WT, "Gross Weight:", GROSS_WT],
            ["Packages:", PACKAGES, "Volume:", CBM],
            ["Marks:", MARKS, "", ""],
        ], [40*mm, 50*mm, 40*mm, 50*mm]),
        Spacer(1, 10*mm),
        Paragraph(f"<b>Seal Number:</b> {seal}", body_style),
        Paragraph(f"<b>Container:</b> {CONTAINER}", body_style),
    ]
    doc.build(story)

def create_pl(path, seal):
    doc = SimpleDocTemplate(path, pagesize=A4, topMargin=15*mm, bottomMargin=15*mm)
    story = [
        Paragraph("PACKING LIST", title_style), Spacer(1, 6*mm),
        make_table([
            ["PL No:", "PL-2026-0042", "Date:", PL_DATE],
            ["Invoice Ref:", INV_NO, "Vessel:", VESSEL],
            ["Voyage:", VOYAGE, "POL:", POL],
            ["POD:", POD, "Container:", CONTAINER],
            ["Seal:", seal, "Marks:", MARKS],
        ], [40*mm, 50*mm, 30*mm, 60*mm]),
        Spacer(1, 6*mm),
        make_table([["SELLER", "BUYER"], [SHIPPER.replace('\n','<br/>'), CONSIGNEE.replace('\n','<br/>')]], [90*mm, 90*mm]),
        Spacer(1, 6*mm),
        make_table([
            ["Package", "Description", "Qty", "Net Wt", "Gross Wt", "Volume"],
            ["1-40", GOODS, "40 drums", NET_WT, GROSS_WT, CBM],
            ["TOTAL", "", PACKAGES, NET_WT, GROSS_WT, CBM],
        ], [20*mm, 60*mm, 25*mm, 30*mm, 30*mm, 25*mm]),
        Spacer(1, 10*mm),
        Paragraph(f"<b>Goods:</b> {GOODS}", body_style),
    ]
    doc.build(story)

def create_bl(path, seal):
    doc = SimpleDocTemplate(path, pagesize=A4, topMargin=15*mm, bottomMargin=15*mm)
    story = [
        Paragraph("BILL OF LADING", title_style), Spacer(1, 6*mm),
        make_table([
            ["B/L No:", "BL-2026-0042", "Date:", BL_DATE],
            ["Vessel:", VESSEL, "Voyage:", VOYAGE],
            ["POL:", POL, "POD:", POD],
            ["Container:", CONTAINER, "Seal:", seal],
            ["Freight:", FREIGHT, "Incoterms:", INCOTERMS],
        ], [35*mm, 55*mm, 30*mm, 60*mm]),
        Spacer(1, 6*mm),
        make_table([["SHIPPER", "CONSIGNEE", "NOTIFY"], [SHIPPER.replace('\n','<br/>'), CONSIGNEE.replace('\n','<br/>'), NOTIFY.replace('\n','<br/>')]], [60*mm, 60*mm, 60*mm]),
        Spacer(1, 6*mm),
        make_table([
            ["Marks", "Description", "Packages", "Gross Wt", "Measurement"],
            [MARKS, GOODS, PACKAGES, GROSS_WT, CBM],
        ], [30*mm, 60*mm, 25*mm, 35*mm, 30*mm]),
        Spacer(1, 10*mm),
        Paragraph(f"<b>Net Weight:</b> {NET_WT}", body_style),
    ]
    doc.build(story)

# --- فولڈرز بنائیں ---
base = os.path.join(os.getcwd(), "test_shipments")

# Folder 1: بالکل درست (0 غلطیاں)
f1 = os.path.join(base, "01_Perfect_Shipment")
os.makedirs(f1, exist_ok=True)
create_invoice(os.path.join(f1, "Invoice_001.pdf"), "SEAL-2026-001")
create_pl(os.path.join(f1, "PackingList_001.pdf"), "SEAL-2026-001")
create_bl(os.path.join(f1, "BillOfLading_001.pdf"), "SEAL-2026-001")
print("[OK] Folder 1: Perfect Shipment (0 Errors)")

# Folder 2: صرف 1 غلطی (Seal Mismatch)
f2 = os.path.join(base, "02_One_Failure_Shipment")
os.makedirs(f2, exist_ok=True)
create_invoice(os.path.join(f2, "Invoice_002.pdf"), "SEAL-2026-002")
create_pl(os.path.join(f2, "PackingList_002.pdf"), "SEAL-2026-002")
create_bl(os.path.join(f2, "BillOfLading_002.pdf"), "SEAL-2026-999") # یہاں غلطی ہے!
print("[OK] Folder 2: One Failure (Seal Mismatch X13)")

print("\n[DONE] 6 PDFs generated successfully!")
