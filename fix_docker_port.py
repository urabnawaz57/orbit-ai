import os

print("--- Fixing Dockerfile Port for Render ---")

docker_content = """FROM python:3.10-slim

WORKDIR /app

# Install system dependencies (Tesseract, Poppler, OpenCV libraries)
RUN apt-get update && apt-get install -y \\
    tesseract-ocr \\
    tesseract-ocr-eng \\
    tesseract-ocr-ara \\
    tesseract-ocr-chi-sim \\
    libgl1 \\
    libglib2.0-0 \\
    poppler-utils \\
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Render dynamically assigns a PORT, so we use the shell to expand it. 
# If PORT is not set (local dev), it defaults to 8000.
CMD uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}
"""

with open("Dockerfile", "w", encoding="utf-8") as f:
    f.write(docker_content)
print("[OK] Dockerfile updated to use dynamic PORT.")

print("\n--- Pushing to GitHub ---")
os.system("git add Dockerfile")
os.system('git commit -m "Fixed: Dynamic port binding for Render Docker deployment"')
os.system("git push origin main")
