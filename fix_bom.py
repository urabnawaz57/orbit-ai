import os

print("--- Removing Hidden BOM Character from main.py ---")
main_path = "backend/main.py"

if os.path.exists(main_path):
    # Read using utf-8-sig which automatically strips the hidden BOM if present
    with open(main_path, "r", encoding="utf-8-sig") as f:
        content = f.read()

    # Write back using standard utf-8 which does NOT add the BOM
    with open(main_path, "w", encoding="utf-8") as f:
        f.write(content)
        
    print("[OK] Hidden character removed. main.py is now clean.")
else:
    print("[ERROR] backend/main.py not found.")

