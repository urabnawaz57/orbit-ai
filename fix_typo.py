import os

print("--- Fixing 'pdfplumberA' typo in requirements.txt ---")

def fix_typo(filepath):
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
        
        if "pdfplumberA" in content:
            content = content.replace("pdfplumberA", "pdfplumber")
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
            print(f"[OK] Fixed typo in {filepath}")
        else:
            print(f"[INFO] No typo found in {filepath}")

# 1. Root requirements
fix_typo("requirements.txt")

# 2. Backend requirements
fix_typo("backend/requirements.txt")
