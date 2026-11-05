import os
import requests
from dotenv import load_dotenv

load_dotenv(dotenv_path=r"E:\orbit\.env", override=True)

print("--- 1. TESTING GROQ ---")
groq_key = os.getenv("GROQ_API_KEY")
if groq_key:
    res = requests.post("https://api.groq.com/openai/v1/chat/completions", 
                        headers={"Authorization": f"Bearer {groq_key}"}, 
                        json={"model":"llama-3.1-8b-instant", "messages":[{"role":"user","content":"hi"}]})
    print(f"Status Code: {res.status_code}")
    print(f"Error Message: {res.text}\n")
else:
    print("Groq key missing in .env\n")

print("--- 2. TESTING GEMINI ---")
gemini_key = os.getenv("GEMINI_API_KEY")
if gemini_key:
    res2 = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={gemini_key}", 
                         json={"contents":[{"role":"user","parts":[{"text":"hi"}]}]})
    print(f"Status Code: {res2.status_code}")
    print(f"Error Message: {res2.text}\n")
else:
    print("Gemini key missing in .env\n")