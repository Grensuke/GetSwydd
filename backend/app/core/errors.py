"""Domain exception hierarchy and consistent REST error envelope."""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import get_logger

logger = get_logger(__name__)


class AppError(Exception):
    """Base domain error serialized as {error: {code, message, details}}."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details


class ValidationDomainError(AppError):
    """Input or domain validation failure (422)."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "VALIDATION_ERROR"


class UnauthorizedError(AppError):
    """Authentication required or invalid credentials (401)."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "UNAUTHORIZED"


class ForbiddenError(AppError):
    """Authenticated user lacks permission (403)."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "FORBIDDEN"


class NotFoundError(AppError):
    """Requested resource does not exist or is not owned by user (404)."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "NOT_FOUND"


class ConflictError(AppError):
    """Resource conflict such as duplicate email or file hash (409)."""

    status_code = status.HTTP_409_CONFLICT
    code = "CONFLICT"


class RateLimitExceededError(AppError):
    """Caller or upstream quota limit reached (429)."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "RATE_LIMITED"


class UpstreamServiceError(AppError):
    """External API/LLM failure (502)."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "UPSTREAM_ERROR"


class PrivacyGateError(AppError):
    """Blocked attempt to send real user data to free-tier Gemini (403)."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "PRIVACY_GATE_BLOCKED"


class PolicyViolationError(AppError):
    """Blocked ingestion method or disabled/prohibited source per source_policy.json (403)."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "SOURCE_POLICY_VIOLATION"


def error_envelope(code: str, message: str, details: Any = None) -> dict[str, Any]:
    """Build standard API error payload."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Attach domain, validation, and fallback exception handlers."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_envelope(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=error_envelope(
                "VALIDATION_ERROR",
                "Please check the submitted fields and try again.",
                jsonable_encoder(exc.errors()),
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled application error",
            extra={"extra_fields": {"err": type(exc).__name__}},
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=error_envelope(
                "INTERNAL_ERROR",
                "Something went wrong on our side. Please try again shortly.",
                None,
            ),
        )
