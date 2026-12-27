"""Respostas de erro no formato RFC 9457 (application/problem+json), sem detalhes internos."""

from http import HTTPStatus
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from health_body_api.security.ratelimit import LimiterUnavailableError

PROBLEM_JSON = "application/problem+json"
_log = structlog.get_logger("errors")


def problem(status: int, title: str | None = None, **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": title or HTTPStatus(status).phrase,
        "status": status,
        **extra,
    }
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


def rate_limited(retry_after: int, code: str = "rate_limited") -> JSONResponse:
    response = problem(429, "Muitas tentativas. Tente de novo mais tarde.", code=code, retry_after=retry_after)
    response.headers["Retry-After"] = str(retry_after)
    return response


async def _limiter_down(_: Request, __: Exception) -> JSONResponse:
    _log.error("limiter_unavailable")
    return problem(503, "Serviço indisponível. Tente de novo em instantes.")


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    response = problem(exc.status_code)
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Só campo e tipo do erro. O valor enviado (`input`) e o contexto ficam de fora: podem ser senhas.
    errors = [
        {"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]), "code": e["type"]} for e in exc.errors()
    ]
    return problem(422, "Dados inválidos", errors=errors)


async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
    _log.error("unhandled_exception", exc_type=type(exc).__name__, exc_info=exc)
    return problem(500, "Erro interno")


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(LimiterUnavailableError, _limiter_down)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unhandled)
