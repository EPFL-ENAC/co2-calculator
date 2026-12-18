"""Exception handlers for custom exceptions."""

from typing import Any

from fastapi import Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.core.exceptions import (
    InsufficientScopeError,
    PermissionDeniedError,
    RecordAccessDeniedError,
)
from app.core.logging import get_logger
from app.db import explain_db_wait

logger = get_logger(__name__)

# The frontend keys its "service unavailable, retry" message on this code.
DB_UNAVAILABLE_DETAIL = "database_unavailable"
# PgBouncer's default server_login_retry is 15 s: 30 s spans two attempts.
DB_UNAVAILABLE_RETRY_AFTER_S = "30"


async def permission_denied_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """Handle PermissionDeniedError and its subclasses.

    Returns HTTP 403 with a clear, structured error message that includes:
    - The required permission path and action
    - A human-readable message
    - Additional context for specific error types

    Args:
        request: The FastAPI request object
        exc: The exception instance (must be PermissionDeniedError or subclass)

    Returns:
        JSONResponse with status 403 and error details
    """
    # Type check: ensure this is a PermissionDeniedError
    if not isinstance(exc, PermissionDeniedError):
        # Fallback for unexpected exception types
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": "Permission denied"},
        )

    # Build the permission string (e.g., "modules.headcount.view")
    permission_string = f"{exc.required_permission}.{exc.action}"

    # Build the error detail message
    detail = f"Permission denied: {exc.message}"

    # Log the permission denial
    logger.warning(
        "Permission denied",
        extra={
            "required_permission": exc.required_permission,
            "action": exc.action,
            "permission_string": permission_string,
            "message": exc.message,
            "exception_type": type(exc).__name__,
            "path": request.url.path,
            "method": request.method,
        },
    )

    # Build response content
    content: dict[str, Any] = {
        "detail": detail,
        "permission": {
            "path": exc.required_permission,
            "action": exc.action,
            "required": permission_string,
        },
    }

    # Add type-specific context
    if isinstance(exc, InsufficientScopeError):
        content["scope"] = {}
        if exc.user_scope:
            content["scope"]["user_scope"] = exc.user_scope
        if exc.required_scope:
            content["scope"]["required_scope"] = exc.required_scope

    if isinstance(exc, RecordAccessDeniedError):
        content["record"] = {}
        if exc.record_id is not None:
            content["record"]["id"] = str(exc.record_id)
        if exc.reason:
            content["record"]["reason"] = exc.reason

    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content=content,
    )


async def db_unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
    """503 JSON, not Starlette's bare 500, when the database is unavailable.

    Only this pod's pool checkout timeout, a lost or never-established
    connection (``connection_invalidated``, set by ``count_connect_failure``
    for connect failures), or a full bouncer/server (``explain_db_wait``)
    qualifies, whatever the DBAPIError subclass (psycopg can report a lost
    connection as InterfaceError). Any other error is re-raised: a 500.
    """
    unavailable = isinstance(exc, SQLAlchemyTimeoutError)
    if isinstance(exc, DBAPIError):
        unavailable = exc.connection_invalidated or (
            exc.orig is not None and explain_db_wait(exc.orig) is not None
        )
    if not unavailable:
        raise exc
    # One line, no traceback: an outage is not a code path to debug, and
    # handle_error has already logged which layer ran out (explain_db_wait).
    # The driver message only: str(DBAPIError) holds the SQL and its bound
    # parameters, which can carry user data.
    reason = exc.orig if isinstance(exc, DBAPIError) else exc
    logger.error(
        "Database unavailable, answering 503: %s",
        reason,
        extra={
            "event": "db_unavailable",
            "exception_type": type(exc).__name__,
            "path": request.url.path,
            "method": request.method,
        },
    )
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": DB_UNAVAILABLE_DETAIL},
        headers={"Retry-After": DB_UNAVAILABLE_RETRY_AFTER_S},
    )
