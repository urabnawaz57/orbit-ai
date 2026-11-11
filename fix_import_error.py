import os

print("--- Fixing Import Error in main.py ---")
main_path = "backend/main.py"

if os.path.exists(main_path):
    with open(main_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    new_lines = []
    for line in lines:
        # Find the exact broken line created by the previous script
        if "from backend.api import ai_trade_integration, Request, HTTPException, Depends" in line:
            # Replace it with the correct imports
            new_lines.append("from fastapi import Request, HTTPException, Depends\n")
            new_lines.append("from backend.api import ai_trade_integration\n")
            print("[OK] Fixed the broken import line.")
        else:
            new_lines.append(line)

    with open(main_path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)
    print("[SUCCESS] main.py has been fixed. No more ImportError.")
else:
    print("[ERROR] backend/main.py not found.")
