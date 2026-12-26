from typing import Any


class GnapakError(Exception):
    """Base application exception mapped to structured HTTP error envelopes."""

    status_code: int = 400
    code: str = "bad_request"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}


class AuthenticationError(GnapakError):
    status_code = 401
    code = "unauthorized"


class AuthorizationError(GnapakError):
    status_code = 403
    code = "forbidden"


class NotFoundError(GnapakError):
    status_code = 404
    code = "not_found"


class ConflictError(GnapakError):
    status_code = 409
    code = "conflict"


class ValidationError(GnapakError):
    status_code = 422
    code = "validation_error"


class RateLimitError(GnapakError):
    status_code = 429
    code = "rate_limit_exceeded"
