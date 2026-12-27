"""Logs estruturados em JSON, sem dados pessoais.

Regras: nunca registrar corpo, cabeçalhos, parâmetros de consulta, e-mail, senha, token nem IP em
claro. O log de acesso traz só método, rota, status, duração e o id da requisição.
"""

import logging
import re
import sys
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import Request, Response

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[0-9a-fA-F-]{36}$")

_access = structlog.get_logger("access")


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level.upper(), force=True)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level.upper()]),
        cache_logger_on_first_use=True,
    )


async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Atribui um id à requisição, mede a duração e registra o acesso."""
    incoming = request.headers.get(REQUEST_ID_HEADER, "")
    request_id = incoming if _VALID_REQUEST_ID.match(incoming) else str(uuid.uuid4())
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
    finally:
        _access.info(
            "request",
            method=request.method,
            route=_route_template(request),
            status=status,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
    response.headers[REQUEST_ID_HEADER] = request_id
    return response


def _route_template(request: Request) -> str:
    """Modelo da rota (/v1/items/{id}), nunca o caminho com valores reais."""
    route = request.scope.get("route")
    return str(getattr(route, "path", "unmatched"))
