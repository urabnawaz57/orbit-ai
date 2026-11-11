import os
import re

print("--- Updating Backend CORS with New Vercel Link ---")

# Aapka naya Vercel Link
NEW_VERCEL_URL = "https://orbit-ai-sigma-bay.vercel.app" 

main_path = "backend/main.py"

if os.path.exists(main_path):
    with open(main_path, "r", encoding="utf-8") as f:
        content = f.read()

    strict_cors = f"""
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "{NEW_VERCEL_URL}"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
"""
    pattern = r"app\.add_middleware\(\s*CORSMiddleware,.*?\)"
    if re.search(pattern, content, re.DOTALL):
        content = re.sub(pattern, strict_cors, content, flags=re.DOTALL)
        print("[OK] CORS Updated.")
    
    with open(main_path, "w", encoding="utf-8") as f:
        f.write(content)
else:
    print("[ERROR] main.py not found.")

print("\n--- Pushing to GitHub (Render will auto-update) ---")
os.system("git add backend/main.py")
os.system('git commit -m "Security: Allowed new Vercel frontend link"')
os.system("git push origin main")
