# File: backend/services/totp_service.py
# Purpose: TOTP-based 2FA for admins (Google Authenticator compatible)
# Version: 1.0.0
# Dependencies: pyotp, qrcode

import base64
import io
import logging
from typing import Any

import pyotp
import qrcode

logger = logging.getLogger(__name__)

ISSUER = "ORBIT Trust Core"


def generate_secret() -> str:
    return pyotp.random_base32()


def build_provisioning_uri(email: str, secret: str) -> str:
    return pyotp.totp.TOTP(secret).provisioning_uri(name=email, issuer_name=ISSUER)


def qr_code_data_uri(uri: str) -> str:
    """Return a data: URI with QR code PNG (base64)."""
    img = qrcode.make(uri)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def verify_code(secret: str, code: str, valid_window: int = 1) -> bool:
    """Verify a 6-digit TOTP code. Allow +-1 window (30s)."""
    if not secret or not code:
        return False
    code = str(code).strip().replace(" ", "")
    if not code.isdigit() or len(code) != 6:
        return False
    try:
        totp = pyotp.TOTP(secret)
        return totp.verify(code, valid_window=valid_window)
    except Exception:
        return False