import logging
import os
from uuid import uuid4

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import BackendError, ErrorEnvelope
from app.core.request_id import RequestIdMiddleware, get_request_id
from app.storage.sqlite import (
    PaymentExpired,
    SQLiteStore,
    StoreConflict,
    StoreError,
    StoreNotFound,
)


logger = logging.getLogger(__name__)

app = FastAPI(title="VADAROD AI Banking Agent API", version="0.1.0")
app.state.store = SQLiteStore.from_database_url(
    os.getenv("DATABASE_URL", "sqlite:///./vadarod.db")
)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    retryable: bool = False,
    details=None,
) -> JSONResponse:
    payload = ErrorEnvelope(
        error={
            "code": code,
            "message": message,
            "retryable": retryable,
            "request_id": request_id,
            "details": details,
        }
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
    )


@app.exception_handler(BackendError)
async def backend_error_handler(request: Request, exc: BackendError) -> JSONResponse:
    return _error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        retryable=exc.retryable,
        request_id=get_request_id(request),
        details=exc.details,
    )


@app.exception_handler(StoreError)
async def store_error_handler(request: Request, exc: StoreError) -> JSONResponse:
    if isinstance(exc, PaymentExpired):
        status_code, code, message = (
            410,
            "PAYMENT_EXPIRED",
            "Срок действия платёжного черновика истёк.",
        )
    elif isinstance(exc, StoreNotFound):
        status_code, code, message = (
            404,
            "RESOURCE_NOT_FOUND",
            "Запрошенный ресурс не найден.",
        )
    elif isinstance(exc, StoreConflict):
        status_code, code, message = (
            409,
            "STATE_CONFLICT",
            "Операция недопустима для текущего состояния ресурса.",
        )
    else:
        status_code, code, message = (
            400,
            "PERSISTENCE_ERROR",
            "Не удалось выполнить операцию с сохранёнными данными.",
        )
    return _error_response(
        status_code=status_code,
        code=code,
        message=message,
        retryable=False,
        request_id=get_request_id(request),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Do not echo rejected input values: they may contain financial data.
    safe_details = [
        {
            "location": [str(part) for part in error.get("loc", ())],
            "message": error.get("msg", "Invalid value."),
            "type": error.get("type", "validation_error"),
        }
        for error in exc.errors()
    ]
    return _error_response(
        status_code=422,
        code="VALIDATION_ERROR",
        message="Переданы некорректные данные запроса.",
        retryable=False,
        request_id=get_request_id(request),
        details=safe_details,
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    safe_message = (
        exc.detail if isinstance(exc.detail, str) else "Запрос не может быть выполнен."
    )
    return _error_response(
        status_code=exc.status_code,
        code=f"HTTP_{exc.status_code}",
        message=safe_message,
        retryable=False,
        request_id=get_request_id(request),
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = get_request_id(request)
    # Do not log request bodies, headers, tokens, or exception messages.
    logger.error(
        "Unhandled backend exception request_id=%s exception_type=%s",
        request_id,
        type(exc).__name__,
    )
    return _error_response(
        status_code=500,
        code="INTERNAL_ERROR",
        message="Внутренняя ошибка сервера.",
        retryable=False,
        request_id=request_id,
    )


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    session_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    client_id: str = Field(min_length=1, max_length=128)


class SessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    client_id: str = Field(min_length=1, max_length=128)


class RejectPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(default="user_rejected", min_length=1, max_length=128)


@app.get("/api/v1/health")
def health(request: Request):
    return {
        "status": "ok",
        "service": "vadarod-ai-banking",
        "persistence": "sqlite",
        "banking_api": "not_configured",
        "payment_confirmation": "disabled",
        "request_id": get_request_id(request),
    }


@app.post("/api/v1/chat/sessions", status_code=201)
def create_chat_session(payload: SessionCreateRequest, request: Request):
    store: SQLiteStore = request.app.state.store
    session_id = f"sess_{uuid4().hex}"
    session = store.create_session(session_id, payload.client_id)
    store.append_audit_event(
        request_id=get_request_id(request),
        session_id=session_id,
        event_type="SESSION_CREATED",
        actor="user",
        outcome="success",
        metadata={"client_id": payload.client_id},
    )
    return {
        "session_id": session["session_id"],
        "created_at": session["created_at"],
        "request_id": get_request_id(request),
    }


@app.post("/api/v1/chat/messages")
def chat(payload: ChatRequest, request: Request):
    store: SQLiteStore = request.app.state.store
    try:
        session = store.get_session(payload.session_id)
    except StoreNotFound:
        # Keep compatibility with clients that send a session ID without
        # calling the optional session-creation endpoint first.
        try:
            session = store.create_session(payload.session_id, payload.client_id)
        except StoreConflict:
            session = store.get_session(payload.session_id)

    if session["client_id"] != payload.client_id:
        raise BackendError(
            status_code=403,
            code="SESSION_CLIENT_MISMATCH",
            message="Сессия не принадлежит указанному клиенту.",
        )

    # Store a bounded audit fact, not the raw bank-related chat message.
    store.append_audit_event(
        request_id=get_request_id(request),
        session_id=payload.session_id,
        event_type="USER_MESSAGE_RECEIVED",
        actor="user",
        outcome="accepted",
        metadata={"message_length": len(payload.message)},
    )

    # Honest scaffold response: no AI or bank operation is executed here.
    return {
        "session_id": payload.session_id,
        "message_id": f"msg_{uuid4().hex}",
        "status": "failed",
        "assistant_message": (
            "Backend запущен, но AI-модуль и банковский Mock API ещё не подключены. "
            "Запрос не отправлялся в банк и финансовые данные не изменялись."
        ),
        "data": None,
        "required_fields": [],
        "workflow_id": None,
        "request_id": get_request_id(request),
    }


@app.get("/api/v1/payments/{payment_id}")
def get_payment(payment_id: str, request: Request):
    store: SQLiteStore = request.app.state.store
    draft = store.get_payment_draft(payment_id)
    return {
        "payment": {
            "id": draft.payment_id,
            "status": draft.status,
            "amount": draft.amount,
            "currency": draft.currency,
            "counterparty_name": draft.counterparty_name,
            "counterparty_account_masked": draft.counterparty_account_masked,
            "payer_account_masked": draft.payer_account_masked,
            "purpose": draft.purpose,
            "review_fingerprint": draft.review_fingerprint,
            "expires_at": draft.expires_at,
            "version": draft.version,
        },
        "request_id": get_request_id(request),
    }


@app.get("/api/v1/activity")
def get_activity(
    request: Request,
    session_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    store: SQLiteStore = request.app.state.store
    if session_id is not None:
        store.get_session(session_id)
    return {
        "events": store.list_audit_events(session_id=session_id, limit=limit),
        "request_id": get_request_id(request),
    }


@app.post("/api/v1/payments/{payment_id}/confirm")
def confirm_payment(payment_id: str):
    # Fail closed until the organiser's exact sign/send contract and a
    # documented, version-bound human confirmation flow are integrated.
    raise BackendError(
        status_code=501,
        code="PAYMENT_CONFIRMATION_DISABLED",
        message="Подтверждение платежей пока отключено.",
    )


@app.post("/api/v1/payments/{payment_id}/reject")
def reject_payment(
    payment_id: str,
    request: Request,
    payload: RejectPaymentRequest | None = None,
):
    store: SQLiteStore = request.app.state.store
    reason = payload.reason if payload is not None else "user_rejected"
    draft = store.reject_payment(
        payment_id,
        request_id=get_request_id(request),
        actor="user",
        reason=reason,
    )
    if draft.status == "expired":
        raise BackendError(
            status_code=410,
            code="PAYMENT_EXPIRED",
            message="Срок действия платёжного черновика истёк; отправка не выполнялась.",
        )

    events = store.list_audit_events(session_id=draft.session_id, limit=500)
    audit_event = next(
        (
            event
            for event in events
            if event["resource_id"] == payment_id
            and event["event_type"] == "PAYMENT_REJECTED"
        ),
        None,
    )
    return {
        "payment_id": payment_id,
        "status": draft.status,
        "message": "Черновик отклонён. Отправка не выполнялась.",
        "audit_event_id": audit_event["event_id"] if audit_event else None,
        "request_id": get_request_id(request),
    }
