"""Trusted identity helpers for protected banking actions."""
from __future__ import annotations

from fastapi import Request

from app.core.errors import BackendError


def get_authenticated_client_id(request: Request) -> str:
    resolver = getattr(request.app.state, "client_identity_resolver", None)
    client_id = resolver(request) if callable(resolver) else getattr(
        request.state, "authenticated_client_id", None
    )
    if not isinstance(client_id, str) or not client_id.strip():
        raise BackendError(
            status_code=401,
            code="AUTHENTICATION_REQUIRED",
            message="Для доступа к этому ресурсу требуется аутентификация.",
        )
    return client_id.strip()


def require_resource_owner(resource_client_id: str, authenticated_client_id: str) -> None:
    if resource_client_id != authenticated_client_id:
        raise BackendError(
            status_code=404,
            code="RESOURCE_NOT_FOUND",
            message="Запрошенный ресурс не найден.",
        )
