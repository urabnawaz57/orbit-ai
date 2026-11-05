import re, sys, io
p = r"E:\orbit\backend\api\security.py"
with io.open(p, "r", encoding="utf-8") as f:
    content = f.read()

# 1. Remove ALL fastapi import lines
content = re.sub(r"from fastapi import [^\n]+\n", "", content)

# 2. Split into lines and find first import position
lines = content.split("\n")
insert_idx = None
for i, line in enumerate(lines):
    s = line.strip()
    if s.startswith("import ") or s.startswith("from "):
        insert_idx = i
        break
if insert_idx is None:
    insert_idx = 0

# 3. Insert fresh consolidated fastapi import
lines.insert(insert_idx, "from fastapi import APIRouter, Depends, HTTPException, Request, Response, status")

# 4. Write back
with io.open(p, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))

# 5. Show first 15 lines to confirm
print("=== First 15 lines of security.py ===")
with io.open(p, "r", encoding="utf-8") as f:
    for i, line in enumerate(f):
        if i >= 15:
            break
        print(f"  {i+1}: {line.rstrip()}")

# 6. Validate syntax
import ast
try:
    with io.open(p, "r", encoding="utf-8") as f:
        ast.parse(f.read())
    print("\n[SUCCESS] security.py: SYNTAX OK")
except SyntaxError as e:
    print(f"\n[FAIL] Syntax error at line {e.lineno}: {e.msg}")
    sys.exit(1)
