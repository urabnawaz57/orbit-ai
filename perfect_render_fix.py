import os

print("--- Writing Perfect requirements.txt ---")
req_content = """fastapi
uvicorn[standard]
python-multipart
pydantic
pydantic-settings
supabase
PyJWT
passlib[bcrypt]
bcrypt==4.0.1
slowapi
python-dotenv
fpdf2==2.7.9
pdfplumber
pytesseract==0.3.10
Pillow==10.3.0
easyocr
opencv-python-headless==4.9.0.80
pymupdf==1.24.3
numpy==1.26.4
python-dateutil==2.9.0.post0
qrcode==7.4.2
groq==0.9.0
google-generativeai==0.7.2
mistralai==0.1.8
requests==2.32.3
rapidfuzz
filelock
httpx
pdf2image
"""
with open("requirements.txt", "w", encoding="utf-8") as f:
    f.write(req_content)
print("[OK] requirements.txt created perfectly.")

print("\n--- Writing Perfect Dockerfile ---")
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

EXPOSE 8000

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
"""
with open("Dockerfile", "w", encoding="utf-8") as f:
    f.write(docker_content)
print("[OK] Dockerfile created perfectly.")

print("\n--- Pushing to GitHub for Render ---")
os.system("git add requirements.txt Dockerfile")
os.system('git commit -m "Fixed: Perfect requirements and Dockerfile for Render deployment"')
os.system("git push origin main")
