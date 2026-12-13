"""Domain errors and their translation into HTTP responses (one central place).

Services raise a ``DomainError``; they know nothing about HTTP. ``register_error_handlers``
maps each error to a status code and a uniform JSON body ``{"error": {"code", "message"}}``.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

# PostgreSQL's codes for a deadlock and a serialization failure: the database rolled the
# transaction back, so the client can simply try again.
RETRYABLE_SQLSTATES = frozenset({"40P01", "40001"})


class DomainError(Exception):
    """Base class of every error that is part of the business rules."""

    status_code = 400
    code = "bad_request"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(DomainError):
    status_code = 404
    code = "not_found"


class ConflictError(DomainError):
    status_code = 409
    code = "conflict"


class GoneError(DomainError):
    """An endpoint that no longer exists; the message says what replaced it."""

    status_code = 410
    code = "gone"


class RuleViolationError(DomainError):
    """The action is well-formed but a rule of the game forbids it (WIP limit, wrong stage...)."""

    status_code = 422
    code = "rule_violation"


class UnauthorizedError(DomainError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(DomainError):
    status_code = 403
    code = "forbidden"


class TooManyRequestsError(DomainError):
    status_code = 429
    code = "too_many_requests"


class AssistantDisabledError(DomainError):
    """The AI assistant has no API key in this environment; the game itself still works."""

    status_code = 503
    code = "assistant_disabled"


class AssistantUnavailableError(DomainError):
    """The language model did not answer, or its answer could not be used."""

    status_code = 503
    code = "assistant_unavailable"


def error_body(code: str, message: str, details: object | None = None) -> dict[str, object]:
    body: dict[str, object] = {"code": code, "message": message}
    if details is not None:
        body["details"] = details
    return {"error": body}


def internal_error(request: Request, exc: Exception) -> JSONResponse:
    """Log an unexpected error with its traceback and answer 500 without any detail."""
    logger.error(
        "unhandled error",
        exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(error_body("internal_error", "Internal server error"), status_code=500)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(
            error_body(exc.code, exc.message), status_code=exc.status_code, headers=headers
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"field": ".".join(str(part) for part in err["loc"][1:]), "message": err["msg"]}
            for err in exc.errors()
        ]
        return JSONResponse(
            error_body("validation_error", "Invalid request", details), status_code=422
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            error_body("http_error", str(exc.detail)),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(OperationalError)
    async def handle_operational_error(request: Request, exc: OperationalError) -> JSONResponse:
        # A safety net: the services take their locks in one order, but a deadlock that slips
        # through should read as "try again", not as a crash.
        if getattr(exc.orig, "sqlstate", None) in RETRYABLE_SQLSTATES:
            logger.warning(
                "transaction aborted by the database, the client may retry",
                extra={"path": request.url.path, "method": request.method},
            )
            return JSONResponse(
                error_body("conflict", "The boards changed meanwhile, try again"),
                status_code=409,
            )
        return internal_error(request, exc)

    @app.exception_handler(DataError)
    async def handle_data_error(request: Request, exc: DataError) -> JSONResponse:
        # A safety net behind the request schemas: a value the database refuses (for example a
        # NUL byte) is the client's mistake. No traceback: it would carry the bound parameters.
        logger.warning(
            "database refused a value",
            extra={"path": request.url.path, "method": request.method},
        )
        return JSONResponse(error_body("validation_error", "Invalid request"), status_code=422)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return internal_error(request, exc)
