# File: backend/services/api_router.py
# Purpose: Bulletproof AI Waterfall (No Hardcoding, Strict Timeouts)
import os
import logging
import httpx
from backend.config import settings

logger = logging.getLogger(__name__)

async def get_ai_response(prompt: str):
    # Priority 1: OpenRouter
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}"},
                json={"model": settings.OPENROUTER_MODEL, "messages": [{"role": "user", "content": prompt}]}
            )
            if resp.status_code == 200:
                logger.info("AI Response generated via OpenRouter")
                return resp.json()['choices'][0]['message']['content']
            else:
                logger.warning(f"OpenRouter failed: {resp.status_code}")
    except Exception as e:
        logger.warning(f"OpenRouter Timeout/Error: {e}")

    # Priority 2: Groq
    try:
        groq_key = os.getenv('GROQ_API_KEY', '')
        if groq_key:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}"},
                    json={"model": "llama3-8b-8192", "messages": [{"role": "user", "content": prompt}]}
                )
                if resp.status_code == 200:
                    logger.info("AI Response generated via Groq")
                    return resp.json()['choices'][0]['message']['content']
                else:
                    logger.warning(f"Groq failed: {resp.status_code}")
    except Exception as e:
        logger.warning(f"Groq Timeout/Error: {e}")

    # Priority 3: Gemini
    try:
        gemini_key = os.getenv('GEMINI_API_KEY', '')
        if gemini_key:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-pro:generateContent?key={gemini_key}",
                    json={"contents": [{"parts": [{"text": prompt}]}]}
                )
                if resp.status_code == 200:
                    logger.info("AI Response generated via Gemini")
                    return resp.json()['candidates'][0]['content']['parts'][0]['text']
                else:
                    logger.warning(f"Gemini failed: {resp.status_code}")
    except Exception as e:
        logger.warning(f"Gemini Timeout/Error: {e}")

    logger.error("CRITICAL: ALL AI APIs FAILED. Returning fallback.")
    return "SYSTEM_BUSY"
