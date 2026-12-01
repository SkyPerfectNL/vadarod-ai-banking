"""Resolve a client identity established by trusted authentication middleware.

The chat payload's client_id is never an authentication credential. The host
application must validate its bearer/session credential and set
request.state.authenticated_client_id before protected routes are reached.
"""
from __future__ import annotations

from fastapi import Request

from app.core.errors import BackendError


def get_authenticated_client_id(request: Request) -> str:
    """Return the client identity attached by trusted middleware or fail closed."""
    resolver = getattr(request.app.state, "client_identity_resolver", None)
    if callable(resolver):
        client_id = resolver(request)
    else:
        client_id = getattr(request.state, "authenticated_client_id", None)

    if not isinstance(client_id, str) or not client_id.strip():
        raise BackendError(
            status_code=401,
            code="AUTHENTICATION_REQUIRED",
            message="Для доступа к этому ресурсу требуется аутентификация.",
        )
    return client_id.strip()


def assert_client_id_claim(asserted_client_id: str, authenticated_client_id: str) -> None:
    """Keep the legacy JSON field as an assertion, never as the source of identity."""
    if asserted_client_id != authenticated_client_id:
        raise BackendError(
            status_code=403,
            code="CLIENT_IDENTITY_MISMATCH",
            message="Указанный client_id не совпадает с аутентифицированным клиентом.",
        )


def require_resource_owner(resource_client_id: str, authenticated_client_id: str) -> None:
    """Hide foreign resource existence while enforcing client-level ownership."""
    if resource_client_id != authenticated_client_id:
        raise BackendError(
            status_code=404,
            code="RESOURCE_NOT_FOUND",
            message="Запрошенный ресурс не найден.",
        )
