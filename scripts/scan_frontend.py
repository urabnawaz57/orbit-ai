import os, re

root = r"E:\orbit\frontend"
patterns = [
    re.compile(r"\)\s*;\s*n\s+"),                # );n something
    re.compile(r"\bnapp\.add_middleware"),        # napp.add_middleware
    re.compile(r"\bnfrom\s"),                     # nfrom
    re.compile(r"\\x[0-9a-fA-F]{2}"),            # \x3b literal
    re.compile(r"\\napp\."),                      # \napp.
]

skip_dirs = {"node_modules", ".next", ".git", "dist", "build"}
bad = []

for dirpath, dirnames, filenames in os.walk(root):
    dirnames[:] = [d for d in dirnames if d not in skip_dirs]
    for fn in filenames:
        if not fn.endswith((".ts", ".tsx", ".js", ".jsx", ".json", ".css")):
            continue
        full = os.path.join(dirpath, fn)
        try:
            with open(full, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
        except Exception:
            continue
        for pat in patterns:
            if pat.search(content):
                bad.append(full)
                break

if bad:
    print("CORRUPTED FILES:")
    for b in bad:
        print(f"  {b}")
else:
    print("CLEAN: no corrupted files found")