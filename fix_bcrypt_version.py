import os

print("--- Pinning 'bcrypt' version for production compatibility ---")
req_path = "requirements.txt"

if os.path.exists(req_path):
    with open(req_path, "r", encoding="utf-8") as f:
        lines = f.readlines()
    
    # Purani 'bcrypt' lines ko hataen (agar koi hain)
    new_lines = [line for line in lines if "bcrypt" not in line.lower()]
    
    # Sahi version pin karein
    if not any("bcrypt==4.0.1" in line for line in new_lines):
        new_lines.append("bcrypt==4.0.1\n")
        print("[OK] Pinned bcrypt to version 4.0.1")
    
    with open(req_path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)
else:
    print("[ERROR] requirements.txt not found.")
