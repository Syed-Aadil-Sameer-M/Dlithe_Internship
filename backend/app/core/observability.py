import json
import logging
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

from fastapi import Request
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

CORRELATION_ID_HEADER = "X-Correlation-ID"
_SAFE_CORRELATION_ID = re.compile(r"[A-Za-z0-9._-]{1,64}\Z")
_correlation_id: ContextVar[str | None] = ContextVar(
    "research_correlation_id",
    default=None,
)
_logger = logging.getLogger("app.observability")


def new_correlation_id(value: str | None = None) -> str:
    if value is not None and _SAFE_CORRELATION_ID.fullmatch(value):
        return value
    return uuid4().hex


@contextmanager
def bind_correlation_id(value: str | None) -> Iterator[None]:
    token = _correlation_id.set(value)
    try:
        yield
    finally:
        _correlation_id.reset(token)


def log_event(
    level: int,
    event: str,
    *,
    job_id: str | None = None,
    stage: str | None = None,
    duration_ms: int | None = None,
    outcome: str | None = None,
    error_code: str | None = None,
    method: str | None = None,
    route: str | None = None,
    status_code: int | None = None,
) -> None:
    payload: dict[str, str | int] = {"event": event}
    correlation_id = _correlation_id.get()
    if correlation_id is not None:
        payload["correlation_id"] = correlation_id
    for key, value in (
        ("job_id", job_id),
        ("stage", stage),
        ("outcome", outcome),
        ("error_code", error_code),
        ("method", method),
        ("route", route),
    ):
        if value is not None:
            payload[key] = value
    if duration_ms is not None:
        payload["duration_ms"] = max(0, duration_ms)
    if status_code is not None:
        payload["status_code"] = status_code
    _logger.log(level, json.dumps(payload, sort_keys=True, separators=(",", ":")))


async def correlation_id_middleware(
    request: Request,
    call_next: RequestResponseEndpoint,
) -> Response:
    correlation_id = new_correlation_id(request.headers.get(CORRELATION_ID_HEADER))
    request.state.correlation_id = correlation_id
    started_at = time.perf_counter()
    with bind_correlation_id(correlation_id):
        try:
            response = await call_next(request)
        except Exception:
            log_event(
                logging.ERROR,
                "http_request_failed",
                method=request.method,
                route=_route_template(request),
                status_code=500,
                duration_ms=int((time.perf_counter() - started_at) * 1000),
                outcome="error",
            )
            raise
        response.headers[CORRELATION_ID_HEADER] = correlation_id
        log_event(
            logging.WARNING if response.status_code >= 500 else logging.INFO,
            "http_request_completed",
            method=request.method,
            route=_route_template(request),
            status_code=response.status_code,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            outcome="error" if response.status_code >= 400 else "success",
        )
        return response


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", "unmatched")
