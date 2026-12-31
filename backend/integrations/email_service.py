# File: backend/integrations/email_service.py
# Purpose: Transactional emails via Resend
# Version: 1.4.0
import asyncio, logging, re, os
from datetime import datetime, timezone
from html import escape
from typing import Any
import resend
from backend.config import settings

logger = logging.getLogger(__name__)
EMAIL_TIMEOUT_SECONDS = 10
EMAIL_MAX_RETRIES = 3
EMAIL_RETRY_DELAY_SECONDS = 1.5
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

def _log(level, action, message, user_id=None):
    getattr(logger, level, logger.info)({"timestamp": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id or "system", "action": action, "message": message})

def _validate_email(email):
    if not isinstance(email, str) or not email.strip(): raise ValueError("email required")
    if not EMAIL_REGEX.match(email): raise ValueError(f"invalid email format: {email}")

def _fmt_amount(cents, currency): return f"{cents/100:.2f} {escape(currency)}"

def _wrap(title, body):
    t = escape(title)
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{t}</title></head>
<body style="font-family:Arial,sans-serif;background:#f7f7f8;padding:24px;">
<div style="max-width:600px;margin:auto;background:#fff;border-radius:8px;padding:24px;">
<h2 style="color:#111;">{t}</h2>{body}<hr style="border:none;border-top:1px solid #eee;margin:24px 0;">
<p style="font-size:12px;color:#64748b;">FalcTrust Support · <a href="mailto:support@falctrust.com" style="color:#0369a1;">support@falctrust.com</a></p>
</div></body></html>"""

async def _send(to, subject, html, action, user_id=None):
    try: _validate_email(to)
    except ValueError as exc: _log("error", action, f"validation: {exc}", user_id); return {"ok": False, "error": str(exc)}
    if not settings.RESEND_API_KEY:
        _log("warning", action, "missing RESEND_API_KEY", user_id); return {"ok": False, "error": "missing_api_key"}
    resend.api_key = settings.RESEND_API_KEY
    sender = os.getenv("MAIL_FROM") or os.getenv("FROM_EMAIL") or settings.MAIL_FROM
    payload = {"from": sender, "to": [to], "subject": subject, "html": html}
    last = None
    for attempt in range(1, EMAIL_MAX_RETRIES + 1):
        try:
            r = await asyncio.wait_for(asyncio.to_thread(resend.Emails.send, payload), timeout=EMAIL_TIMEOUT_SECONDS)
            _log("info", action, f"sent to {to} (try {attempt})", user_id); return {"ok": True, "result": r}
        except asyncio.TimeoutError: last = f"timeout"; _log("error", action, f"timeout try {attempt}", user_id)
        except Exception as exc: last = str(exc); _log("error", action, f"try {attempt}: {exc}", user_id)
        if attempt < EMAIL_MAX_RETRIES: await asyncio.sleep(EMAIL_RETRY_DELAY_SECONDS * attempt)
    return {"ok": False, "error": last}

async def send_welcome(to_email, full_name, user_id):
    s = "Welcome to FalcTrust"
    return await _send(to_email, s, _wrap(s, f"<p>Hi {escape(full_name)},</p><p>Your account is created.</p>"), "send_welcome", user_id)

async def send_verification_email(to_email, full_name, user_id, verification_link):
    if not verification_link or not verification_link.strip(): return {"ok": False, "error": "invalid_link"}
    s = "Verify your FalcTrust email"; safe = escape(verification_link)
    body = f"<p>Hi {escape(full_name)},</p><p>Click to verify:</p><p style='margin:24px 0;'><a href='{safe}' style='background:#111;color:#fff;padding:12px 20px;border-radius:6px;text-decoration:none;'>Verify Email</a></p><p style='font-size:12px;color:#666;word-break:break-all;'>{safe}</p>"
    return await _send(to_email, s, _wrap(s, body), "send_verification_email", user_id)

async def send_admin_notification(to_email, subject, message):
    body = f"<p>{escape(str(message))}</p>"
    return await _send(to_email, subject, _wrap(subject, body), "send_admin_notification")

async def send_payment_decision(to_email, full_name, plan_name, credits, approved):
    status = "approved" if approved else "not approved"
    title = "Payment approved — credits added" if approved else "Payment review update"
    body = (
        f"<p>Hello {escape(full_name or 'there')},</p>"
        f"<p>Your payment request for <b>{escape(plan_name)}</b> was {status}.</p>"
        + (f"<p><b>{int(credits):,} credits</b> have been added to your balance. "
           "Credits never expire and each credit covers one document page.</p>" if approved
           else "<p>Please contact FalcTrust Support if you need more information.</p>")
    )
    return await _send(to_email, title, _wrap(title, body), "send_payment_decision")

async def send_support_reply(to_email, full_name, reply_body):
    title = "FalcTrust Support replied"
    body = (
        f"<p>Hello {escape(full_name or 'there')},</p>"
        f"<p>{escape(reply_body)}</p>"
        "<p>Reply in your FalcTrust workspace if you need further help.</p>"
    )
    return await _send(to_email, title, _wrap(title, body), "send_support_reply")

async def send_seller_invitation(to_email, seller_name, buyer_name, transaction_id, amount_cents, currency, view_link, seller_user_id):
    s = "New escrow transaction â€” action required"; safe = escape(view_link)
    body = f"<p>Hi {escape(seller_name)},</p><p><b>{escape(buyer_name)}</b> wants to start an escrow with you.</p><ul><li><b>Ref:</b> {escape(transaction_id)}</li><li><b>Amount:</b> {_fmt_amount(amount_cents, currency)}</li></ul><p><a href='{safe}' style='background:#111;color:#fff;padding:12px 20px;border-radius:6px;text-decoration:none;'>View & Accept</a></p>"
    return await _send(to_email, s, _wrap(s, body), "send_seller_invitation", seller_user_id)

async def send_invitation_to_register(to_email, buyer_name, amount_cents, currency, register_link, invitation_id):
    s = f"You've been invited to escrow {_fmt_amount(amount_cents, currency)}"; safe = escape(register_link)
    body = f"<p>Hi,</p><p><b>{escape(buyer_name)}</b> wants to start an escrow with you for <b>{_fmt_amount(amount_cents, currency)}</b>.</p><p>You need to register and verify your email to accept:</p><p style='margin:24px 0;'><a href='{safe}' style='background:#111;color:#fff;padding:12px 20px;border-radius:6px;text-decoration:none;'>Register & View</a></p><p style='font-size:12px;color:#666;word-break:break-all;'>{safe}</p><p style='font-size:12px;color:#666;'>Invitation expires in 7 days.</p>"
    return await _send(to_email, s, _wrap(s, body), "send_invitation_to_register", invitation_id)

async def send_transaction_update(to_email, user_id, transaction_id, status, amount_cents, currency):
    s = f"Transaction {escape(status.title())}"
    body = f"<p>Tx <b>{escape(transaction_id)}</b> â€” <b>{escape(status)}</b></p><p>{_fmt_amount(amount_cents, currency)}</p>"
    return await _send(to_email, s, _wrap(s, body), "send_transaction_update", user_id)

async def send_escrow_notification(to_email, user_id, transaction_id, escrow_status, amount_cents, currency):
    s = f"Escrow {escape(escrow_status.title())}"
    body = f"<p>Escrow for <b>{escape(transaction_id)}</b> is now <b>{escape(escrow_status)}</b>.</p><p>{_fmt_amount(amount_cents, currency)}</p>"
    return await _send(to_email, s, _wrap(s, body), "send_escrow_notification", user_id)

async def send_contract_ready(to_email, user_id, transaction_id, contract_id, pdf_url):
    s = "Your contract is ready"; safe = escape(pdf_url)
    body = f"<p>Contract for <b>{escape(transaction_id)}</b> ready.</p><p><a href='{safe}'>Download PDF</a></p>"
    return await _send(to_email, s, _wrap(s, body), "send_contract_ready", user_id)

def send_email_alert(email, analysis_id, errors):
    import os, resend
    try:
        api_key = os.getenv("RESEND_API_KEY")
        if not api_key: return
        resend.api_key = api_key
        
        error_html = "".join([f"<li><b>{e['field']}</b>: {e['message']}</li>" for e in errors])
        html = f"""
        <h2>Critical Error Found in {analysis_id}</h2>
        <p>A critical error was found in your uploaded document. Please review:</p>
        <ul>{error_html}</ul>
        <p><a href="https://orbit-trust-core.vercel.app/ai-docs">Click here to review</a></p>
        """
        resend.Emails.send({
            "from": "alerts@resend.dev",
            "to": email,
            "subject": f"Critical Error in {analysis_id}",
            "html": html
        })
    except Exception as e:
        print(f"Email failed: {e}")
