# File: backend/services/report_generator_v2.py
import os
import logging
from datetime import datetime, timezone
from fpdf import FPDF
import qrcode
import io
import math

logger = logging.getLogger(__name__)

def _safe(text, max_len=800):
    if text is None: return ""
    s = str(text)
    s = "".join(ch for ch in s if 32 <= ord(ch) <= 126 or ch in "\n\t")
    return s[:max_len]

class PDFReport(FPDF):
    def header(self):
        self.set_fill_color(15, 23, 42)
        self.rect(0, 0, 210, 25, "F")
        self.set_y(8)
        self.set_font("Helvetica", "B", 16)
        self.set_text_color(255, 255, 255)
        self.cell(0, 10, "ORBIT AI - ENTERPRISE TRADE COMPLIANCE", align="C")
        
    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(128)
        self.cell(0, 10, f"Page {self.page_no()} of {{nb}} | CONFIDENTIAL - ORBIT AI", align="C")

def generate_qr(data):
    qr = qrcode.QRCode(version=1, box_size=8, border=1)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf

def generate_report_pdf(analysis_data, output_path):
    try:
        pdf = PDFReport(orientation="P", unit="mm", format="A4")
        pdf.alias_nb_pages()
        pdf.add_page()

        analysis_id = str(analysis_data.get("analysis_id") or "N/A")
        status = str(analysis_data.get("status") or "REVIEW").upper()
        
        cross_match = analysis_data.get("cross_match", {})
        errors = cross_match.get("errors", [])
        
        passed_count = 0
        warnings_count = 0
        failures_count = 0
        
        for err in errors:
            st = str(err.get("type", err.get("status", "WARNING"))).upper()
            if "CRITICAL" in st or "FAIL" in st: failures_count += 1
            elif "WARN" in st: warnings_count += 1
            else: passed_count += 1
            
        summary = cross_match.get("executive_summary", {})
        passed_count = max(summary.get("passed", 0), passed_count)
        risk_score = analysis_data.get("risk_score", summary.get("risk_score", 0))

        qr_buf = generate_qr(f"ID:{analysis_id}|Score:{risk_score}")
        pdf.image(qr_buf, x=175, y=30, w=20, h=20)

        pdf.set_y(32)
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(0, 5, f"Report ID: {analysis_id}", ln=1)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        pdf.cell(0, 5, f"Generated: {ts}", ln=1)
        pdf.ln(10)

        if failures_count > 0:
            pdf.set_fill_color(220, 38, 38) 
            status_text = "STATUS: CRITICAL_FAIL"
        elif warnings_count > 0:
            pdf.set_fill_color(245, 158, 11) 
            status_text = "STATUS: REVIEW REQUIRED"
        else:
            pdf.set_fill_color(16, 185, 129) 
            status_text = "STATUS: PASS / CLEARED"
            
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 12, f"{status_text}   |   Risk Score: {risk_score}/100 (0=Best)", ln=1, align="C", fill=True)
        pdf.ln(8)

        pdf.set_text_color(0, 0, 0)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "1. Executive Summary", ln=1)
        col_w = 190 / 3
        
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_fill_color(16, 185, 129); pdf.cell(col_w, 8, "PASSED", border=1, align="C", fill=True)
        pdf.set_fill_color(245, 158, 11); pdf.cell(col_w, 8, "WARNINGS", border=1, align="C", fill=True)
        pdf.set_fill_color(220, 38, 38); pdf.cell(col_w, 8, "FAILURES", border=1, align="C", fill=True, ln=1)
        
        pdf.set_font("Helvetica", "", 12)
        pdf.cell(col_w, 10, str(passed_count), border=1, align="C")
        pdf.cell(col_w, 10, str(warnings_count), border=1, align="C")
        pdf.cell(col_w, 10, str(failures_count), border=1, align="C", ln=1)
        pdf.ln(10)

        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "2. Issues & Findings", ln=1)
        
        pdf.set_fill_color(15, 23, 42); pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(40, 8, "Rule / Field", border=1, fill=True)
        pdf.cell(25, 8, "Status", border=1, fill=True)
        pdf.cell(125, 8, "Detailed Findings & Actionable Feedback", border=1, fill=True, ln=1)
        
        if not errors:
            pdf.set_text_color(0, 0, 0); pdf.set_font("Helvetica", "", 9)
            pdf.cell(190, 10, "No critical errors found. Document is compliant.", border=1, ln=1, align="C")
        else:
            for err in errors:
                rule = _safe(err.get("rule", err.get("field", "General")), 35)
                estatus = _safe(err.get("type", err.get("status", "WARNING")).upper(), 15)
                details = _safe(err.get("message", err.get("details", "")), 300)
                
                # Determine row color
                if "CRITICAL" in estatus or "FAIL" in estatus:
                    pdf.set_fill_color(254, 226, 226) 
                    pdf.set_text_color(153, 27, 27)
                    row_color = True
                elif "WARN" in estatus:
                    pdf.set_fill_color(254, 243, 199) 
                    pdf.set_text_color(146, 64, 14)
                    row_color = True
                else:
                    pdf.set_fill_color(255, 255, 255)
                    pdf.set_text_color(0, 0, 0)
                    row_color = False
                
                # --- DYNAMIC ROW HEIGHT CALCULATION ---
                pdf.set_font("Helvetica", "", 8)
                string_width = pdf.get_string_width(details)
                # 125 is column width, minus 2 for padding
                num_lines = math.ceil(string_width / 123)
                if num_lines < 1: num_lines = 1
                row_height = max(8, num_lines * 8)
                
                x = pdf.get_x()
                y = pdf.get_y()
                
                # Draw Rule Cell
                pdf.set_font("Helvetica", "B", 8)
                pdf.cell(40, row_height, rule, border=1, fill=row_color)
                
                # Draw Status Cell
                pdf.cell(25, row_height, estatus, border=1, align="C", fill=row_color)
                
                # Draw Details Cell
                pdf.set_font("Helvetica", "", 8)
                if "FAIL" in estatus or "WARN" in estatus:
                    pdf.set_text_color(0,0,0) # Keep details text readable black
                    
                pdf.multi_cell(125, 8, details, border=1, fill=row_color, align="L")
                
                # Force Y cursor to the calculated row height for perfect alignment
                pdf.set_xy(x, y + row_height)

        pdf.ln(15)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(0, 0, 0)
        pdf.cell(0, 5, "Verified By: Orbit AI Compliance Engine", ln=1)
        
        out_dir = os.path.dirname(output_path)
        if out_dir and not os.path.exists(out_dir): os.makedirs(out_dir, exist_ok=True)
        pdf.output(output_path)
        return True
    except Exception as e:
        logger.error(f"PDF generation failed: {e}")
        return False
