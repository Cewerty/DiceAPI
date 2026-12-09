"""Problem details (RFC 9457) error catalog and handlers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import structlog
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = structlog.get_logger()

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fastapi import FastAPI, Request

PROBLEM_MEDIA_TYPE = "application/problem+json"


class Problem(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str
    title: str
    status: int
    detail: str
    request_id: str
    instance: str


def problem_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    schema = Problem.model_json_schema()
    return {
        status: {
            "description": "Problem details (RFC 9457)",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": schema}},
        }
        for status in statuses
    }


@dataclass(frozen=True, slots=True)
class _Problem:
    status: int
    title: str
    detail: str


CATALOG: dict[str, _Problem] = {
    "malformed-request": _Problem(400, "Malformed request", "Request body is not valid JSON."),
    "invalid-idempotency-key": _Problem(400, "Invalid idempotency key", "Idempotency-Key is missing or invalid."),
    "invalid-cursor": _Problem(400, "Invalid cursor", "Cursor does not match the query filters."),
    "validation-failed": _Problem(422, "Request validation failed", "Request validation failed."),
    "authentication-required": _Problem(401, "Authentication required", "Authentication is required."),
    "token-expired": _Problem(401, "Token expired", "Access token has expired."),
    "invalid-credentials": _Problem(401, "Invalid credentials", "Email or password is incorrect."),
    "invalid-refresh-token": _Problem(401, "Invalid refresh token", "Refresh token is invalid."),
    "refresh-token-reused": _Problem(401, "Refresh token reused", "Refresh token has already been used."),
    "email-already-exists": _Problem(409, "Email already exists", "An account with this email already exists."),
    "conflict": _Problem(409, "Conflict", "Request conflicts with the current state."),
    "forbidden": _Problem(403, "Forbidden", "Access is denied."),
    "payload-too-large": _Problem(413, "Payload too large", "Request body is too large."),
    "unsupported-media-type": _Problem(415, "Unsupported media type", "Unsupported request content type."),
    "http-error": _Problem(400, "HTTP error", "Request failed."),
    "idempotency-payload-mismatch": _Problem(
        409,
        "Idempotency payload mismatch",
        "Idempotency-Key was already used with a different request body.",
    ),
    "idempotency-in-progress": _Problem(
        409,
        "Idempotency request in progress",
        "A request with this Idempotency-Key is still in progress.",
    ),
    "rate-limit-exceeded": _Problem(429, "Rate limit exceeded", "Too many requests, retry later."),
    "not-found": _Problem(404, "Not found", "Resource not found."),
    "method-not-allowed": _Problem(405, "Method not allowed", "Method is not allowed for this resource."),
    "dice-notation-invalid": _Problem(422, "Invalid dice notation", "Dice notation could not be parsed."),
    "dice-expression-invalid": _Problem(422, "Invalid dice expression", "Dice expression is invalid."),
    "dice-limit-exceeded": _Problem(422, "Dice limit exceeded", "Dice limit exceeded."),
    "internal-error": _Problem(500, "Internal server error", "Internal server error."),
    "service-unavailable": _Problem(503, "Service unavailable", "Service is unavailable."),
}


class AppError(Exception):
    def __init__(
        self,
        slug: str,
        *,
        detail: str | None = None,
        extensions: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        status: int | None = None,
        title: str | None = None,
    ) -> None:
        problem = CATALOG[slug]
        super().__init__(slug)
        self.slug = slug
        self.status = status if status is not None else problem.status
        self.title = title or problem.title
        self.detail = detail or problem.detail
        self.extensions = dict(extensions or {})
        self.headers = dict(headers or {})


def problem_response(request: Request, error: AppError) -> JSONResponse:
    request_id = request.state.request_id
    request.state.problem_type = error.slug
    body = {
        **error.extensions,
        "type": f"urn:dice:error:{error.slug}",
        "title": error.title,
        "status": error.status,
        "detail": error.detail,
        "request_id": request_id,
        "instance": f"urn:uuid:{request_id}",
    }
    headers = {"X-Request-Id": request_id, **error.headers}
    return JSONResponse(body, status_code=error.status, media_type=PROBLEM_MEDIA_TYPE, headers=headers)


def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    slug = {
        400: "malformed-request",
        401: "authentication-required",
        403: "forbidden",
        404: "not-found",
        405: "method-not-allowed",
        409: "conflict",
        413: "payload-too-large",
        415: "unsupported-media-type",
        429: "rate-limit-exceeded",
    }.get(exc.status_code)
    if slug is None:
        if 400 <= exc.status_code < 500:
            error = AppError(
                "http-error",
                status=exc.status_code,
                title=str(exc.detail),
                detail="Request failed.",
            )
        else:
            error = AppError("internal-error")
        return problem_response(request, error)
    headers = {"Allow": exc.headers["Allow"]} if exc.headers is not None and "Allow" in exc.headers else None
    return problem_response(request, AppError(slug, headers=headers))


def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    if any(error["type"] == "json_invalid" for error in errors):
        return problem_response(request, AppError("malformed-request"))
    details = [{"loc": list(error["loc"]), "msg": error["msg"], "code": error["type"]} for error in errors]
    return problem_response(
        request,
        AppError("validation-failed", extensions={"errors": details}),
    )


def _handle_app_error(request: Request, exc: Exception) -> JSONResponse:
    return problem_response(request, cast("AppError", exc))


def _handle_validation_error(request: Request, exc: Exception) -> JSONResponse:
    return _validation_error(request, cast("RequestValidationError", exc))


def _handle_http_error(request: Request, exc: Exception) -> JSONResponse:
    return _http_error(request, cast("StarletteHTTPException", exc))


def _handle_malformed(request: Request, _exc: Exception) -> JSONResponse:
    return problem_response(request, AppError("malformed-request"))


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_error)
    app.add_exception_handler(json.JSONDecodeError, _handle_malformed)
    app.add_exception_handler(UnicodeDecodeError, _handle_malformed)
