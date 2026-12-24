"""One error shape for every failure the API can return:

    {"error": {"code": "search_busy", "message": "...", "request_id": "...", ...}, "detail": "..."}

`code` is stable and machine-readable; `message` is written for a person; `detail` repeats the
message for clients that expect FastAPI's default shape. Internal errors never leak a traceback."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..obs import request_id_var
from ..tinyfish import TinyFishError

log = logging.getLogger("sidedoor.api")

STATUS_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
                405: "method_not_allowed", 409: "conflict", 413: "payload_too_large", 422: "invalid_input",
                429: "too_many_requests", 500: "internal_error", 501: "not_implemented",
                502: "upstream_error", 503: "unavailable"}


_CRASH_MESSAGE = "Something went wrong on our side. The request id helps us find it."


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, *, retry_after: int | None = None,
                 **extra: Any) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.retry_after, self.extra = status, code, message, retry_after, extra


def error_response(status: int, code: str, message: str, *, retry_after: int | None = None,
                   **extra: Any) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "request_id": request_id_var.get(), **extra},
            "detail": message}
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    return JSONResponse(body, status_code=status, headers=headers)


def _field(loc: tuple) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path")]
    return ".".join(parts) or "body"


class CrashGuard:
    """Turns an unhandled error into the usual 500 envelope inside the middleware stack. Starlette's own
    catch-all runs outside it, where the request id, security and CORS headers are already gone."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        started = False

        async def send_wrapped(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, send_wrapped)
        except Exception as exc:
            if scope["type"] != "http" or started:
                raise
            log.error("unhandled error", exc_info=exc)
            await error_response(500, "internal_error", _CRASH_MESSAGE)(scope, receive, send)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_req: Request, exc: ApiError):
        return error_response(exc.status, exc.code, exc.message, retry_after=exc.retry_after, **exc.extra)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_req: Request, exc: StarletteHTTPException):
        message = exc.detail if isinstance(exc.detail, str) else STATUS_CODES.get(exc.status_code, "error")
        return error_response(exc.status_code, STATUS_CODES.get(exc.status_code, f"http_{exc.status_code}"), message)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_req: Request, exc: RequestValidationError):
        fields = [{"field": _field(tuple(e.get("loc", ()))), "message": str(e.get("msg", "")).removeprefix("Value error, ")}
                  for e in exc.errors()]
        first = fields[0] if fields else {"field": "body", "message": "invalid"}
        return error_response(422, "invalid_input", f"{first['field']}: {first['message']}", fields=fields)

    @app.exception_handler(TinyFishError)
    async def _tinyfish(_req: Request, exc: TinyFishError):
        status = {"missing_api_key": 503, "circuit_open": 503, "daily_budget_reached": 402,
                  "agent_disabled": 402}.get(exc.code, 502)
        return error_response(status, exc.code, exc.message or "TinyFish call failed", product=exc.product)

    @app.exception_handler(Exception)
    async def _crash(_req: Request, exc: Exception):
        log.error("unhandled error", exc_info=exc)
        return error_response(500, "internal_error", _CRASH_MESSAGE)
