from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class AuthenticationError(AppError):
    status_code = 401
    code = "unauthenticated"


class PermissionDenied(AppError):
    status_code = 403
    code = "forbidden"


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class Conflict(AppError):
    status_code = 409
    code = "conflict"


def _envelope(
    status_code: int, code: str, message: str, details: dict[str, Any], request_id: str | None
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details, "request_id": request_id}},
    )


def internal_error_response(request_id: str | None) -> JSONResponse:
    """Generic 500 that never leaks exception details to the client."""
    return _envelope(500, "internal_error", "An unexpected error occurred.", {}, request_id)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _handle(request: Request, exc: AppError) -> JSONResponse:
        return _envelope(
            exc.status_code, exc.code, exc.message, exc.details, getattr(request.state, "request_id", None)
        )
