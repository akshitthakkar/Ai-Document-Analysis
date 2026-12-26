import httpx
import pytest
from unittest.mock import AsyncMock, MagicMock

from app.services.llm_client import GeminiClient
from shared.config.settings import settings


@pytest.mark.asyncio
async def test_generate_sends_api_key_in_header_not_url(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-api-key")
    client = GeminiClient()
    original_http_client = client._client
    response = httpx.Response(
        200,
        json={"candidates": [{"content": {"parts": [{"text": "hello"}]}}]},
        request=httpx.Request("POST", "https://generativelanguage.googleapis.com/test"),
    )
    client._client = MagicMock()
    client._client.post = AsyncMock(return_value=response)

    try:
        answer = await client.generate("Say hello")

        assert answer == "hello"
        args, kwargs = client._client.post.await_args
        assert "?key=" not in args[0]
        assert kwargs["headers"]["x-goog-api-key"] == "test-api-key"
    finally:
        await original_http_client.aclose()
