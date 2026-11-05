import ast, os, sys
base = "E:/orbit"
files = [
    "backend/api/transaction_actions.py",
    "backend/services/receipt_generator.py",
    "backend/api/receipts.py",
    "backend/cron/escrow_expiry.py",
    "backend/main.py",
]
ok = True
for rel in files:
    full = os.path.join(base, rel).replace("\\", "/")
    if not os.path.exists(full):
        print(f"  MISSING: {rel}"); ok = False; continue
    try:
        with open(full, "r", encoding="utf-8") as f:
            ast.parse(f.read())
        print(f"  OK: {rel}")
    except SyntaxError as e:
        print(f"  FAIL: {rel}  line {e.lineno}: {e.msg}"); ok = False
sys.exit(0 if ok else 1)