import os

print("--- Restoring Missing AI Trade Integration Router ---")
main_path = "backend/main.py"

if os.path.exists(main_path):
    with open(main_path, "r", encoding="utf-8") as f:
        content = f.read()

    # 1. Ensure the import exists
    if "from backend.api import ai_trade_integration" not in content:
        # Add import at the top (after fastapi import)
        if "from fastapi import FastAPI" in content:
            content = content.replace("from fastapi import FastAPI", "from fastapi import FastAPI\nfrom backend.api import ai_trade_integration")
        else:
            content = "from backend.api import ai_trade_integration\n" + content
        print("[OK] Added missing import to main.py")

    # 2. Ensure the router is included
    if "app.include_router(ai_trade_integration.router" not in content:
        router_code = """
# --- RESTORED ROUTER ---
app.include_router(ai_trade_integration.router, prefix="/api/ai-trade-integration", tags=["AI Trade Integration"])
"""
        # Add it right before the startup event or at the end
        if '@app.on_event("startup")' in content:
            content = content.replace('@app.on_event("startup")', router_code + '\n@app.on_event("startup")')
        else:
            content += router_code
        print("[OK] Re-included the ai_trade_integration router.")
    else:
        print("[INFO] Router already exists in the file.")

    with open(main_path, "w", encoding="utf-8") as f:
        f.write(content)
        print("[SUCCESS] main.py has been fixed.")
else:
    print("[ERROR] backend/main.py not found.")
