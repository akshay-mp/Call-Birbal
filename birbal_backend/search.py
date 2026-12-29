from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx
from pydantic import BaseModel

from birbal_backend.config import Settings

logger = logging.getLogger("birbal.search")


class SearchResult(BaseModel):
    title: str
    snippet: str
    url: str = ""
    source: str = ""


class SearchUnavailableError(Exception):
    """Raised when no web search provider is configured or all providers fail."""


class WebSearchClient:
    """Parallel web search client supporting Tavily and Serper with smart racing."""

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http_client
        self._settings = settings

    @property
    def configured_providers(self) -> list[str]:
        providers: list[str] = []
        if self._settings.tavily_api_key.strip():
            providers.append("tavily")
        if self._settings.serper_api_key.strip():
            providers.append("serper")
        return providers

    async def _search_tavily(self, query: str, timeout: float) -> list[SearchResult]:
        resp = await self._http.post(
            "https://api.tavily.com/search",
            headers={
                "Authorization": f"Bearer {self._settings.tavily_api_key.strip()}",
                "Content-Type": "application/json",
            },
            json={
                "query": query,
                "search_depth": "basic",
                "max_results": 5,
                "include_answer": False,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        results: list[SearchResult] = []
        for item in data.get("results") or []:
            if not isinstance(item, dict):
                continue
            snippet = str(item.get("content") or "").strip()
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            if snippet or title:
                results.append(
                    SearchResult(title=title, snippet=snippet, url=url, source="tavily")
                )
        return results

    async def _search_serper(self, query: str, timeout: float) -> list[SearchResult]:
        resp = await self._http.post(
            "https://google.serper.dev/search",
            headers={
                "X-API-KEY": self._settings.serper_api_key.strip(),
                "Content-Type": "application/json",
            },
            json={
                "q": query,
                "gl": "in",
                "hl": "en",
                "num": 5,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        results: list[SearchResult] = []

        answer_box = data.get("answerBox")
        if isinstance(answer_box, dict):
            snippet_parts = [
                str(answer_box.get(k) or "").strip()
                for k in ("answer", "snippet", "result")
            ]
            snippet = " ".join(p for p in snippet_parts if p)
            if snippet:
                results.append(
                    SearchResult(
                        title=str(answer_box.get("title") or "Answer Box").strip(),
                        snippet=snippet,
                        url=str(answer_box.get("link") or "").strip(),
                        source="serper",
                    )
                )

        kg = data.get("knowledgeGraph")
        if isinstance(kg, dict):
            desc = str(kg.get("description") or "").strip()
            title = str(kg.get("title") or "").strip()
            if desc:
                results.append(
                    SearchResult(
                        title=title or "Knowledge Graph",
                        snippet=desc,
                        url=str(kg.get("website") or "").strip(),
                        source="serper",
                    )
                )

        for item in data.get("organic") or []:
            if not isinstance(item, dict):
                continue
            snippet = str(item.get("snippet") or "").strip()
            title = str(item.get("title") or "").strip()
            url = str(item.get("link") or "").strip()
            date = str(item.get("date") or "").strip()
            if date and snippet:
                snippet = f"({date}) {snippet}"
            if snippet or title:
                results.append(
                    SearchResult(title=title, snippet=snippet, url=url, source="serper")
                )
        return results

    def _merge_results(self, batches: list[list[SearchResult]]) -> list[SearchResult]:
        merged: list[SearchResult] = []
        seen_keys: set[str] = set()
        for batch in batches:
            for item in batch:
                dedupe_key = (item.url or f"{item.title}:{item.snippet[:80]}").lower().strip()
                if dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)
                merged.append(item)
        return merged[:8]

    async def _cancel_tasks(self, tasks: set[asyncio.Task[list[SearchResult]]]) -> None:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def search(
        self,
        query: str,
        timeout_seconds: float | None = None,
    ) -> list[SearchResult]:
        providers = self.configured_providers
        if not providers:
            raise SearchUnavailableError("no_search_provider_configured")

        base_timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else self._settings.search_timeout_seconds
        )
        total_timeout = max(0.2, base_timeout)
        task_map: dict[asyncio.Task[list[SearchResult]], str] = {}
        if "tavily" in providers:
            task_map[asyncio.create_task(self._search_tavily(query, total_timeout))] = "tavily"
        if "serper" in providers:
            task_map[asyncio.create_task(self._search_serper(query, total_timeout))] = "serper"

        # Single provider fast path
        if len(task_map) == 1:
            only_task = next(iter(task_map))
            only_name = task_map[only_task]
            try:
                results = await asyncio.wait_for(only_task, timeout=total_timeout)
            except BaseException as exc:
                logger.warning(
                    "search_provider_failed provider=%s error=%s",
                    only_name,
                    type(exc).__name__,
                )
                raise SearchUnavailableError("all_search_providers_failed") from exc
            return self._merge_results([results])

        # Multi-provider smart race: wait for first completion, then short grace for the second.
        deadline = time.monotonic() + total_timeout
        pending: set[asyncio.Task[list[SearchResult]]] = set(task_map.keys())
        batches: list[list[SearchResult]] = []
        any_succeeded = False

        done, pending = await asyncio.wait(
            pending,
            timeout=total_timeout,
            return_when=asyncio.FIRST_COMPLETED,
        )

        has_non_empty = False
        for task in done:
            name = task_map[task]
            try:
                res = task.result()
                any_succeeded = True
                batches.append(res)
                if res:
                    has_non_empty = True
            except BaseException as exc:
                logger.warning(
                    "search_provider_failed provider=%s error=%s",
                    name,
                    type(exc).__name__,
                )

        if pending:
            remaining = max(0.0, deadline - time.monotonic())
            wait_for = (
                min(self._settings.search_grace_seconds, remaining)
                if has_non_empty
                else remaining
            )
            if wait_for > 0:
                more_done, pending = await asyncio.wait(
                    pending,
                    timeout=wait_for,
                    return_when=asyncio.ALL_COMPLETED,
                )
                for task in more_done:
                    name = task_map[task]
                    try:
                        res = task.result()
                        any_succeeded = True
                        batches.append(res)
                    except BaseException as exc:
                        logger.warning(
                            "search_provider_failed provider=%s error=%s",
                            name,
                            type(exc).__name__,
                        )

        if pending:
            await self._cancel_tasks(pending)

        if not any_succeeded:
            raise SearchUnavailableError("all_search_providers_failed")

        return self._merge_results(batches)
