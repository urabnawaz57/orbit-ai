import os
import shutil

print("--- Fixing requirements.txt in BOTH locations ---")

packages_to_add = [
    "bcrypt==4.0.1\n",
    "passlib[bcrypt]\n",
    "pydantic-settings\n",
    "filelock\n"
]

def update_req_file(filepath):
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            lines = f.readlines()
        
        # Remove old versions if they exist
        lines = [line for line in lines if "bcrypt" not in line.lower() and "passlib" not in line.lower()]
        
        # Add missing ones
        with open(filepath, "w", encoding="utf-8") as f:
            f.writelines(lines)
            for pkg in packages_to_add:
                f.write(pkg)
        print(f"[OK] Updated {filepath}")
    else:
        print(f"[WARNING] {filepath} not found.")

# 1. Fix backend/requirements.txt
update_req_file("backend/requirements.txt")

# 2. Fix root requirements.txt (if it exists, or copy from backend)
if os.path.exists("requirements.txt"):
    update_req_file("requirements.txt")
else:
    shutil.copy("backend/requirements.txt", "requirements.txt")
    print("[OK] Created root requirements.txt from backend.")

print("\n--- Pushing to GitHub for Render ---")
os.system("git add requirements.txt backend/requirements.txt")
os.system("git commit -m 'Fixed: Added bcrypt, passlib, and pydantic-settings to requirements'")
os.system("git push origin main")
