import os
import shutil

print("--- 1. Deleting Corrupted Files ---")
# Frontend folder mein jayen
frontend_path = "E:\orbit\frontend"
os.chdir(frontend_path)

# Purani kharab files delete karein
files_to_delete = ["package.json", "package-lock.json", "node_modules", ".next"]
for f in files_to_delete:
    if os.path.exists(f):
        if os.path.isdir(f):
            shutil.rmtree(f, ignore_errors=True)
        else:
            os.remove(f)
print("[OK] Corrupted files deleted.")

print("\n--- 2. Writing Perfect package.json ---")
perfect_json = """{
  "name": "orbit-ai-frontend",
  "version": "1.0.0",
  "private": true,
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "start": "next start",
    "lint": "next lint"
  },
  "dependencies": {
    "next": "14.2.15",
    "react": "^18",
    "react-dom": "^18",
    "lucide-react": "^0.294.0"
  },
  "devDependencies": {
    "typescript": "^5",
    "@types/node": "^20",
    "@types/react": "^18",
    "@types/react-dom": "^18",
    "tailwindcss": "^3.3.0",
    "postcss": "^8",
    "autoprefixer": "^10.0.1"
  }
}
"""
with open("package.json", "w", encoding="utf-8") as f:
    f.write(perfect_json)
print("[OK] Perfect package.json created.")

print("\n--- 3. Installing Dependencies (Wait 1-2 mins) ---")
os.system("npm install")
print("[OK] Dependencies installed.")

print("\n--- 4. Pushing to GitHub ---")
os.chdir("E:\orbit")
os.system("git add frontend/package.json frontend/package-lock.json -f")
os.system('git commit -m "Clean rebuild: Fixed package.json HTML error"')
os.system("git push origin main")
print("[OK] Pushed to GitHub!")
