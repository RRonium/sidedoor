"""Pure ASGI middleware (safe for streaming responses):

  * request ids: honours a sane incoming X-Request-ID or makes one, echoes it back, and puts it on
    every log line written while the request is handled
  * an access log line per API request, with status and duration, plus HTTP metrics
  * a request body size cap (profiles are tiny; anything large is refused with 413)
  * conservative security headers, and no caching of API answers"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..obs import Metrics, request_id_var

log = logging.getLogger("sidedoor.http")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


class RequestContext:
    def __init__(self, app: ASGIApp, *, metrics: Metrics, max_body_bytes: int = 64 * 1024) -> None:
        self.app, self.metrics, self.max_body_bytes = app, metrics, max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode(errors="replace") for k, v in scope.get("headers", [])}
        incoming = headers.get("x-request-id", "")
        rid = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex[:16]
        token = request_id_var.set(rid)
        path = scope.get("path", "")
        status = {"code": 500}
        t0 = time.monotonic()

        async def send_wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                h = MutableHeaders(scope=message)
                h["x-request-id"] = rid
                for k, v in SECURITY_HEADERS.items():
                    h.setdefault(k, v)
                if path.startswith("/api/"):
                    h.setdefault("cache-control", "no-store")
            await send(message)

        try:
            length = headers.get("content-length", "")
            if length.isdigit() and int(length) > self.max_body_bytes:
                await self._too_large(send_wrapped, rid)
                return
            if not length.isdigit() and scope.get("method") in ("POST", "PUT", "PATCH", "DELETE"):
                # No declared length (chunked): read up to the cap before the app sees anything.
                receive = await self._bounded(receive)
                if receive is None:
                    await self._too_large(send_wrapped, rid)
                    return
            await self.app(scope, receive, send_wrapped)
        finally:
            if path.startswith("/api/"):
                ms = round((time.monotonic() - t0) * 1000, 1)
                self.metrics.inc(f"http_{status['code'] // 100}xx")
                level = logging.WARNING if status["code"] >= 500 else logging.INFO
                log.log(level, "%s %s %s", scope.get("method"), path, status["code"],
                        extra={"status": status["code"], "duration_ms": ms})
            request_id_var.reset(token)

    async def _bounded(self, receive: Receive) -> Receive | None:
        """The whole body replayed as one message, or None once it passes the cap."""
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            body += message.get("body", b"")
            if len(body) > self.max_body_bytes:
                return None
            if not message.get("more_body"):
                message = {"type": "http.request", "body": bytes(body), "more_body": False}
                break
        pending: list[Message] = [message]

        async def replay() -> Message:
            return pending.pop() if pending else await receive()

        return replay

    async def _too_large(self, send: Send, rid: str) -> None:
        msg = f"Request body is larger than {self.max_body_bytes // 1024} KB."
        body = json.dumps({"error": {"code": "payload_too_large", "message": msg, "request_id": rid},
                           "detail": msg}).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
