"""Opt-in local-only demo authentication."""
from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import Request
from app.core.errors import BackendError


def configure_demo_auth(app: Any) -> str | None:
    enabled = os.getenv("VADAROD_DEMO_AUTH_ENABLED", "false").strip().casefold() == "true"
    if not enabled:
        app.state.demo_mode = False
        return None
    environment = os.getenv("APP_ENV", "production").strip().casefold()
    if environment not in {"development", "demo"}:
        raise RuntimeError("Demo auth can only run in APP_ENV=development or demo.")
    token = os.getenv("VADAROD_DEMO_TOKEN", "")
    if len(token) < 32:
        raise RuntimeError("VADAROD_DEMO_TOKEN must contain at least 32 characters.")
    client_id = os.getenv("VADAROD_DEMO_CLIENT_ID", "2000000021").strip()
    if not client_id.isdigit() or len(client_id) > 18:
        raise RuntimeError("VADAROD_DEMO_CLIENT_ID must be numeric.")

    def resolve_identity(request: Request) -> str:
        scheme, separator, supplied_token = request.headers.get("authorization", "").partition(" ")
        if not separator or scheme.casefold() != "bearer" or not hmac.compare_digest(supplied_token, token):
            raise BackendError(status_code=401, code="AUTHENTICATION_REQUIRED",
                               message="Для доступа к demo-режиму требуется локальный bearer-токен.")
        return client_id

    app.state.demo_mode = True
    app.state.client_identity_resolver = resolve_identity
    return client_id
