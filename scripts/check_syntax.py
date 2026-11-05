import ast, os, sys

base = "E:/orbit"
files = [
    "backend/services/reference_service.py",
    "backend/api/uploads.py",
    "backend/api/transactions.py",
    "backend/services/transaction_state.py",
    "backend/api/security.py",
    "backend/main.py",
]

ok = True
for rel in files:
    full = os.path.join(base, rel).replace("\\", "/")
    if not os.path.exists(full):
        print(f"  MISSING: {rel}")
        ok = False
        continue
    try:
        with open(full, "r", encoding="utf-8") as f:
            ast.parse(f.read())
        print(f"  OK: {rel}")
    except SyntaxError as e:
        print(f"  FAIL: {rel}  line {e.lineno}: {e.msg}")
        ok = False

if ok:
    print("\n[SUCCESS] All files syntax OK")
    sys.exit(0)
else:
    print("\n[FAIL] Some files have syntax errors")
    sys.exit(1)