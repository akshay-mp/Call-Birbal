from __future__ import annotations

import asyncio
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from birbal_backend.app import create_app
from birbal_backend.config import Settings
from birbal_backend.search import SearchResult, SearchUnavailableError
from birbal_backend.storage import InMemoryStore


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.next_response: dict[str, Any] | Exception = {}
        self.delay_seconds: float = 0.0

    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 350,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout_seconds": timeout_seconds,
            }
        )
        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)
        if isinstance(self.next_response, Exception):
            raise self.next_response
        return self.next_response


class FakeSearch:
    def __init__(self) -> None:
        self.queries: list[str] = []
        self.next_results: list[SearchResult] | Exception = []

    async def search(
        self,
        query: str,
        timeout_seconds: float | None = None,
    ) -> list[SearchResult]:
        self.queries.append(query)
        if isinstance(self.next_results, Exception):
            raise self.next_results
        return self.next_results


@pytest.fixture
def tool_key() -> str:
    return "test-tool-key-123"


@pytest.fixture
def admin_key() -> str:
    return "test-admin-key-999"


@pytest.fixture
def settings(tool_key: str, admin_key: str) -> Settings:
    return Settings(
        _env_file=None,
        TOOL_API_KEY=tool_key,
        ADMIN_API_KEY=admin_key,
        SARVAM_API_KEY="sarvam-test",
        TAVILY_API_KEY="tavily-test",
        SERPER_API_KEY="serper-test",
        DAILY_QUOTA_MINUTES=5.0,
        WEB_CACHE_TTL_SECONDS=900,
    )


@pytest.fixture
def store() -> InMemoryStore:
    return InMemoryStore()


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def fake_search() -> FakeSearch:
    return FakeSearch()


@pytest.fixture
async def client(
    settings: Settings,
    store: InMemoryStore,
    fake_llm: FakeLLM,
    fake_search: FakeSearch,
) -> AsyncClient:
    app = create_app(
        settings=settings,
        store=store,
        llm_client=fake_llm,
        search_client=fake_search,
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac


@pytest.fixture
def auth_headers(tool_key: str) -> dict[str, str]:
    return {"X-Tool-Key": tool_key}


@pytest.fixture
def admin_headers(admin_key: str) -> dict[str, str]:
    return {"X-Admin-Key": admin_key}


__all__ = ["FakeLLM", "FakeSearch", "SearchUnavailableError"]
