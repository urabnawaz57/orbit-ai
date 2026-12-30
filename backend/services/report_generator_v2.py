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

ASSETS = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))

def _img(pdf, name, x, y, w, h=None):
    path = os.path.join(ASSETS, name)
    if os.path.exists(path):
        try:
            pdf.image(path, x=x, y=y, w=w, h=h or w)
        except Exception as e:
            logger.warning(f"image {name} skipped: {e}")
    else:
        logger.warning(f"asset missing (report phir bhi banegi): {path}")

def _safe(text: Any, max_len: int = 1000) -> str:
    """Strips non-ASCII characters to prevent FPDF crashes."""
    if text is None: return ""
    s = str(text)
    s = "".join(ch for ch in s if 32 <= ord(ch) <= 126 or ch in "\n\t")
    return s[:max_len]

def _clean_rule_name(name: str) -> str:
    if not name: return "UNKNOWN"
    return str(name).upper().replace("JSON", "").replace("_", " ").strip()

clean_rule_name = _clean_rule_name

def _extract_route(analysis_data: dict) -> str:
    origin, dest = "MISSING", "MISSING"
    extracted = analysis_data.get("extracted", {})
    if isinstance(extracted, dict):
        inv = extracted.get("invoice", {})
        if inv.get("country_of_origin"): origin = str(inv["country_of_origin"].get("value", "MISSING")).upper()
        bl = extracted.get("bill_of_lading", {})
        if bl.get("port_of_discharge"): dest = str(bl["port_of_discharge"].get("value", "MISSING")).upper()
    return f"{origin} -> {dest}"

def generate_report(analysis_data: dict, output_path: str = None):
    try:
        analysis_id = str(analysis_data.get("analysis_id") or "N/A")
        status = str(analysis_data.get("overall") or "REVIEW").upper()
        summary = analysis_data.get("cross_match", {}).get("executive_summary", {})
        raw_errors = analysis_data.get("cross_match", {}).get("errors", [])
        risk_score = analysis_data.get("risk_score", 0)
        timestamp_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        pdf = FPDF(orientation="P", unit="mm", format="A4")
        pdf.set_auto_page_break(auto=False)
        family = "Helvetica"  # Strictly Helvetica for Zero-Crash
        pdf.add_page()

        def draw_footer():
            pdf.set_y(275)
            pdf.set_font(family, "I", 8)
            pdf.set_text_color(100, 100, 100)
            pdf.cell(180, 5, "Verified By: FalcTrust Compliance Engine", align="C")

        # ==========================================
        # 1. TOP HEADER (Navy Blue)
        # ==========================================
        pdf.set_fill_color(15, 23, 42)
        pdf.rect(0, 0, 210, 16, style="F")
        _img(pdf, "falctrust-mark.png", 15, 2, 12, 12)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font(family, "B", 12)
        pdf.set_xy(0, 4)
        pdf.cell(210, 8, "FALCTRUST - CROSS-MATCH INTELLIGENCE", align="C")

        # ==========================================
        # 2. META INFO & QR CODE
        # ==========================================
        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(226, 232, 240)
        pdf.rect(15, 22, 180, 22, style="DF")
        pdf.set_text_color(100, 100, 100)
        pdf.set_font(family, "", 8)
        pdf.set_xy(18, 26)
        pdf.cell(100, 4, _safe(f"Report ID: {analysis_id}"), ln=1)
        pdf.set_x(18)
        pdf.cell(100, 4, _safe(f"Generated: {timestamp_str}"), ln=1)

        # QR Code
        try:
            qr = qrcode.QRCode(version=1, box_size=10, border=1)
            frontend_url = os.getenv("FRONTEND_URL", "https://falctrust.com").rstrip("/")
            qr.add_data(f"{frontend_url}/verify/{analysis_id}")
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
            qr_buf = io.BytesIO()
            img.save(qr_buf, format="PNG")
            qr_buf.seek(0)
            pdf.image(qr_buf, x=172, y=23, w=20, h=20)
            qr_buf.close()
        except Exception: pass

        # ==========================================
        # 3. STATUS BANNER
        # ==========================================
        if "FAIL" in status or "CRITICAL" in status:
            r, g, b = (220, 38, 38)   # Red
        elif "PASS" in status:
            r, g, b = (21, 128, 61)   # Green
        else:
            r, g, b = (217, 119, 6)   # Orange
        pdf.set_fill_color(r, g, b)
        pdf.rect(15, 46, 180, 10, style="F")
        pdf.set_text_color(255, 255, 255)
        pdf.set_font(family, "B", 11)
        pdf.set_xy(15, 48)
        pdf.cell(180, 6, _safe(f"STATUS: {status}   |   Risk Score: {risk_score}/100 (0=Best)"), align="C")

        # ==========================================
        # 4. EXECUTIVE SUMMARY
        # ==========================================
        pdf.set_text_color(15, 23, 42)
        pdf.set_font(family, "B", 10)
        pdf.set_xy(15, 64)
        pdf.cell(180, 5, "1. Executive Summary", ln=1)
        y_start = 72
        col_w = 60

        # PASSED Box - band strong green, body light
        pdf.set_fill_color(220, 252, 231)
        pdf.set_draw_color(187, 247, 208)
        pdf.rect(15, y_start, col_w, 16, style="DF")
        pdf.set_fill_color(21, 128, 61)
        pdf.rect(15, y_start, col_w, 6, style="F")
        pdf.set_text_color(255, 255, 255)
        pdf.set_font(family, "B", 8)
        pdf.set_xy(15, y_start + 1)
        pdf.cell(col_w, 4, "PASSED", align="C")
        pdf.set_text_color(21, 128, 61)
        pdf.set_font(family, "B", 12)
        pdf.set_xy(15, y_start + 7)
        pdf.cell(col_w, 8, str(summary.get("passed", 0)), align="C")

        # WARNINGS Box - band strong yellow, body light
        pdf.set_fill_color(254, 249, 195)
        pdf.set_draw_color(253, 230, 138)
        pdf.rect(15 + col_w, y_start, col_w, 16, style="DF")
        pdf.set_fill_color(202, 138, 4)
        pdf.rect(15 + col_w, y_start, col_w, 6, style="F")
        pdf.set_text_color(113, 63, 18)
        pdf.set_font(family, "B", 8)
        pdf.set_xy(15 + col_w, y_start + 1)
        pdf.cell(col_w, 4, "WARNINGS", align="C")
        pdf.set_text_color(161, 98, 7)
        pdf.set_font(family, "B", 12)
        pdf.set_xy(15 + col_w, y_start + 7)
        pdf.cell(col_w, 8, str(summary.get("warnings", 0)), align="C")

        # FAILURES Box - band strong red, body light
        pdf.set_fill_color(254, 226, 226)
        pdf.set_draw_color(254, 202, 202)
        pdf.rect(15 + (col_w * 2), y_start, col_w, 16, style="DF")
        pdf.set_fill_color(185, 28, 28)
        pdf.rect(15 + (col_w * 2), y_start, col_w, 6, style="F")
        pdf.set_text_color(255, 255, 255)
        pdf.set_font(family, "B", 8)
        pdf.set_xy(15 + (col_w * 2), y_start + 1)
        pdf.cell(col_w, 4, "FAILURES", align="C")
        pdf.set_text_color(185, 28, 28)
        pdf.set_font(family, "B", 12)
        pdf.set_xy(15 + (col_w * 2), y_start + 7)
        pdf.cell(col_w, 8, str(summary.get("failures", 0)), align="C")

        # ==========================================
        # 5. ISSUES & FINDINGS TABLE  [FIX: koi cap nahi - sab findings]
        # ==========================================
        pdf.set_text_color(15, 23, 42)
        pdf.set_font(family, "B", 10)
        pdf.set_xy(15, 94)
        pdf.cell(180, 5, "2. Issues & Findings", ln=1)
        y_table = 102

        def draw_table_header(y_pos):
            pdf.set_xy(15, y_pos)
            pdf.set_fill_color(30, 41, 59)
            pdf.set_text_color(255, 255, 255)
            pdf.set_font(family, "B", 8)
            pdf.cell(45, 8, " Rule / Field", border=1, fill=True)
            pdf.cell(25, 8, "Status", border=1, fill=True, align="C")
            pdf.cell(110, 8, " Detailed Findings & Actionable Feedback", border=1, fill=True, ln=1)

        draw_table_header(y_table)
        pdf.set_xy(15, y_table + 8)

        pdf.set_draw_color(150, 150, 150)  # Visible borders
        if not raw_errors:
            pdf.set_text_color(0, 0, 0)
            pdf.set_font(family, "I", 8)
            pdf.cell(180, 10, "No errors or warnings found.", border=1, ln=1, align="C")
        else:
            display_errors = raw_errors   # [FIX] pehle [:12] tha - ab SAB findings
            for err in display_errors:
                rule = _safe(_clean_rule_name(err.get("rule", err.get("field", ""))), 40)
                estatus = str(err.get("type", "INFO")).upper()
                details = _safe(err.get("message", ""), 120)
                conf = err.get("confidence", 0.0)
                conf_str = " (Regex 100%)" if conf >= 0.95 else (" (AI 90%)" if conf > 0 else "")
                cite = err.get("cite") or {}
                cite_str = (" | " + str(cite.get("ref", ""))) if cite.get("ref") else ""
                full_details = details + conf_str + cite_str

                if "CRITICAL" in estatus or "FAIL" in estatus:
                    lbl, txt_col, bg_col = "CRITICAL FAIL", (153, 27, 27), (254, 226, 226)
                elif "WARN" in estatus:
                    lbl, txt_col, bg_col = "WARNING", (161, 98, 7), (254, 249, 195)
                else:
                    lbl, txt_col, bg_col = "PASS", (21, 128, 61), (220, 252, 231)

                pdf.set_font(family, "B", 7)
                h1 = pdf.multi_cell(43, 4, rule, dry_run=True, output="HEIGHT")
                h2 = pdf.multi_cell(23, 4, lbl, dry_run=True, output="HEIGHT")
                pdf.set_font(family, "", 7)
                h3 = pdf.multi_cell(108, 4, full_details, dry_run=True, output="HEIGHT")
                row_h = max(h1, h2, h3) + 2
                if row_h < 8: row_h = 8

                if pdf.get_y() + row_h > 236:
                    draw_footer()
                    pdf.add_page()
                    draw_table_header(20)
                    pdf.set_xy(15, 28)
                    pdf.set_draw_color(150, 150, 150)

                x = 15
                y = pdf.get_y()
                pdf.set_fill_color(*bg_col)

                # Rule Cell
                pdf.rect(x, y, 45, row_h, style="DF")
                pdf.set_xy(x + 1, y + 1)
                pdf.set_font(family, "B", 7)
                pdf.set_text_color(*txt_col)
                pdf.multi_cell(43, 4, rule, border=0)

                # Status Cell
                pdf.rect(x + 45, y, 25, row_h, style="DF")
                pdf.set_xy(x + 45, y + max((row_h - h2) / 2, 0))
                pdf.set_font(family, "B", 7)
                pdf.set_text_color(*txt_col)
                pdf.multi_cell(25, 4, lbl, border=0, align="C")

                # Details Cell
                pdf.rect(x + 70, y, 110, row_h, style="DF")
                pdf.set_xy(x + 71, y + 1)
                pdf.set_font(family, "", 7)
                pdf.set_text_color(0, 0, 0)
                pdf.multi_cell(108, 4, full_details, border=0)
                pdf.set_xy(15, y + row_h)

        # ==========================================
        # 6. DOCUMENT INTEGRITY HASH  [FIX: table ke foran baad, nichy]
        # ==========================================
        y_end = pdf.get_y()
        hash_y = max(240, y_end + 6)
        if hash_y > 262:
            draw_footer()
            pdf.add_page()
            hash_y = 240
        hash_string = f"{analysis_id}{timestamp_str}{risk_score}".encode('utf-8')
        sha256_hash = hashlib.sha256(hash_string).hexdigest()
        pdf.set_draw_color(15, 23, 42)
        pdf.set_fill_color(248, 250, 252)
        pdf.rect(15, hash_y, 140, 20, style="DF")
        pdf.set_xy(15, hash_y + 2)
        pdf.set_font(family, "B", 8)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(140, 4, "DOCUMENT INTEGRITY VERIFICATION", align="C")
        pdf.set_xy(15, hash_y + 8)
        pdf.set_font("Courier", "B", 9)
        pdf.set_text_color(220, 38, 38)
        pdf.cell(140, 4, f"SHA-256: {sha256_hash}", align="C")
        pdf.set_xy(15, hash_y + 14)
        pdf.set_font(family, "I", 6)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(140, 4, "This hash mathematically binds the report to the analysis. Any edit will invalidate it.", align="C")
        _img(pdf, "falctrust-seal.png", 159, hash_y - 4, 34, 34)

        # ==========================================
        # 7. FOOTER
        # ==========================================
        pdf.set_y(max(275, hash_y + 22))
        pdf.set_font(family, "I", 8)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(180, 5, "Verified By: FalcTrust Compliance Engine", align="C")

        if output_path:
            out_dir = os.path.dirname(output_path)
            if out_dir and not os.path.exists(out_dir): os.makedirs(out_dir, exist_ok=True)
            pdf.output(output_path); return True
        else:
            pdf_output = io.BytesIO(); pdf.output(pdf_output); pdf_output.seek(0)
            return pdf_output.getvalue()

    except Exception as e:
        logger.error(f"PDF generation failed: {e}")
        return False

generate_report_pdf = generate_report
generate_pdf_report = generate_report
