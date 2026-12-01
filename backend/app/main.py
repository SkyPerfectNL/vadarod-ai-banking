import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import BackendError, ErrorEnvelope
from app.core.request_id import RequestIdMiddleware, get_request_id


logger = logging.getLogger(__name__)

app = FastAPI(title="VADAROD AI Banking Agent API", version="0.1.0")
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


@app.get("/api/v1/health")
def health(request: Request):
    return {
        "status": "ok",
        "service": "vadarod-ai-banking",
        "banking_api": "not_configured",
        "payment_confirmation": "disabled",
        "request_id": get_request_id(request),
    }


@app.post("/api/v1/chat/messages")
def chat(payload: ChatRequest, request: Request):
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


@app.post("/api/v1/payments/{payment_id}/confirm")
def confirm_payment(payment_id: str):
    # Fail closed until the documented sign/send contract, persistent state,
    # and version-bound human confirmation workflow exist.
    raise BackendError(
        status_code=501,
        code="PAYMENT_CONFIRMATION_DISABLED",
        message="Подтверждение платежей пока отключено.",
    )


@app.post("/api/v1/payments/{payment_id}/reject")
def reject_payment(payment_id: str):
    # Do not claim a rejection was persisted when no payment store exists.
    raise BackendError(
        status_code=501,
        code="PAYMENT_STORE_NOT_CONFIGURED",
        message="Отказ не сохранён: хранилище платёжных черновиков ещё не подключено.",
    )
