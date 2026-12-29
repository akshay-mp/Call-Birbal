from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest
import respx

from birbal_backend.config import Settings
from birbal_backend.llm import LLMError, SarvamLLMClient
from birbal_backend.search import SearchUnavailableError, WebSearchClient


@respx.mock
async def test_search_parallel_fanout_and_partial_failure() -> None:
    respx.post("https://api.tavily.com/search").mock(
        return_value=httpx.Response(500, json={"error": "upstream"})
    )
    respx.post("https://google.serper.dev/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "answerBox": {"title": "Weather", "answer": "26 C and clear in Mysore"},
                "organic": [
                    {
                        "title": "Mysore Weather",
                        "snippet": "Sunny today.",
                        "link": "https://weather.example/mysore",
                    }
                ],
            },
        )
    )

    settings = Settings(
        TAVILY_API_KEY="tvly-test",
        SERPER_API_KEY="serper-test",
        SEARCH_GRACE_SECONDS=0.25,
    )
    async with httpx.AsyncClient() as http:
        client = WebSearchClient(http, settings)
        results = await client.search("Mysore weather")

    assert len(results) == 2
    assert results[0].source == "serper"
    assert "26 C" in results[0].snippet


@respx.mock
async def test_search_smart_race_cancels_slow_second_provider() -> None:
    async def slow_tavily(_request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(2.0)
        return httpx.Response(200, json={"results": []})

    respx.post("https://api.tavily.com/search").mock(side_effect=slow_tavily)
    respx.post("https://google.serper.dev/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "organic": [
                    {
                        "title": "Fast Result",
                        "snippet": "Tomato price Rs 25/kg.",
                        "link": "https://fast.example",
                    }
                ]
            },
        )
    )

    settings = Settings(
        TAVILY_API_KEY="tvly-test",
        SERPER_API_KEY="serper-test",
        SEARCH_TIMEOUT_SECONDS=2.5,
        SEARCH_GRACE_SECONDS=0.15,
    )
    t0 = time.monotonic()
    async with httpx.AsyncClient() as http:
        client = WebSearchClient(http, settings)
        results = await client.search("tomato price")
    elapsed = time.monotonic() - t0

    assert len(results) == 1
    assert results[0].source == "serper"
    assert elapsed < 0.8


@respx.mock
async def test_search_tavily_only_and_missing_keys() -> None:
    route = respx.post("https://api.tavily.com/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Tomato Price",
                        "content": "Rs 30 per kg",
                        "url": "https://mandi.example/tomato",
                    }
                ]
            },
        )
    )

    settings = Settings(TAVILY_API_KEY="tvly-test", SERPER_API_KEY="")
    async with httpx.AsyncClient() as http:
        client = WebSearchClient(http, settings)
        results = await client.search("tomato price")

    assert route.called
    assert len(results) == 1
    assert results[0].source == "tavily"

    empty_settings = Settings(TAVILY_API_KEY="", SERPER_API_KEY="")
    async with httpx.AsyncClient() as http:
        client = WebSearchClient(http, empty_settings)
        with pytest.raises(SearchUnavailableError):
            await client.search("tomato price")


@respx.mock
async def test_sarvam_llm_omits_reasoning_effort_by_default_and_strips_think() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                '<think>internal reasoning</think>\n'
                                '```json\n{"grounded": true, "answer": "Sunny today."}\n```'
                            )
                        }
                    }
                ]
            },
        )

    respx.post("https://api.sarvam.ai/v2/chat/completions").mock(side_effect=handler)

    settings = Settings(
        SARVAM_API_KEY="sk-sarvam-test",
        SARVAM_BASE_URL="https://api.sarvam.ai/v2",
        SARVAM_MODEL="sarvam-105b",
        SARVAM_REASONING_EFFORT="",
    )
    async with httpx.AsyncClient() as http:
        llm = SarvamLLMClient(http, settings)
        result = await llm.chat_json("sys", "user")

    assert result == {"grounded": True, "answer": "Sunny today."}
    assert captured["headers"]["api-subscription-key"] == "sk-sarvam-test"
    assert captured["body"]["model"] == "sarvam-105b"
    assert "reasoning_effort" not in captured["body"]
    assert captured["body"]["response_format"] == {"type": "json_object"}


@respx.mock
async def test_sarvam_llm_retries_without_response_format_on_400() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        bodies.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": "unsupported_param"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"grounded": true, "answer": "OK"}'}}]},
        )

    respx.post("https://api.sarvam.ai/v2/chat/completions").mock(side_effect=handler)

    settings = Settings(SARVAM_API_KEY="sk-test", SARVAM_USE_RESPONSE_FORMAT=True)
    async with httpx.AsyncClient() as http:
        llm = SarvamLLMClient(http, settings)
        result = await llm.chat_json("sys", "user", timeout_seconds=4.0)

    assert result == {"grounded": True, "answer": "OK"}
    assert len(bodies) == 2
    assert "response_format" in bodies[0]
    assert "response_format" not in bodies[1]


@respx.mock
async def test_sarvam_llm_errors_raise_llm_error() -> None:
    respx.post("https://api.sarvam.ai/v2/chat/completions").mock(
        return_value=httpx.Response(429, json={"error": "rate_limited"})
    )
    settings = Settings(SARVAM_API_KEY="sk-test")
    async with httpx.AsyncClient() as http:
        llm = SarvamLLMClient(http, settings)
        with pytest.raises(LLMError, match="llm_http_429"):
            await llm.chat_json("sys", "user")

    no_key = Settings(SARVAM_API_KEY="")
    async with httpx.AsyncClient() as http:
        llm = SarvamLLMClient(http, no_key)
        with pytest.raises(LLMError, match="sarvam_api_key_missing"):
            await llm.chat_json("sys", "user")
