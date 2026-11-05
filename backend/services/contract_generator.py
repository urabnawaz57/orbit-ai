# File: backend/services/contract_generator.py
# Purpose: Generate PDF contract with ICC arbitration + legal disclaimer
# Version: 1.0.0
# Dependencies: fpdf2, backend.config

import hashlib
import io
import logging
import re
from datetime import datetime, timezone
from html import escape
from typing import Any

from fpdf import FPDF

logger = logging.getLogger(__name__)

CURRENCY_SYMBOLS = {
    "USD": "$", "PKR": "Rs", "AED": "AED", "EUR": "EUR",
    "GBP": "GBP", "CNY": "CNY", "SAR": "SAR",
}

LEGAL_NOTICE = (
    "ORBIT acts as an escrow agent ONLY. The sale agreement is between buyer "
    "and seller. ORBIT is NOT a party to the transaction. Any dispute shall be "
    "resolved per ICC arbitration rules. ORBIT does not provide legal advice. "
    "This document is auto-generated and is a DRAFT until signed by both parties. "
    "Total liability is limited to fees paid in the last 12 months."
)


def _log(level: str, action: str, message: str,
         transaction_id: str | None = None) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": "system",
        "transaction_id": transaction_id or "-",
        "action": action,
        "message": message,
    }
    getattr(logger, level, logger.info)(entry)


def _sanitize(text: str | None, max_len: int = 500) -> str:
    if not text:
        return "-"
    cleaned = re.sub(r"[\x00-\x1f\x7f]", " ", str(text))
    return cleaned.strip()[:max_len] or "-"


def _format_amount(cents: int, currency: str) -> str:
    symbol = CURRENCY_SYMBOLS.get(currency, currency)
    return f"{symbol} {cents / 100:,.2f}"


class ContractPDF(FPDF):
    def header(self):
        self.set_font("Helvetica", "B", 14)
        self.cell(0, 10, "ORBIT TRUST CORE", ln=True, align="C")
        self.set_font("Helvetica", "", 10)
        self.cell(0, 6, "Escrow Agreement (Draft)", ln=True, align="C")
        self.ln(4)


def generate_contract_pdf(
    transaction: dict[str, Any],
    buyer: dict[str, Any],
    seller: dict[str, Any],
) -> dict[str, Any]:
    """Generate PDF bytes + SHA-256 for a transaction."""
    try:
        pdf = ContractPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()

        tx_id = transaction.get("id", "-")
        amount = transaction.get("amount", 0)
        currency = transaction.get("currency", "USD")

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, f"Contract ID: {_sanitize(tx_id, 60)}", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, f"Generated: {datetime.now(timezone.utc).isoformat()}", ln=True)
        pdf.ln(2)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "1. Parties", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, f"Buyer:  {_sanitize(buyer.get('full_name'), 120)}", ln=True)
        pdf.cell(0, 6, f"Email:  {_sanitize(buyer.get('email'), 120)}", ln=True)
        pdf.cell(0, 6, f"Seller: {_sanitize(seller.get('full_name'), 120)}", ln=True)
        pdf.cell(0, 6, f"Email:  {_sanitize(seller.get('email'), 120)}", ln=True)
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "2. Amount", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, f"Escrow Amount: {_format_amount(amount, currency)}", ln=True)
        pdf.cell(0, 6, f"Platform Fee:  0.30% (deducted on release)", ln=True)
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "3. Description", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6, _sanitize(transaction.get("description"), 800))
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "4. Delivery", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, f"Tracking Number:  {_sanitize(transaction.get('tracking_number'), 100)}", ln=True)
        pdf.cell(0, 6, f"Carrier:          {_sanitize(transaction.get('tracking_carrier'), 100)}", ln=True)
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "5. Milestones", ln=True)
        pdf.set_font("Helvetica", "", 9)
        for label, key in [
            ("Accepted", "accepted_at"),
            ("Funded", "funded_at"),
            ("Shipped", "shipped_at"),
            ("Delivered", "delivered_at"),
            ("Released", "released_at"),
        ]:
            pdf.cell(0, 5, f"{label:12s}: {_sanitize(transaction.get(key), 40)}", ln=True)
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "6. Arbitration", ln=True)
        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(0, 5, transaction.get("arbitration_clause") or
                       "Any dispute shall be resolved per ICC arbitration rules.")
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "7. Legal Notice", ln=True)
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(0, 4, LEGAL_NOTICE)
        pdf.ln(6)

        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "8. Signatures", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 10, "Buyer:  _______________________  Date: __________", ln=True)
        pdf.cell(0, 10, "Seller: _______________________  Date: __________", ln=True)

        pdf_bytes = bytes(pdf.output())
        sha256 = hashlib.sha256(pdf_bytes).hexdigest()

        _log("info", "generate_contract_pdf", f"PDF generated ({len(pdf_bytes)} bytes)", tx_id)
        return {"ok": True, "pdf_bytes": pdf_bytes, "sha256": sha256}
    except Exception as exc:
        _log("error", "generate_contract_pdf", f"unexpected: {exc}",
             transaction.get("id"))
        return {"ok": False, "error": "pdf_generation_failed"}