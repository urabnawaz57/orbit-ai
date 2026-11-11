import os
import re

print("--- Fixing Supabase Initialization Crash in main.py ---")

# 1. Install required package for .env loading
os.system("pip install python-dotenv -q")

main_path = "backend/main.py"

if os.path.exists(main_path):
    with open(main_path, "r", encoding="utf-8") as f:
        content = f.read()

    # 2. Add load_dotenv at the very top if not present
    if "load_dotenv()" not in content:
        content = "from dotenv import load_dotenv\nload_dotenv()\n" + content
        print("[OK] Added .env loading to main.py")

    # 3. Wrap the supabase create_client call in a try-except block safely
    # This regex finds 'supabase = create_client(...)' and wraps it
    pattern = r"(supabase\s*=\s*create_client\([^)]+\))"
    
    replacement = """try:
    \\1
except Exception as e:
    print(f"[WARNING] Supabase init in main.py failed: {e}")
    supabase = None"""

    if re.search(pattern, content):
        content = re.sub(pattern, replacement, content)
        print("[OK] Wrapped Supabase connection in try-except block (Prevents Crash).")
    else:
        print("[INFO] Could not find direct supabase create_client call to wrap.")

    with open(main_path, "w", encoding="utf-8") as f:
        f.write(content)
    print("[OK] main.py updated successfully.")
else:
    print("[ERROR] main.py not found.")

print("\n--- RESTARTING BACKEND ---")
print("Ab apni purani command dobara chalayein:")
print("python -m uvicorn backend.main:app --reload")
