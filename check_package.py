import json
import os

file_path = "E:/orbit/frontend/package.json"

if os.path.exists(file_path):
    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    if "next" not in data.get("dependencies", {}) and "next" not in data.get("devDependencies", {}):
        print("❌ Error: 'next' is NOT in package.json. Fixing it now...")
        data.setdefault("dependencies", {})["next"] = "14.2.15"
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        print("✅ 'next' added to package.json!")
    else:
        print("✅ 'next' is already present in package.json.")
else:
    print("❌ package.json not found at frontend/package.json")
