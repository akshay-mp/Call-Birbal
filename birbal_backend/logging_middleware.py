from __future__ import annotations

import json
import logging
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("birbal.http")


def _get_header(scope: Scope, name: bytes) -> str:
    target = name.lower()
    for key, value in scope.get("headers") or ():
        if key.lower() == target:
            return value.decode("latin-1")
    return ""


class StructuredRequestLoggingMiddleware:
    """Pure ASGI middleware emitting one structured JSON log line per HTTP request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        state = scope.setdefault("state", {})
        request_id = _get_header(scope, b"x-request-id") or uuid.uuid4().hex[:12]
        state["call_id"] = _get_header(scope, b"x-call-id")
        state["interaction_id"] = _get_header(scope, b"x-interaction-id")
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            log_record = {
                "event": "http_request",
                "request_id": request_id,
                "call_id": str(state.get("call_id") or ""),
                "interaction_id": str(state.get("interaction_id") or ""),
                "method": scope.get("method", ""),
                "path": scope.get("path", ""),
                "status_code": status_code,
                "latency_ms": latency_ms,
            }
            logger.info(json.dumps(log_record))
