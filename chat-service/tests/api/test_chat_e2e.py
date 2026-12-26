from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services.rag_service import RAGService
from shared.security.jwt import create_access_token


@pytest.mark.asyncio
async def test_authenticated_chat_request_reaches_rag_and_model():
    """Exercise real JWT auth, FastAPI routing, RAG orchestration and model call."""
    user_id = uuid4()
    service = RAGService()

    worker = SimpleNamespace(
        post=AsyncMock(
            return_value=SimpleNamespace(
                json=lambda: {
                    "results": [
                        {
                            "document_id": "doc-123",
                            "chunk_index": 0,
                            "text": "The sample report lists revenue of 42 million.",
                            "score": 0.92,
                        }
                    ]
                }
            )
        ),
        aclose=AsyncMock(),
    )
    llm = SimpleNamespace(
        generate=AsyncMock(return_value="The report lists revenue of 42 million."),
        aclose=AsyncMock(),
    )
    cache = SimpleNamespace(
        get=AsyncMock(return_value=None),
        set=AsyncMock(),
    )
    sessions = SimpleNamespace(
        get=AsyncMock(return_value=None),
        set=AsyncMock(),
    )

    service._worker_client = worker
    service._llm_client = llm
    service._cache = cache
    service._sessions = sessions

    previous_service = getattr(app.state, "rag_service", None)
    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides.clear()
    app.state.rag_service = service

    try:
        token = create_access_token(str(user_id))
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/v1/chat/query",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "session_id": "integration-session",
                    "question": "What revenue does the report list?",
                    "top_k": 3,
                },
            )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        if previous_service is None:
            if hasattr(app.state, "rag_service"):
                delattr(app.state, "rag_service")
        else:
            app.state.rag_service = previous_service
        await service.aclose()

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "The report lists revenue of 42 million."
    assert body["sources"][0]["document_id"] == "doc-123"

    worker.post.assert_awaited_once()
    search_payload = worker.post.await_args.kwargs["json"]
    assert search_payload["owner_id"] == str(user_id)

    llm.generate.assert_awaited_once()
    prompt = llm.generate.await_args.args[0]
    assert "The sample report lists revenue of 42 million." in prompt
    assert "What revenue does the report list?" in prompt
