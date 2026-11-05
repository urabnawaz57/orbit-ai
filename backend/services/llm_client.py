# File: backend/services/llm_client.py
# Purpose: LLM client (Ollama primary + OpenRouter fallback)
# Version: 1.0.0
# Dependencies: httpx

import os
import asyncio
import logging
import httpx

logger = logging.getLogger(__name__)

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "auto").lower().strip()
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "qwen/qwen-2.5-72b-instruct")
LLM_TIMEOUT_SECONDS = int(os.getenv("LLM_TIMEOUT_SECONDS", "10"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
LLM_BACKOFF_BASE = float(os.getenv("LLM_BACKOFF_BASE", "1.5"))


def _log(level, action, message, **extra):
    logger.log(level, "action=%s message=%s extra=%s", action, message, extra)


async def _retry_with_backoff(fn, *args, **kwargs):
    last_exc = None
    for attempt in range(LLM_MAX_RETRIES):
        try:
            return await fn(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            if attempt < LLM_MAX_RETRIES - 1:
                wait = LLM_BACKOFF_BASE ** attempt
                await asyncio.sleep(wait)
    raise last_exc


async def _call_ollama(prompt, system_prompt):
    url = OLLAMA_BASE_URL + "/api/generate"
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "system": system_prompt,
        "stream": False,
    }

    async def _once():
        async with httpx.AsyncClient(timeout=LLM_TIMEOUT_SECONDS) as client:
            r = await client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()
            return data.get("response", "")

    text = await _retry_with_backoff(_once)
    return {"ok": True, "provider": "ollama", "model": OLLAMA_MODEL, "text": text}


async def _call_openrouter(prompt, system_prompt):
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY not configured")
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": "Bearer " + OPENROUTER_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "model": OPENROUTER_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt or "You are a helpful assistant."},
            {"role": "user", "content": prompt},
        ],
    }

    async def _once():
        async with httpx.AsyncClient(timeout=LLM_TIMEOUT_SECONDS) as client:
            r = await client.post(url, headers=headers, json=payload)
            r.raise_for_status()
            data = r.json()
            return data["choices"][0]["message"]["content"]

    text = await _retry_with_backoff(_once)
    return {"ok": True, "provider": "openrouter", "model": OPENROUTER_MODEL, "text": text}


async def call_llm(prompt, system_prompt=""):
    if not prompt or not prompt.strip():
        return {"ok": False, "error": "empty_prompt"}

    if LLM_PROVIDER in ("ollama", "auto"):
        try:
            return await _call_ollama(prompt, system_prompt)
        except Exception as exc:
            _log(logging.WARNING, "llm.ollama_failed", str(exc))

    if LLM_PROVIDER in ("openrouter", "auto"):
        try:
            return await _call_openrouter(prompt, system_prompt)
        except Exception as exc:
            _log(logging.ERROR, "llm.openrouter_failed", str(exc))

    return {"ok": False, "error": "all_llm_failed", "provider": LLM_PROVIDER}
