import os
import requests
from dotenv import load_dotenv

load_dotenv(dotenv_path=r"E:\orbit\.env", override=True)
key = os.getenv("GEMINI_API_KEY")

print(f"Testing Key: {key[:10]}...")

# 1. Google se poochhein ke is key ke sath kaun se models chal rahe hain
url = f"https://generativelanguage.googleapis.com/v1beta/models?key={key}"
try:
    res = requests.get(url)
    if res.status_code == 200:
        models = [m['name'] for m in res.json().get('models', [])]
        print("✅ Available Models:", models)
    else:
        print("❌ Failed:", res.text)
except Exception as e:
    print(f"❌ Error: {e}")

# 2. 'gemini-pro' ke sath test karein
print("\nTrying gemini-pro...")
url_gen = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-pro:generateContent?key={key}"
payload = {"contents": [{"parts": [{"text": "Say hello."}]}]}
try:
    res = requests.post(url_gen, json=payload)
    if res.status_code == 200:
        print("✅ SUCCESS! Gemini is working.")
    else:
        print("❌ FAILED:", res.text)
except Exception as e:
    print(f"❌ Error: {e}")