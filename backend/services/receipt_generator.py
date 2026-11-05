# File: backend/services/receipt_generator.py
# Purpose: PDF transaction receipt with fee breakdown
# Version: 1.0.0
# Dependencies: fpdf2

import hashlib
import logging
from datetime import datetime, timezone
from html import escape
from typing import Any

from fpdf import FPDF

logger = logging.getLogger(__name__)

CURRENCY_SYMBOLS = {
    "USD": "$", "PKR": "Rs", "AED": "AED", "EUR": "EUR",
    "GBP": "GBP", "CNY": "CNY", "SAR": "SAR",
}


def _fmt(cents: int, currency: str) -> str:
    sym = CURRENCY_SYMBOLS.get(currency, currency)
    return f"{sym} {cents / 100:,.2f}"


class ReceiptPDF(FPDF):
    def header(self):
        self.set_font("Helvetica", "B", 14)
        self.cell(0, 10, "ORBIT TRUST CORE", ln=True, align="C")
        self.set_font("Helvetica", "", 10)
        self.cell(0, 6, "Transaction Receipt", ln=True, align="C")
        self.ln(4)


def generate_receipt_pdf(
    tx: dict[str, Any],
    buyer: dict[str, Any],
    seller: dict[str, Any],
    escrow: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        pdf = ReceiptPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()

        tx_id = tx.get("id", "-")
        amount = int(tx.get("amount", 0))
        currency = tx.get("currency", "USD")
        fee = int(tx.get("release_fee_cents") or 0)
        net = int(tx.get("seller_net_cents") or (amount - fee))

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, f"Receipt ID: {tx_id}", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, f"Reference: {tx.get('reference_code', '-')}", ln=True)
        pdf.cell(0, 6, f"Issued: {datetime.now(timezone.utc).isoformat()}", ln=True)
        pdf.ln(2)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "1. Parties", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, f"Buyer:  {buyer.get('full_name') or '-'}", ln=True)
        pdf.cell(0, 6, f"Email:  {buyer.get('email') or '-'}", ln=True)
        pdf.cell(0, 6, f"Seller: {seller.get('full_name') or '-'}", ln=True)
        pdf.cell(0, 6, f"Email:  {seller.get('email') or '-'}", ln=True)
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "2. Amount Breakdown", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, f"Escrow Amount:    {_fmt(amount, currency)}", ln=True)
        pdf.cell(0, 6, f"Platform Fee:     {_fmt(fee, currency)} (0.30%)", ln=True)
        pdf.cell(0, 6, f"Net to Seller:    {_fmt(net, currency)}", ln=True)
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "3. Status & Milestones", ln=True)
        pdf.set_font("Helvetica", "", 9)
        for label, key in [
            ("Created", "created_at"), ("Accepted", "accepted_at"),
            ("Funded", "funded_at"), ("Shipped", "shipped_at"),
            ("Delivered", "delivered_at"), ("Released", "released_at"),
        ]:
            val = tx.get(key) or "-"
            pdf.cell(0, 5, f"{label:12s}: {val}", ln=True)
        pdf.cell(0, 5, f"Final Status: {tx.get('status', '-')}", ln=True)
        pdf.ln(3)

        if tx.get("description"):
            pdf.set_font("Helvetica", "B", 11)
            pdf.cell(0, 8, "4. Description", ln=True)
            pdf.set_font("Helvetica", "", 10)
            pdf.multi_cell(0, 6, str(tx["description"])[:800])
            pdf.ln(2)

        if tx.get("tracking_number"):
            pdf.set_font("Helvetica", "B", 11)
            pdf.cell(0, 8, "5. Tracking", ln=True)
            pdf.set_font("Helvetica", "", 10)
            pdf.cell(0, 6, f"Carrier: {tx.get('tracking_carrier') or '-'}", ln=True)
            pdf.cell(0, 6, f"Number:  {tx.get('tracking_number')}", ln=True)
            if tx.get("estimated_delivery_date"):
                pdf.cell(0, 6, f"ETA:     {tx.get('estimated_delivery_date')}", ln=True)
            pdf.ln(2)

        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 8, "6. Legal", ln=True)
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(0, 4,
            "ORBIT acts as an escrow agent only. We are not a party to the transaction. "
            "Disputes are resolved per ICC arbitration rules. Total liability is limited "
            "to fees paid in the last 12 months."
        )

        pdf_bytes = bytes(pdf.output())
        sha = hashlib.sha256(pdf_bytes).hexdigest()

        logger.info({"action": "generate_receipt", "transaction_id": tx_id,
                     "size": len(pdf_bytes)})
        return {"ok": True, "pdf_bytes": pdf_bytes, "sha256": sha}
    except Exception as exc:
        logger.error({"action": "generate_receipt", "error": str(exc),
                      "transaction_id": tx.get("id")})
        return {"ok": False, "error": "receipt_failed"}