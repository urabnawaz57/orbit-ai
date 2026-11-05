# File: backend/scripts/seed_admin.py
# Purpose: Create or promote an admin user (idempotent)
# Version: 1.0.0
# Dependencies: passlib, backend.config, backend.db

import os
import re
import sys
from datetime import datetime, timezone

from passlib.context import CryptContext

from backend.db.supabase_client import get_supabase

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
BCRYPT_MAX_BYTES = 72


def _fail(msg: str) -> None:
    print(f"ERROR: {msg}")
    sys.exit(1)


def main() -> None:
    args = sys.argv[1:]
    email = (args[0] if len(args) > 0 else os.getenv("ADMIN_EMAIL", "")).strip().lower()
    password = args[1] if len(args) > 1 else os.getenv("ADMIN_PASSWORD", "")
    name = (args[2] if len(args) > 2 else os.getenv("ADMIN_NAME", "ORBIT Admin")).strip()

    if not EMAIL_RE.match(email):
        _fail(f"invalid email: {email}")
    b = len(password.encode("utf-8"))
    if b < 8 or b > BCRYPT_MAX_BYTES:
        _fail(f"password must be 8-{BCRYPT_MAX_BYTES} bytes (got {b})")
    if len(name) < 2:
        _fail("name must be at least 2 characters")

    try:
        sb = get_supabase()
    except Exception as exc:
        _fail(f"supabase client failed: {exc}")

    try:
        pw_hash = pwd_context.hash(password)
        now_iso = datetime.now(timezone.utc).isoformat()
        existing = sb.table("users").select("*").eq("email", email).limit(1).execute()
        rows = getattr(existing, "data", None) or []

        if rows:
            user_id = rows[0]["id"]
            sb.table("users").update({
                "role": "admin",
                "password_hash": pw_hash,
                "email_verified": True,
                "email_verified_at": now_iso,
                "full_name": name,
                "kyc_status": "verified",
            }).eq("id", user_id).execute()
            print("UPDATED existing user -> admin")
            print(f"  User ID: {user_id}")
        else:
            row = {
                "email": email,
                "password_hash": pw_hash,
                "full_name": name,
                "country": "PK",
                "kyc_status": "verified",
                "email_verified": True,
                "email_verified_at": now_iso,
                "role": "admin",
            }
            inserted = sb.table("users").insert(row).execute()
            created = (getattr(inserted, "data", None) or [{}])[0]
            print("CREATED new admin user")
            print(f"  User ID: {created.get('id')}")

        print("")
        print("Login credentials:")
        print(f"  Email:    {email}")
        print(f"  Password: [as provided]")
        print("")
        print("Next: verify JWT has role=admin -> use /admin in frontend")
    except Exception as exc:
        _fail(f"seed failed: {exc}")


if __name__ == "__main__":
    main()