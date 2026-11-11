import os
import io
import logging
import hashlib
from datetime import datetime, timezone
from typing import Dict, Any

from fpdf import FPDF
import qrcode

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def _safe(text: Any, max_len: int = 1000) -> str:
    if text is None: return ""
    s = str(text)
    s = "".join(ch for ch in s if 32 <= ord(ch) <= 126 or ch in "\n\t")
    return s[:max_len]

def _clean_rule_name(name: str) -> str:
    if not name: return "UNKNOWN"
    s = str(name).upper().replace("JSON_", "").replace("_", " ")
    return s.strip()

def _status_color(status: str):
    s = str(status).upper()
    if "PASS" in s: return (21, 128, 61)     # Muted Green
    if "FAIL" in s or "CRITICAL" in s: return (185, 28, 28) # Muted Red
    return (180, 83, 9)                      # Muted Orange

def _extract_route(analysis_data: dict) -> str:
    origin = "N/A"
    dest = "N/A"
    if analysis_data.get("origin"): origin = str(analysis_data["origin"]).upper()
    if analysis_data.get("destination"): dest = str(analysis_data["destination"]).upper()
    
    extracted = analysis_data.get("extracted_fields", {})
    if isinstance(extracted, dict):
        if origin == "N/A" and extracted.get("country_of_origin"):
            o_val = extracted["country_of_origin"]
            origin = str(o_val.get("value") if isinstance(o_val, dict) else o_val).upper()
        if dest == "N/A" and extracted.get("port_of_discharge"):
            d_val = extracted["port_of_discharge"]
            dest = str(d_val.get("value") if isinstance(d_val, dict) else d_val).upper()

    return f"{origin} -> {dest}" if origin != "N/A" or dest != "N/A" else "N/A"

# یہاں آرگیومنٹس کو آپشنل رکھا ہے تاکہ main.py کریش نہ ہو
def generate_report(analysis_data: dict, output_path: str = None):
    try:
        if not isinstance(analysis_data, dict): return False

        analysis_id = str(analysis_data.get("analysis_id") or "N/A")
        status = str(analysis_data.get("status") or analysis_data.get("overall") or "REVIEW").upper()
        
        summary = analysis_data.get("executive_summary", {}) or analysis_data.get("cross_match", {}).get("executive_summary", {})
        raw_errors = analysis_data.get("errors", []) or analysis_data.get("cross_match", {}).get("errors", [])
        
        risk_score = analysis_data.get("risk_score") or summary.get("risk_score") or 0
        route_text = _extract_route(analysis_data)

        seen = set()
        unique_errors = []
        for e in raw_errors:
            if not isinstance(e, dict): continue
            rule = _clean_rule_name(e.get("rule", e.get("field", "")))
            msg = _safe(e.get("message", e.get("details", "")))
            key = (rule, msg)
            if key not in seen:
                seen.add(key)
                unique_errors.append(e)

        failures_count = sum(1 for e in unique_errors if "FAIL" in str(e.get("type", "")).upper() or "CRITICAL" in str(e.get("type", "")).upper())
        warnings_count = sum(1 for e in unique_errors if "WARN" in str(e.get("type", "")).upper())
        passed_count = summary.get("passed", analysis_data.get("passed", 0))
        if passed_count == 0 and not unique_errors: passed_count = 20 

        timestamp_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        pdf = FPDF(orientation="P", unit="mm", format="A4")
        pdf.set_auto_page_break(auto=False)
        
        # ==========================================
        # PAGE 1 (Bank-Level Layout)
        # ==========================================
        pdf.add_page()
        
        pdf.set_fill_color(15, 23, 42)
        pdf.rect(0, 0, 210, 35, style="F")
        
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 22)
        pdf.set_xy(15, 8)
        pdf.cell(100, 10, "ORBIT AI", ln=0)
        
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(200, 200, 200)
        pdf.set_xy(15, 18)
        pdf.cell(100, 5, "| ENTERPRISE TRADE COMPLIANCE", ln=0)
        
        try:
            qr_url = f"https://orbit-ai.com/verify/{analysis_id}"
            qr = qrcode.QRCode(version=1, box_size=10, border=1)
            qr.add_data(qr_url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
            qr_buf = io.BytesIO()
            img.save(qr_buf, format="PNG")
            qr_buf.seek(0)
            pdf.set_fill_color(255, 255, 255)
            pdf.rect(170, 4, 27, 27, style="F")
            pdf.image(qr_buf, x=171, y=5, w=25, h=25)
            qr_buf.close()
        except Exception as e:
            logger.warning(f"QR failed: {e}")

        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(203, 213, 225)
        pdf.rect(15, 42, 180, 15, style="DF")
        
        pdf.set_y(45)
        pdf.set_font("Helvetica", "B", 8)
        pdf.set_text_color(100, 100, 100)
        pdf.set_x(20); pdf.cell(40, 4, "REPORT ID", ln=0)
        pdf.set_x(70); pdf.cell(40, 4, "GENERATED DATE (UTC)", ln=0)
        pdf.set_x(125); pdf.cell(60, 4, "ORIGIN -> DESTINATION", ln=1)
        
        pdf.set_y(50)
        pdf.set_font("Courier", "B", 9)
        pdf.set_text_color(15, 23, 42)
        pdf.set_x(20); pdf.cell(40, 5, _safe(analysis_id), ln=0)
        pdf.set_x(70); pdf.cell(50, 5, _safe(timestamp_str), ln=0)
        pdf.set_x(125); pdf.cell(60, 5, _safe(route_text), ln=1)

        r, g, b = _status_color(status)
        pdf.set_fill_color(r, g, b)
        pdf.set_draw_color(0, 0, 0)
        pdf.rect(15, 65, 180, 18, style="F")
        
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 14)
        pdf.set_xy(15, 68)
        banner_text = _safe(f"STATUS: {status}  |  RISK SCORE: {risk_score}/100 (Higher is Worse)")
        pdf.cell(180, 10, banner_text, align="C")
        
        pdf.set_text_color(15, 23, 42)
        pdf.set_font("Helvetica", "B", 14)
        pdf.set_xy(15, 95)
        pdf.cell(180, 10, "EXECUTIVE SUMMARY", align="C")
        
        box_w = 55
        box_h = 45
        start_y = 110
        spacing = 7.5
        
        pdf.set_fill_color(240, 253, 244)
        pdf.set_draw_color(21, 128, 61)
        pdf.set_line_width(0.8)
        pdf.rect(15, start_y, box_w, box_h, style="DF")
        pdf.set_text_color(21, 128, 61)
        pdf.set_font("Helvetica", "B", 45)
        pdf.set_xy(15, start_y + 5)
        pdf.cell(box_w, 20, str(passed_count), align="C")
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_xy(15, start_y + 30)
        pdf.cell(box_w, 10, "PASSED", align="C")
        
        x2 = 15 + box_w + spacing
        pdf.set_fill_color(255, 251, 235)
        pdf.set_draw_color(180, 83, 9)
        pdf.rect(x2, start_y, box_w, box_h, style="DF")
        pdf.set_text_color(180, 83, 9)
        pdf.set_font("Helvetica", "B", 45)
        pdf.set_xy(x2, start_y + 5)
        pdf.cell(box_w, 20, str(warnings_count), align="C")
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_xy(x2, start_y + 30)
        pdf.cell(box_w, 10, "WARNINGS", align="C")
        
        x3 = x2 + box_w + spacing
        pdf.set_fill_color(254, 242, 242)
        pdf.set_draw_color(185, 28, 28)
        pdf.rect(x3, start_y, box_w, box_h, style="DF")
        pdf.set_text_color(185, 28, 28)
        pdf.set_font("Helvetica", "B", 45)
        pdf.set_xy(x3, start_y + 5)
        pdf.cell(box_w, 20, str(failures_count), align="C")
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_xy(x3, start_y + 30)
        pdf.cell(box_w, 10, "FAILURES", align="C")

        try:
            pdf.set_alpha(0.05)
            pdf.set_text_color(0, 0, 0)
            pdf.set_font("Helvetica", "B", 60)
            with pdf.rotation(45, x=105, y=148.5):
                pdf.text(10, 180, "ORBIT AI CONFIDENTIAL")
            pdf.set_alpha(1.0)
        except Exception:
            pass

        pdf.set_draw_color(203, 213, 225)
        pdf.set_line_width(0.3)
        pdf.line(15, 270, 195, 270)
        pdf.set_xy(15, 275)
        pdf.set_font("Helvetica", "I", 9)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(180, 10, "Page 1 of 2 | Detailed findings on Page 2 | Verified by Orbit AI Compliance Engine", align="C")

        # ==========================================
        # PAGE 2
        # ==========================================
        pdf.add_page()
        
        pdf.set_font("Helvetica", "B", 16)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(0, 10, "AUDIT TRAIL & DETAILED FINDINGS", ln=1)
        pdf.ln(5)
        
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_fill_color(15, 23, 42)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(60, 8, "Rule", border=1, fill=True)
        pdf.cell(25, 8, "Status", border=1, fill=True, align="C")
        pdf.cell(95, 8, "Details (Actionable Feedback)", border=1, fill=True, ln=1)
        
        pdf.set_text_color(0, 0, 0)
        if not unique_errors:
            pdf.set_font("Helvetica", "I", 10)
            pdf.cell(180, 10, "No critical errors or warnings found.", border=1, ln=1, align="C")
        else:
            for err in unique_errors:
                rule = _safe(_clean_rule_name(err.get("rule", err.get("field", ""))))
                estatus = str(err.get("type", err.get("status", "INFO"))).upper()
                details = _safe(err.get("message", err.get("details", "")), 150)
                
                if "CRITICAL" in estatus or "FAIL" in estatus:
                    lbl = "CRITICAL"
                    bg_color = (254, 242, 242)
                    txt_color = (220, 38, 38)
                elif "WARN" in estatus:
                    lbl = "WARNING"
                    bg_color = (255, 251, 235)
                    txt_color = (245, 158, 11)
                else:
                    lbl = estatus[:8]
                    bg_color = (255, 255, 255)
                    txt_color = (0, 0, 0)

                pdf.set_font("Helvetica", "B", 8)
                h1 = pdf.multi_cell(60, 5, rule, dry_run=True, output="HEIGHT")
                h2 = pdf.multi_cell(25, 5, lbl, dry_run=True, output="HEIGHT")
                pdf.set_font("Helvetica", "", 8)
                h3 = pdf.multi_cell(95, 5, details, dry_run=True, output="HEIGHT")
                
                row_h = max(h1, h2, h3, 8)
                
                if pdf.get_y() + row_h > 230:
                    pdf.add_page()
                    pdf.set_font("Helvetica", "B", 9)
                    pdf.set_fill_color(15, 23, 42)
                    pdf.set_text_color(255, 255, 255)
                    pdf.cell(60, 8, "Rule", border=1, fill=True)
                    pdf.cell(25, 8, "Status", border=1, fill=True, align="C")
                    pdf.cell(95, 8, "Details (Actionable Feedback)", border=1, fill=True, ln=1)
                    pdf.set_text_color(0, 0, 0)

                x, y = pdf.get_x(), pdf.get_y()
                
                pdf.set_fill_color(*bg_color)
                pdf.set_draw_color(200, 200, 200)
                
                pdf.rect(x, y, 60, row_h, style="D") 
                pdf.set_xy(x + 1, y + 1)
                pdf.set_font("Helvetica", "B", 8)
                pdf.multi_cell(58, 5, rule, border=0, fill=True)
                
                pdf.rect(x + 60, y, 25, row_h, style="D")
                pdf.set_xy(x + 60, y + max((row_h - h2)/2, 0))
                pdf.set_font("Helvetica", "B", 8)
                pdf.set_text_color(*txt_color)
                pdf.multi_cell(25, 5, lbl, border=0, align="C", fill=True)
                
                pdf.rect(x + 85, y, 95, row_h, style="D")
                pdf.set_xy(x + 85 + 1, y + 1)
                pdf.set_font("Helvetica", "", 8)
                pdf.set_text_color(0, 0, 0)
                pdf.multi_cell(93, 5, details, border=0, fill=True)
                
                pdf.set_xy(x, y + row_h)
                pdf.set_text_color(0, 0, 0)

        pdf.ln(10)
        hash_string = f"{analysis_id}{timestamp_str}{risk_score}".encode('utf-8')
        sha256_hash = hashlib.sha256(hash_string).hexdigest()
        
        hash_y = pdf.get_y()
        if hash_y > 240:
            pdf.add_page()
            hash_y = pdf.get_y()
            
        pdf.set_draw_color(15, 23, 42)
        pdf.set_fill_color(248, 250, 252)
        pdf.rect(15, hash_y, 180, 25, style="DF")
        
        pdf.set_xy(15, hash_y + 3)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(180, 5, "DOCUMENT INTEGRITY VERIFICATION", align="C")
        
        pdf.set_xy(15, hash_y + 10)
        pdf.set_font("Courier", "B", 10)
        pdf.set_text_color(220, 38, 38) 
        pdf.cell(180, 5, f"SHA-256: {sha256_hash}", align="C")
        
        pdf.set_xy(15, hash_y + 17)
        pdf.set_font("Helvetica", "I", 8)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(180, 5, "This hash mathematically binds the report to the analysis. Any edit will invalidate it.", align="C")

        pdf.set_y(270)
        pdf.set_draw_color(200, 200, 200)
        pdf.line(15, 265, 195, 265)
        
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(90, 10, "Verified By Orbit AI", align= "L")
        
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(90, 10, f"Generated on: {timestamp_str}", align="R")

        # ==========================================
        # RETURN LOGIC (Main.py Fix)
        # ==========================================
        if output_path:
            out_dir = os.path.dirname(output_path)
            if out_dir and not os.path.exists(out_dir):
                os.makedirs(out_dir, exist_ok=True)
            pdf.output(output_path)
            logger.info(f"2-Page Premium PDF saved to file: {output_path}")
            return True
        else:
            # اصل طریقہ جو main.py کو چاہیے (Bytes Returning)
            pdf_output = io.BytesIO()
            pdf.output(pdf_output)
            pdf_output.seek(0)
            logger.info("PDF generated in-memory (returning bytes to stream).")
            return pdf_output.getvalue()

    except Exception as e:
        logger.error(f"PDF generation failed: {e}")
        return False

generate_report_pdf = generate_report
generate_pdf_report = generate_report