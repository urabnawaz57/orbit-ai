import os

print("--- Fixing Missing 'bcrypt' Dependency for Render ---")
req_path = "requirements.txt"

if os.path.exists(req_path):
    with open(req_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    if "bcrypt" not in content.lower():
        with open(req_path, "a", encoding="utf-8") as f:
            f.write("\nbcrypt\n")
        print("[OK] Added 'bcrypt' to requirements.txt")
    else:
        print("[INFO] 'bcrypt' already exists in requirements.txt")
else:
    print("[ERROR] requirements.txt not found.")
