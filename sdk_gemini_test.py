import os
import google.generativeai as genai
from dotenv import load_dotenv

load_dotenv(dotenv_path=r"E:\orbit\.env", override=True)
key = os.getenv("GEMINI_API_KEY")

print(f"Key loaded: {key[:10]}...")

if not key:
    print("❌ Key not found in .env")
    exit()

genai.configure(api_key=key)

try:
    print("Asking Google via Official SDK...")
    model = genai.GenerativeModel('gemini-1.5-flash')
    response = model.generate_content("Say hello in one word.")
    print("✅ SUCCESS! Gemini is working.")
    print("Response:", response.text)
except Exception as e:
    print(f"❌ FAILED: {e}")