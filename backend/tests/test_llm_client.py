# File: backend/tests/test_llm_client.py
# Purpose: Unit tests for llm_client
# Version: 1.0.0
# Dependencies: pytest, pytest-asyncio

import pytest
from unittest.mock import AsyncMock, patch

from backend.services import llm_client


@pytest.mark.asyncio
async def test_empty_prompt_returns_error():
    result = await llm_client.call_llm("")
    assert result["ok"] is False
    assert result["error"] == "empty_prompt"


@pytest.mark.asyncio
async def test_whitespace_prompt_returns_error():
    result = await llm_client.call_llm("   ")
    assert result["ok"] is False


@pytest.mark.asyncio
async def test_ollama_primary_success():
    mock = AsyncMock(return_value={"ok": True, "provider": "ollama", "text": "hi"})
    with patch.object(llm_client, "_call_ollama", new=mock):
        result = await llm_client.call_llm("hello")
    assert result["ok"] is True
    assert result["provider"] == "ollama"


@pytest.mark.asyncio
async def test_fallback_to_openrouter():
    ollama_mock = AsyncMock(side_effect=RuntimeError("ollama down"))
    or_mock = AsyncMock(return_value={"ok": True, "provider": "openrouter", "text": "hi"})
    with patch.object(llm_client, "_call_ollama", new=ollama_mock), \
         patch.object(llm_client, "_call_openrouter", new=or_mock):
        result = await llm_client.call_llm("hello")
    assert result["ok"] is True
    assert result["provider"] == "openrouter"


@pytest.mark.asyncio
async def test_all_providers_fail():
    ollama_mock = AsyncMock(side_effect=RuntimeError("down"))
    or_mock = AsyncMock(side_effect=RuntimeError("down"))
    with patch.object(llm_client, "_call_ollama", new=ollama_mock), \
         patch.object(llm_client, "_call_openrouter", new=or_mock):
        result = await llm_client.call_llm("hello")
    assert result["ok"] is False
    assert result["error"] == "all_llm_failed"


@pytest.mark.asyncio
async def test_ollama_only_skips_openrouter():
    with patch.object(llm_client, "LLM_PROVIDER", "ollama"), \
         patch.object(llm_client, "_call_ollama", new=AsyncMock(side_effect=RuntimeError("down"))), \
         patch.object(llm_client, "_call_openrouter", new=AsyncMock(return_value={"ok": True})) as or_mock:
        result = await llm_client.call_llm("hello")
    assert result["ok"] is False
    or_mock.assert_not_called()


@pytest.mark.asyncio
async def test_retry_backoff_succeeds_on_third_attempt():
    counter = {"n": 0}

    async def flaky():
        counter["n"] += 1
        if counter["n"] < 3:
            raise RuntimeError("transient")
        return "success"

    with patch.object(llm_client, "LLM_BACKOFF_BASE", 0.01):
        result = await llm_client._retry_with_backoff(flaky)
    assert result == "success"
    assert counter["n"] == 3


@pytest.mark.asyncio
async def test_retry_backoff_raises_after_max():
    async def always_fail():
        raise RuntimeError("always fail")

    with patch.object(llm_client, "LLM_MAX_RETRIES", 2), \
         patch.object(llm_client, "LLM_BACKOFF_BASE", 0.01):
        with pytest.raises(RuntimeError):
            await llm_client._retry_with_backoff(always_fail)
