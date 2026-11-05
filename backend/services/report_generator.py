# File: backend/services/report_generator.py
# Purpose: PDF reports for AI Docs + Compliance (fpdf2 modern API)
# Version: 1.1.0
# Dependencies: fpdf2, datetime

import logging
from datetime import datetime, timezone

from fpdf import FPDF
from fpdf.enums import XPos, YPos

logger = logging.getLogger(__name__)

REPORT_VERSION = "1.0.0"


def _utc_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def _safe(v):
    if v is None:
        return "-"
    if isinstance(v, (list, tuple)):
        return ", ".join(str(x) for x in v)
    if isinstance(v, dict):
        import json
        return json.dumps(v, ensure_ascii=False)[:200]
    return str(v)


def _next_line(pdf, h=6, text="", border=0, align=""):
    pdf.cell(0, h, text, border, new_x=XPos.LMARGIN, new_y=YPos.NEXT, align=align)


class _Report(FPDF):
    def header(self):
        self.set_font("Helvetica", "B", 14)
        self.cell(0, 10, "ORBIT Trust Core", 0,
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
        self.set_font("Helvetica", "", 9)
        self.set_text_color(120, 120, 120)
        self.cell(0, 5, "AI Trade Report - " + _utc_str() + " (UTC)", 0,
                  new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
        self.set_text_color(0, 0, 0)
        self.ln(2)

    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 10,
                  "ORBIT v" + REPORT_VERSION + " - Page " + str(self.page_no()),
                  0, new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")


def _kv_table(pdf, rows):
    for k, v in rows:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(60, 6, str(k), 1,
                 new_x=XPos.RIGHT, new_y=YPos.TOP)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6, _safe(v), 1,
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _status_line(pdf, label, status):
    colors = {
        "CLEAR": (0, 128, 0), "PASS": (0, 128, 0), "MATCH": (200, 0, 0),
        "BLOCKED": (200, 0, 0), "FLAGGED": (200, 100, 0),
        "REVIEW": (200, 130, 0), "FAIL": (200, 0, 0),
    }
    c = colors.get(str(status).upper(), (0, 0, 0))
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(60, 6, label, 1,
             new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_text_color(*c)
    pdf.cell(0, 6, str(status), 1,
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_text_color(0, 0, 0)


def generate_ai_docs_report(result):
    if not isinstance(result, dict) or not result.get("ok"):
        raise ValueError("invalid_result")

    pdf = _Report()
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 12)
    _next_line(pdf, 8, "AI Docs - Document Analysis")
    pdf.ln(2)

    pdf.set_font("Helvetica", "B", 11)
    _next_line(pdf, 7, "Document")
    _kv_table(pdf, [
        ("File SHA-256", result.get("file_sha256", "-")),
        ("Document Type", result.get("doc_type", "-")),
        ("Raw Text Length", result.get("raw_text_length", "-")),
        ("Risk Band", result.get("risk_band", "-")),
    ])
    pdf.ln(2)

    pdf.set_font("Helvetica", "B", 11)
    _next_line(pdf, 7, "Validation")
    v = result.get("validation", {})
    _status_line(pdf, "Overall Validation", "PASS" if v.get("ok") else "FAIL")
    if v.get("errors"):
        pdf.set_font("Helvetica", "", 9)
        for e in v["errors"]:
            pdf.multi_cell(0, 5, "- " + str(e), 0,
                           new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    hs = result.get("hs_enrichment")
    if hs and hs.get("ok"):
        pdf.set_font("Helvetica", "B", 11)
        _next_line(pdf, 7, "HS Code Enrichment")
        _kv_table(pdf, [
            ("Normalized HS", hs.get("normalized")),
            ("Chapter", hs.get("chapter")),
            ("Chapter Desc", hs.get("chapter_description")),
            ("Section", hs.get("section")),
            ("Section Desc", hs.get("section_description")),
            ("Level", hs.get("level")),
        ])
        pdf.ln(2)

    pdf.set_font("Helvetica", "B", 11)
    _next_line(pdf, 7, "Extracted Fields (24)")
    fields = result.get("fields", {})
    _kv_table(pdf, sorted(fields.items()))
    pdf.ln(2)

    pdf.set_font("Helvetica", "B", 11)
    _next_line(pdf, 7, "Audit Chain")
    _status_line(pdf, "Chain Valid",
                 "PASS" if result.get("audit_chain_valid") else "FAIL")
    pdf.set_font("Helvetica", "", 8)
    for i, entry in enumerate(result.get("audit_chain", []), 1):
        line = "{}. {} | hash={}...".format(
            i, entry.get("action"), str(entry.get("hash", ""))[:16]
        )
        pdf.multi_cell(0, 5, line, 0,
                       new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    return bytes(pdf.output())


def generate_compliance_report(result):
    if not isinstance(result, dict):
        raise ValueError("invalid_result")

    pdf = _Report()
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 12)
    _next_line(pdf, 8, "Compliance Engine - 7 Checks")
    pdf.ln(2)

    _status_line(pdf, "Overall Status", result.get("overall", "REVIEW"))
    _kv_table(pdf, [
        ("Confidence", "{:.2f}%".format(float(result.get("confidence", 0.0)))),
        ("Total Checks", result.get("total_checks", 0)),
        ("Audit Valid", result.get("audit_chain_valid", False)),
    ])
    pdf.ln(3)

    checks = result.get("checks", {})
    for name, val in checks.items():
        pdf.set_font("Helvetica", "B", 11)
        _next_line(pdf, 6, name.replace("_", " ").title())
        if isinstance(val, dict):
            overall = val.get("overall") or val.get("status") or "REVIEW"
            _status_line(pdf, "  Overall", overall)
            for k, v in val.items():
                if k in ("overall", "status"):
                    continue
                pdf.set_font("Helvetica", "", 9)
                pdf.cell(60, 5, "  " + str(k), 1,
                         new_x=XPos.RIGHT, new_y=YPos.TOP)
                pdf.multi_cell(0, 5, _safe(v)[:200], 1,
                               new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(1)

    pdf.set_font("Helvetica", "B", 11)
    _next_line(pdf, 6, "Latest Audit Hash")
    pdf.set_font("Courier", "", 8)
    pdf.multi_cell(0, 5, str(result.get("latest_hash", "-")), 0,
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    return bytes(pdf.output())
