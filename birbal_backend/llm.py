from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from birbal_backend.config import Settings

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


class LLMError(Exception):
    """Raised when the Sarvam LLM request fails or returns unusable output."""


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = _THINK_BLOCK_RE.sub("", raw_text).strip()
    fence_match = _CODE_FENCE_RE.match(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMError("invalid_json_response") from None
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError("invalid_json_response") from exc

    if not isinstance(parsed, dict):
        raise LLMError("expected_json_object")
    return parsed


class SarvamLLMClient:
    """Async client for Sarvam AI Chat Completions V2 API."""

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http_client
        self._settings = settings

    def _build_payload(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
        include_response_format: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self._settings.sarvam_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        effort = self._settings.sarvam_reasoning_effort.strip().lower()
        if effort in {"null", "none"}:
            payload["reasoning_effort"] = None
        elif effort:
            payload["reasoning_effort"] = effort

        if include_response_format:
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 350,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        api_key = self._settings.sarvam_api_key.strip()
        if not api_key:
            raise LLMError("sarvam_api_key_missing")

        base_url = self._settings.sarvam_base_url.rstrip("/")
        url = f"{base_url}/chat/completions"
        headers = {
            "api-subscription-key": api_key,
            "Content-Type": "application/json",
        }
        budget = max(
            0.3,
            timeout_seconds if timeout_seconds is not None else self._settings.llm_timeout_seconds,
        )
        deadline = time.monotonic() + budget
        use_rf = bool(self._settings.sarvam_use_response_format)

        resp: httpx.Response | None = None
        for attempt in range(2):
            remaining = max(0.3, deadline - time.monotonic())
            include_rf = use_rf if attempt == 0 else False
            payload = self._build_payload(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                include_response_format=include_rf,
            )
            try:
                resp = await self._http.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=remaining,
                )
                resp.raise_for_status()
                break
            except httpx.TimeoutException as exc:
                raise LLMError("llm_timeout") from exc
            except httpx.HTTPStatusError as exc:
                # Some model endpoints reject response_format with 400/422; retry once without it.
                if (
                    attempt == 0
                    and include_rf
                    and exc.response.status_code in {400, 422}
                    and (deadline - time.monotonic()) > 1.5
                ):
                    continue
                raise LLMError(f"llm_http_{exc.response.status_code}") from exc
            except httpx.HTTPError as exc:
                raise LLMError("llm_network_error") from exc

        if resp is None:
            raise LLMError("llm_no_response")

        try:
            body = resp.json()
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError("llm_malformed_response") from exc

        if not isinstance(content, str) or not content.strip():
            raise LLMError("llm_empty_content")

        return _parse_json_object(content)
