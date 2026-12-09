"""Request-id propagation and the single request_finished log per request."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, override
from uuid import uuid4

import structlog
from starlette.middleware.base import BaseHTTPMiddleware

from dice_api.shared.errors import AppError, problem_response

if TYPE_CHECKING:
    from starlette.middleware.base import RequestResponseEndpoint
    from starlette.requests import Request
    from starlette.responses import Response

logger = structlog.get_logger()


class RequestContextMiddleware(BaseHTTPMiddleware):
    @override
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("X-Request-Id") or str(uuid4())
        request.state.request_id = request_id
        request.state.problem_type = None
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.exception("unhandled_error", error=type(exc).__name__)
            response = problem_response(request, AppError("internal-error"))
        response.headers["X-Request-Id"] = request_id
        route = request.scope.get("route")
        path_template = getattr(route, "path", request.url.path)
        extra = {"problem_type": request.state.problem_type} if request.state.problem_type else {}
        if response.status_code >= 500:
            log = logger.error
        elif response.status_code in (401, 403, 409, 429):
            log = logger.warning
        else:
            log = logger.info
        log(
            "request_finished",
            method=request.method,
            path_template=path_template,
            status=response.status_code,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
            **extra,
        )
        structlog.contextvars.clear_contextvars()
        return response
