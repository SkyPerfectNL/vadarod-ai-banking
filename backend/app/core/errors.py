from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class ErrorData(BaseModel):
    """Stable, safe error payload shared by all API routes."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    retryable: bool
    request_id: str
    details: Any | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorData


class BackendError(Exception):
    """An expected application error safe to return to an API client."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        retryable: bool = False,
        details: Any | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details
