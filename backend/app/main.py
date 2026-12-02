import logging
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import uuid4

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.errors import BackendError, ErrorEnvelope
from app.core.request_id import RequestIdMiddleware, get_request_id
from app.core.identity import assert_client_id_claim, get_authenticated_client_id, require_resource_owner
from vadarod_agent import AgentContext, AgentInput, AgentOrchestrator
from vadarod_agent.models import AgentIntent, AgentStatus, ToolError, ToolName, ToolResult

from app.agent.tool_executor import ToolExecutor, UnavailableBankingAdapter
from app.banking.http_adapter import BankingApiError, BankingMockHttpAdapter
from app.banking.demo_adapter import DemoBankingAdapter
from app.core.demo_auth import configure_demo_auth
from app.storage.sqlite import (
    PaymentExpired,
    SQLiteStore,
    StoreConflict,
    StoreError,
    StoreNotFound,
)
from app.explainability import router as explainability_router


logger = logging.getLogger(__name__)


def _ensure_session_workflow(
    store: SQLiteStore,
    *,
    workflow_id: str,
    session_id: str,
    intent: str,
    initial_status: str,
) -> None:
    """Create a workflow once, then resume it only inside its owning session."""
    try:
        workflow = store.get_workflow(workflow_id)
    except StoreNotFound:
        try:
            workflow = store.create_workflow(
                workflow_id=workflow_id,
                session_id=session_id,
                intent=intent,
                status=initial_status,
            )
        except StoreConflict:
            # A concurrent request may have created the same workflow.
            workflow = store.get_workflow(workflow_id)

    if workflow.session_id != session_id or workflow.intent != intent:
        raise BackendError(
            status_code=404,
            code="RESOURCE_NOT_FOUND",
            message="Запрошенный ресурс не найден.",
        )


def _payment_tool_is_authorized(stored_context, message: str, tool_call) -> bool:
    """Require a persisted one-time user gate before any payment draft write."""
    if not isinstance(stored_context, dict):
        return False

    attempt_id = stored_context.get("payment_attempt_id")
    if not isinstance(attempt_id, str) or not attempt_id:
        return False
    if tool_call.tool_call_id != attempt_id:
        return False
    if stored_context.get("active_intent") != AgentIntent.PREPARE_NEW_PAYMENT.value:
        return False

    slots = stored_context.get("collected_slots")
    arguments = getattr(tool_call, "arguments", None)
    payment = arguments.get("validated_payment") if isinstance(arguments, dict) else None
    if not isinstance(slots, dict) or not isinstance(payment, dict):
        return False

    approved_account = slots.get("account")
    approved_counterparty = slots.get("counterparty")
    approved_purpose = slots.get("purpose")
    submitted_account = payment.get("account_id")
    submitted_counterparty = payment.get("counterparty")
    submitted_purpose = payment.get("purpose")
    if (
        not isinstance(approved_account, str)
        or not re.fullmatch(r"\d{4}", approved_account)
        or submitted_account != approved_account
        or not isinstance(approved_counterparty, str)
        or not isinstance(submitted_counterparty, str)
        or submitted_counterparty.strip().casefold() != approved_counterparty.strip().casefold()
        or not isinstance(approved_purpose, str)
        or not isinstance(submitted_purpose, str)
        or submitted_purpose.strip() != approved_purpose.strip()
        or payment.get("currency") != slots.get("currency")
    ):
        return False
    try:
        approved_amount = Decimal(str(slots.get("amount")))
        submitted_amount = Decimal(str(payment.get("amount")))
    except (InvalidOperation, TypeError, ValueError):
        return False
    if (
        not approved_amount.is_finite()
        or not submitted_amount.is_finite()
        or approved_amount != submitted_amount
    ):
        return False

    answer = " ".join(message.strip().casefold().replace("ё", "е").split())
    confirmation_answers = {
        "да", "подтверждаю", "подтвердить", "создавай", "создать", "yes"
    }
    retry_answers = {
        "повтори", "повторить", "повтори создание", "повторить создание", "retry"
    }

    initial_confirmation = (
        stored_context.get("payment_confirmation_pending") is True
        and stored_context.get("payment_retry_pending") is not True
        and answer in confirmation_answers
    )
    recovery_confirmation = (
        stored_context.get("payment_retry_pending") is True
        and stored_context.get("payment_confirmation_pending") is not True
        and answer in retry_answers
    )
    return initial_confirmation or recovery_confirmation


app = FastAPI(title="VADAROD AI Banking Agent API", version="0.1.0")
app.state.store = SQLiteStore.from_database_url(
    os.getenv("DATABASE_URL", "sqlite:///./vadarod.db")
)
app.state.orchestrator = AgentOrchestrator.from_env()
demo_client_id = configure_demo_auth(app)
if demo_client_id is not None:
    app.state.banking_adapter = DemoBankingAdapter(demo_client_id)
else:
    # Live upstream access is still opt-in and requires organiser credentials.
    try:
        app.state.banking_adapter = BankingMockHttpAdapter.from_env()
    except (KeyError, ValueError):
        app.state.banking_adapter = UnavailableBankingAdapter()
app.state.tool_executor = ToolExecutor(app.state.banking_adapter, store=app.state.store)
app.add_middleware(RequestIdMiddleware)
cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "VADAROD_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)
app.include_router(explainability_router)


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


class PaymentDraftFromDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    session_id: str = Field(min_length=1, max_length=128)
    source_document_id: str = Field(pattern=r"^[0-9]{1,20}$")
    account_suffix: str | None = Field(default=None, pattern=r"^[0-9]{4}$")


class HistoricalForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    session_id: str = Field(min_length=1, max_length=128)
    horizon_days: int = Field(default=7, ge=1, le=30)
    account_suffix: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    reserve_amount: Decimal | None = Field(default=None, ge=Decimal("0"), max_digits=16, decimal_places=2)



class WhatIfScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    session_id: str = Field(min_length=1, max_length=128)
    additional_expense: Decimal = Field(ge=Decimal("0"), max_digits=16, decimal_places=2)
    currency: str = Field(default="BYN", pattern=r"^(BYN|EUR|USD|RUB)$")
    reserve_amount: Decimal | None = Field(
        default=None, ge=Decimal("0"), max_digits=16, decimal_places=2
    )
    account_suffix: str | None = Field(default=None, pattern=r"^\d{4}$")


def _validate_what_if_tool_call(tool_call, intent: AgentIntent, session_id: str) -> WhatIfScenarioRequest:
    """Validate the special read-only What-if tool at the Backend boundary.

    This tool intentionally has a dedicated read-only execution path instead of
    going through the generic banking ToolExecutor. Keep its allow-list and
    argument schema explicit here.
    """
    if tool_call.tool_name is not ToolName.SIMULATE_WHAT_IF:
        raise BackendError(
            status_code=403,
            code="TOOL_NOT_ALLOWED",
            message="Этот инструмент не разрешён для What-if выполнения.",
        )
    if intent is not AgentIntent.WHAT_IF_SIMULATION:
        raise BackendError(
            status_code=403,
            code="TOOL_INTENT_MISMATCH",
            message="Инструмент What-if не соответствует намерению запроса.",
        )

    arguments = tool_call.arguments
    allowed = {"additional_expense", "currency", "reserve_amount"}
    required = {"additional_expense", "currency"}
    if not isinstance(arguments, dict) or not required.issubset(arguments) or set(arguments) - allowed:
        raise BackendError(
            status_code=422,
            code="INVALID_WHAT_IF_ARGUMENTS",
            message="Аргументы сценария What-if не прошли проверку Backend.",
        )

    currency = arguments["currency"]
    if not isinstance(currency, str) or currency not in {"BYN", "EUR", "USD", "RUB"}:
        raise BackendError(
            status_code=422,
            code="INVALID_WHAT_IF_ARGUMENTS",
            message="Валюта сценария What-if не поддерживается.",
        )
    for field_name in ("additional_expense", "reserve_amount"):
        value = arguments.get(field_name)
        if value is None and field_name == "reserve_amount":
            continue
        if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
            raise BackendError(
                status_code=422,
                code="INVALID_WHAT_IF_ARGUMENTS",
                message="Суммы сценария What-if должны быть десятичными значениями.",
            )

    try:
        return WhatIfScenarioRequest.model_validate(
            {"session_id": session_id, **arguments}
        )
    except (TypeError, ValueError) as exc:
        raise BackendError(
            status_code=422,
            code="INVALID_WHAT_IF_ARGUMENTS",
            message="Суммы сценария What-if должны быть конечными и неотрицательными; валюта должна быть поддерживаемой.",
        ) from exc


@app.get("/api/v1/health")
def health(request: Request):
    return {
        "status": "ok",
        "service": "vadarod-ai-banking",
        "persistence": "sqlite",
        "banking_api": "configured" if isinstance(request.app.state.banking_adapter, BankingMockHttpAdapter) else "not_configured",
        "payment_confirmation": "disabled",
        "demo_mode": bool(getattr(request.app.state, "demo_mode", False)),
        "request_id": get_request_id(request),
    }


@app.get("/api/v1/demo/overview")
def demo_overview(request: Request):
    authenticated_client_id = get_authenticated_client_id(request)
    if not getattr(request.app.state, "demo_mode", False):
        raise BackendError(
            status_code=404,
            code="RESOURCE_NOT_FOUND",
            message="Запрошенный ресурс не найден.",
        )
    return request.app.state.banking_adapter.get_overview(authenticated_client_id)


@app.get("/api/v1/accounts")
async def list_accounts(request: Request):
    """List only masked accounts belonging to the authenticated client."""
    client_id = get_authenticated_client_id(request)
    try:
        rows = await request.app.state.banking_adapter.list_accounts(client_id)
    except BankingApiError as exc:
        raise BackendError(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
        ) from exc
    except Exception as exc:
        # Adapter exceptions may contain upstream details; return no raw text.
        raise BackendError(
            status_code=502,
            code="BANKING_UNAVAILABLE",
            message="Не удалось получить список счетов из банковского сервиса.",
            retryable=True,
        ) from exc

    if not isinstance(rows, list):
        raise BackendError(
            status_code=502,
            code="BANKING_INVALID_RESPONSE",
            message="Банковский сервис вернул некорректный список счетов.",
        )

    safe_accounts = []
    for row in rows:
        if not isinstance(row, dict):
            raise BackendError(
                status_code=502,
                code="BANKING_INVALID_RESPONSE",
                message="Банковский сервис вернул некорректный список счетов.",
            )
        account_number = row.get("accountNumber")
        account_suffix = row.get("accountSuffix")
        account_client_id = row.get("clientId")
        if (
            not isinstance(account_number, str)
            or not re.fullmatch(r"[A-Z]{2}\*\*\.\.\.[0-9]{4}", account_number)
            or not isinstance(account_suffix, str)
            or not re.fullmatch(r"[0-9]{4}", account_suffix)
            or account_number[-4:] != account_suffix
            or str(account_client_id) != client_id
        ):
            raise BackendError(
                status_code=502,
                code="BANKING_INVALID_RESPONSE",
                message="Банковский сервис вернул некорректные или незащищённые реквизиты счёта.",
            )
        safe_accounts.append(
            {
                "accountNumber": account_number,
                "accountSuffix": account_suffix,
                "clientId": account_client_id,
            }
        )

    request_id = get_request_id(request)
    request.app.state.store.append_audit_event(
        request_id=request_id,
        event_type="ACCOUNTS_LISTED",
        actor="user",
        outcome="success",
        metadata={"account_count": len(safe_accounts)},
    )
    return {"accounts": safe_accounts, "request_id": request_id}


@app.post("/api/v1/simulations/what-if")
async def simulate_additional_expense(
    payload: WhatIfScenarioRequest,
    request: Request,
):
    """Calculate one hypothetical expense without changing banking state."""
    client_id = get_authenticated_client_id(request)
    session = request.app.state.store.get_session(payload.session_id)
    require_resource_owner(session["client_id"], client_id)
    request_id = get_request_id(request)
    adapter = request.app.state.banking_adapter

    try:
        accounts = await adapter.list_accounts(client_id)
    except BankingApiError as exc:
        raise BackendError(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
        ) from exc
    except Exception as exc:
        raise BackendError(
            status_code=502,
            code="BANKING_UNAVAILABLE",
            message="Не удалось получить список счетов для сценарного расчёта.",
            retryable=True,
        ) from exc

    if not isinstance(accounts, list) or any(not isinstance(item, dict) for item in accounts):
        raise BackendError(
            status_code=502,
            code="BANKING_INVALID_RESPONSE",
            message="Банковский сервис вернул некорректный список счетов.",
        )

    def safe_suffix(account: dict) -> str | None:
        suffix = account.get("accountSuffix")
        if isinstance(suffix, str) and len(suffix) == 4 and suffix.isdigit():
            return suffix
        masked = account.get("accountNumber")
        if isinstance(masked, str) and len(masked) >= 4 and masked[-4:].isdigit():
            return masked[-4:]
        return None

    owned_accounts = [
        (item, safe_suffix(item))
        for item in accounts
        if str(item.get("clientId")) == client_id and safe_suffix(item) is not None
    ]
    if payload.account_suffix:
        selected = [item for item in owned_accounts if item[1] == payload.account_suffix]
    else:
        selected = owned_accounts if len(owned_accounts) == 1 else []

    if len(selected) != 1:
        suffixes = sorted({suffix for _, suffix in owned_accounts})
        if not suffixes:
            raise BackendError(
                status_code=409,
                code="ACCOUNT_NOT_AVAILABLE",
                message="Не найден однозначный счёт клиента с доступным остатком. Сценарий не рассчитан.",
            )
        raise BackendError(
            status_code=409,
            code="ACCOUNT_SELECTION_REQUIRED",
            message=(
                "У клиента несколько счетов. Укажите последние четыре цифры нужного счёта: "
                + ", ".join(suffixes)
                + "."
            ),
        )

    account_suffix = selected[0][1]
    try:
        balance_data = await adapter.get_account_balance(client_id, account_suffix)
    except BankingApiError as exc:
        raise BackendError(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
        ) from exc
    except Exception as exc:
        raise BackendError(
            status_code=502,
            code="BALANCE_UNAVAILABLE",
            message="Не удалось получить остаток выбранного счёта. Сценарий не рассчитан.",
            retryable=True,
        ) from exc

    if not isinstance(balance_data, dict) or str(balance_data.get("clientId")) != client_id:
        raise BackendError(
            status_code=502,
            code="BANKING_INVALID_RESPONSE",
            message="Банковский сервис вернул остаток не для текущего клиента.",
        )
    returned_account = balance_data.get("accountNumber")
    if not isinstance(returned_account, str) or not returned_account.endswith(account_suffix):
        raise BackendError(
            status_code=502,
            code="BANKING_INVALID_RESPONSE",
            message="Остаток не удалось связать с выбранным счётом. Сценарий остановлен.",
        )

    currency_data = balance_data.get("currency")
    account_currency = (
        currency_data.get("alphaCode")
        if isinstance(currency_data, dict)
        else None
    )
    if account_currency != payload.currency:
        raise BackendError(
            status_code=422,
            code="CURRENCY_MISMATCH",
            message=(
                f"Счёт ведётся в {account_currency or 'неизвестной валюте'}, "
                f"а сценарий задан в {payload.currency}. Конвертация не выполняется."
            ),
        )

    raw_balance = balance_data.get("balance")
    try:
        if not isinstance(raw_balance, str):
            raise InvalidOperation
        balance = Decimal(raw_balance)
        if not balance.is_finite():
            raise InvalidOperation
        balance = balance.quantize(Decimal("0.01"))
        expense = payload.additional_expense.quantize(Decimal("0.01"))
        simulated_balance = (balance - expense).quantize(Decimal("0.01"))
        reserve = (
            payload.reserve_amount.quantize(Decimal("0.01"))
            if payload.reserve_amount is not None
            else None
        )
    except (InvalidOperation, ValueError):
        raise BackendError(
            status_code=502,
            code="INVALID_BALANCE",
            message="Остаток или сумма сценария имеют некорректный формат. Расчёт остановлен.",
        )

    if reserve is None:
        reserve_status = "not_configured"
    elif simulated_balance < reserve:
        reserve_status = "below_reserve"
    else:
        reserve_status = "at_or_above_reserve"

    assumptions = [
        "Рассматривается одна дополнительная разовая трата на указанную сумму.",
        "Будущие поступления и плановые списания не включаются без подтверждённых документов.",
        "Расчёт является гипотетическим и не меняет банковский остаток или документы.",
        "Конвертация валют не выполняется.",
    ]
    request.app.state.store.append_audit_event(
        request_id=request_id,
        session_id=payload.session_id,
        event_type="WHAT_IF_SCENARIO_CALCULATED",
        actor="user",
        outcome="success",
        metadata={
            "scenario_type": "no_additional_expense" if expense == 0 else "single_additional_expense",
            "additional_expense": format(expense, ".2f"),
            "currency": account_currency,
            "balance_before": format(balance, ".2f"),
            "balance_after_scenario": format(simulated_balance, ".2f"),
            "reserve_amount": format(reserve, ".2f") if reserve is not None else None,
            "reserve_status": reserve_status,
            "banking_state_changed": False,
        },
    )
    return {
        "type": "what_if_simulation",
        "account_suffix": account_suffix,
        "currency": account_currency,
        "balance_before": format(balance, ".2f"),
        "additional_expense": format(expense, ".2f"),
        "balance_after_scenario": format(simulated_balance, ".2f"),
        "delta": format(-expense, ".2f"),
        "reserve_amount": format(reserve, ".2f") if reserve is not None else None,
        "reserve_status": reserve_status,
        "calculation": "остаток до сценария − дополнительная трата",
        "assumptions": assumptions,
        "banking_state_changed": False,
        "request_id": request_id,
    }


@app.post("/api/v1/chat/sessions", status_code=201)
def create_chat_session(payload: SessionCreateRequest, request: Request):
    store: SQLiteStore = request.app.state.store
    authenticated_client_id = get_authenticated_client_id(request)
    assert_client_id_claim(payload.client_id, authenticated_client_id)
    session_id = f"sess_{uuid4().hex}"
    session = store.create_session(session_id, authenticated_client_id)
    store.append_audit_event(
        request_id=get_request_id(request),
        session_id=session_id,
        event_type="SESSION_CREATED",
        actor="user",
        outcome="success",
        metadata={"client_id": authenticated_client_id},
    )
    return {
        "session_id": session["session_id"],
        "created_at": session["created_at"],
        "request_id": get_request_id(request),
    }


@app.post("/api/v1/chat/messages")
async def chat(payload: ChatRequest, request: Request):
    store: SQLiteStore = request.app.state.store
    authenticated_client_id = get_authenticated_client_id(request)
    assert_client_id_claim(payload.client_id, authenticated_client_id)
    session = store.get_session(payload.session_id)
    require_resource_owner(session["client_id"], authenticated_client_id)

    request_id = get_request_id(request)
    store.append_audit_event(
        request_id=request_id,
        session_id=payload.session_id,
        event_type="USER_MESSAGE_RECEIVED",
        actor="user",
        outcome="accepted",
        metadata={"message_length": len(payload.message)},
    )

    stored_context = session.get("context") or {}
    context = AgentContext.model_validate(stored_context) if stored_context else None
    agent_input = AgentInput(
        session_id=payload.session_id,
        client_id=authenticated_client_id,
        message=payload.message,
        request_id=request_id,
        context=context,
    )
    agent_response, next_context = await request.app.state.orchestrator.plan_async(
        agent_input
    )

    tool_action = next(
        (
            action for action in agent_response.actions
            if action.action_type == "call_tool" and action.tool_call is not None
        ),
        None,
    )

    # Allocate the workflow before recording its first audit events so that
    # intent, clarification and tool events share one correlation identifier.
    if (
        agent_response.status in {
            AgentStatus.NEEDS_CLARIFICATION,
            AgentStatus.AWAITING_CONFIRMATION,
            AgentStatus.AWAITING_RECOVERY_DECISION,
        }
        or tool_action is not None
    ):
        workflow_id = next_context.workflow_id or f"wf_{uuid4().hex}"
        next_context = next_context.model_copy(update={"workflow_id": workflow_id})
        agent_response = agent_response.model_copy(update={"workflow_id": workflow_id})

    if agent_response.intent is not None:
        store.append_audit_event(
            request_id=request_id,
            session_id=payload.session_id,
            workflow_id=next_context.workflow_id,
            event_type="INTENT_DETECTED",
            actor="agent",
            outcome="classified",
            metadata={"intent": agent_response.intent.value},
        )

    if agent_response.status is AgentStatus.NEEDS_CLARIFICATION:
        store.append_audit_event(
            request_id=request_id,
            session_id=payload.session_id,
            workflow_id=next_context.workflow_id,
            event_type="CLARIFICATION_REQUESTED",
            actor="agent",
            outcome="requested",
            metadata={
                "intent": agent_response.intent.value if agent_response.intent else None,
                "required_field_count": len(agent_response.required_fields),
            },
        )
        workflow_id = next_context.workflow_id
        _ensure_session_workflow(
            store,
            workflow_id=workflow_id,
            session_id=payload.session_id,
            intent=agent_response.intent.value if agent_response.intent else "unknown",
            initial_status="needs_clarification",
        )
        store.update_workflow(
            workflow_id,
            collected_slots=next_context.collected_slots.model_dump(mode="json"),
            current_step="awaiting_user_input",
            status="needs_clarification",
        )

    if agent_response.status in {
        AgentStatus.AWAITING_CONFIRMATION,
        AgentStatus.AWAITING_RECOVERY_DECISION,
    }:
        if "payment_confirmation" in agent_response.required_fields:
            event_type = "PAYMENT_CONFIRMATION_REQUIRED"
            outcome = "awaiting_user_approval"
            step = "awaiting_confirmation"
            workflow_status = "awaiting_confirmation"
        elif "payment_retry" in agent_response.required_fields:
            event_type = "PAYMENT_RETRY_REQUIRED"
            outcome = "awaiting_recovery_decision"
            step = "awaiting_retry_decision"
            workflow_status = "awaiting_recovery_decision"
        else:
            event_type = None
            workflow_status = "awaiting_confirmation"
            step = "awaiting_confirmation"
        if event_type is not None:
            store.append_audit_event(
                request_id=request_id,
                session_id=payload.session_id,
                workflow_id=next_context.workflow_id,
                event_type=event_type,
                actor="agent",
                outcome=outcome,
                metadata={"required_field_count": 1},
            )
            _ensure_session_workflow(
                store,
                workflow_id=next_context.workflow_id,
                session_id=payload.session_id,
                intent=AgentIntent.PREPARE_NEW_PAYMENT.value,
                initial_status=workflow_status,
            )
            store.update_workflow(
                next_context.workflow_id,
                collected_slots=next_context.collected_slots.model_dump(mode="json"),
                current_step=step,
                status=workflow_status,
            )

    if (
        tool_action is None
        and agent_response.intent is AgentIntent.PREPARE_NEW_PAYMENT
        and agent_response.status is AgentStatus.COMPLETED
        and next_context.workflow_id
    ):
        store.append_audit_event(
            request_id=request_id,
            session_id=payload.session_id,
            workflow_id=next_context.workflow_id,
            event_type="PAYMENT_WORKFLOW_CANCELLED",
            actor="user",
            outcome="cancelled",
            metadata={},
        )
        store.update_workflow(
            next_context.workflow_id,
            collected_slots=next_context.collected_slots.model_dump(mode="json"),
            current_step="cancelled_or_recovery_abandoned",
            status="completed",
        )

    if tool_action is not None and tool_action.tool_call is not None:
        workflow_id = next_context.workflow_id
        _ensure_session_workflow(
            store,
            workflow_id=workflow_id,
            session_id=payload.session_id,
            intent=agent_response.intent.value if agent_response.intent else "unknown",
            initial_status="processing",
        )

        current_response = agent_response
        current_context = next_context
        executed_tool_refs: list[str] = []
        result_refs: list[str] = []

        # Multi-step deterministic flows are bounded to prevent runaway calls.
        for step in range(5):
            current_action = next(
                (
                    action for action in current_response.actions
                    if action.action_type == "call_tool" and action.tool_call is not None
                ),
                None,
            )
            if current_action is None or current_action.tool_call is None:
                break

            tool_call = current_action.tool_call
            payment_authorized = False
            if tool_call.tool_name.value == "create_payment_draft":
                payment_authorized = (
                    current_response.intent is AgentIntent.PREPARE_NEW_PAYMENT
                    and _payment_tool_is_authorized(
                        stored_context,
                        payload.message,
                        tool_call,
                    )
                )
                if not payment_authorized:
                    store.append_audit_event(
                        request_id=request_id,
                        session_id=payload.session_id,
                        workflow_id=workflow_id,
                        event_type="PAYMENT_TOOL_BLOCKED_UNCONFIRMED",
                        actor="backend",
                        outcome="blocked",
                        resource_id=tool_call.tool_call_id,
                        metadata={"reason": "missing_or_mismatched_user_confirmation"},
                    )
                    raise BackendError(
                        status_code=409,
                        code="PAYMENT_CONFIRMATION_REQUIRED",
                        message="Backend заблокировал создание черновика: нет подтверждённого согласия пользователя для этой попытки.",
                    )
            store.update_workflow(
                workflow_id,
                collected_slots=current_context.collected_slots.model_dump(mode="json"),
                current_step="tool_execution",
                status="processing",
            )
            if (
                tool_call.tool_name.value == "create_payment_draft"
                and agent_input.context is not None
                and agent_input.context.payment_retry_pending
            ):
                store.append_audit_event(
                    request_id=request_id,
                    session_id=payload.session_id,
                    workflow_id=workflow_id,
                    event_type="PAYMENT_DRAFT_RETRY_STARTED",
                    actor="user",
                    outcome="retrying_same_attempt",
                    resource_id=tool_call.tool_call_id,
                    metadata={},
                )

            store.append_audit_event(
                request_id=request_id,
                session_id=payload.session_id,
                workflow_id=workflow_id,
                event_type="TOOL_CALL_STARTED",
                actor="backend",
                outcome="started",
                resource_id=tool_call.tool_call_id,
                metadata={
                    "tool_name": tool_call.tool_name.value,
                    "step": step + 1,
                },
            )
            if tool_call.tool_name is ToolName.SIMULATE_WHAT_IF:
                try:
                    what_if_request = _validate_what_if_tool_call(
                        tool_call,
                        current_response.intent,
                        payload.session_id,
                    )
                    simulation = await simulate_additional_expense(
                        what_if_request,
                        request,
                    )
                    result = ToolResult(
                        tool_call_id=tool_call.tool_call_id,
                        tool_name=tool_call.tool_name,
                        success=True,
                        data=simulation,
                    )
                except BackendError as exc:
                    result = ToolResult(
                        tool_call_id=tool_call.tool_call_id,
                        tool_name=tool_call.tool_name,
                        success=False,
                        error=ToolError(
                            code=exc.code,
                            message=exc.message,
                            retryable=exc.retryable,
                        ),
                    )
                except Exception:
                    result = ToolResult(
                        tool_call_id=tool_call.tool_call_id,
                        tool_name=tool_call.tool_name,
                        success=False,
                        error=ToolError(
                            code="WHAT_IF_EXECUTION_FAILED",
                            message="Не удалось рассчитать сценарий. Банковские данные не изменялись.",
                            retryable=True,
                        ),
                    )
            else:
                result = await request.app.state.tool_executor.execute(
                    tool_call,
                    intent=current_response.intent,
                    client_id=authenticated_client_id,
                    session_id=payload.session_id,
                    request_id=request_id,
                    payment_authorized=payment_authorized,
                )
            executed_tool_refs.append(result.tool_call_id)
            result_refs.extend(result.source_ids)

            store.append_audit_event(
                request_id=request_id,
                session_id=payload.session_id,
                workflow_id=workflow_id,
                event_type="TOOL_EXECUTED",
                actor="backend",
                outcome="success" if result.success else "failed",
                resource_id=result.tool_call_id,
                metadata={
                    "tool_name": result.tool_name.value,
                    "source_count": len(result.source_ids),
                    "error_code": result.error.code if result.error else None,
                    "step": step + 1,
                },
            )

            store.append_audit_event(
                request_id=request_id,
                session_id=payload.session_id,
                workflow_id=workflow_id,
                event_type="TOOL_CALL_SUCCEEDED" if result.success else "TOOL_CALL_FAILED",
                actor="backend",
                outcome="success" if result.success else "failed",
                resource_id=result.tool_call_id,
                metadata={
                    "tool_name": result.tool_name.value,
                    "source_count": len(result.source_ids),
                    "error_code": result.error.code if result.error else None,
                    "step": step + 1,
                },
            )

            if current_response.intent is AgentIntent.WHAT_IF_SIMULATION:
                if result.success:
                    simulation = result.data or {}
                    expense = Decimal(str(simulation.get("additional_expense", "0")))
                    currency = str(simulation.get("currency", ""))
                    balance_after = str(simulation.get("balance_after_scenario", ""))
                    if expense == 0:
                        assistant_message = (
                            f"Дополнительная трата не производится. Остаток останется {balance_after} {currency}."
                        )
                    else:
                        assistant_message = (
                            f"Сценарий рассчитан: после дополнительной траты {expense:.2f} {currency} "
                            f"остаток составит {balance_after} {currency}."
                        )
                    reserve_status = simulation.get("reserve_status")
                    if reserve_status == "below_reserve":
                        assistant_message += " Остаток окажется ниже заданного резерва."
                    elif reserve_status == "at_or_above_reserve":
                        assistant_message += " Заданный резерв сохраняется."
                    assistant_message += " Это гипотеза: фактический остаток и банковские документы не изменяются."
                    current_response = current_response.model_copy(
                        update={
                            "status": AgentStatus.COMPLETED,
                            "assistant_message": assistant_message,
                            "data": simulation,
                            "source_ids": [],
                        }
                    )
                else:
                    current_response = current_response.model_copy(
                        update={
                            "status": AgentStatus.FAILED,
                            "assistant_message": result.error.message,
                            "data": None,
                        }
                    )
                current_context = current_context.model_copy(
                    update={"pending_tool_call_id": None, "pending_tool_name": None}
                )
            elif current_response.intent is AgentIntent.FINANCIAL_FORECAST:
                continuation_input = agent_input.model_copy(
                    update={"context": current_context}
                )
                current_response, current_context = (
                    request.app.state.orchestrator.continue_after_tool_result(
                        continuation_input, result
                    )
                )
            elif result.success:
                items = (result.data or {}).get("items", [])
                tool_name = tool_call.tool_name.value
                if tool_name == "search_documents":
                    if items:
                        store.append_audit_event(
                            request_id=request_id,
                            session_id=payload.session_id,
                            workflow_id=workflow_id,
                            event_type="TRANSACTION_FOUND",
                            actor="backend",
                            outcome="found",
                            resource_id=items[0].get("id") if len(items) == 1 else None,
                            metadata={"result_count": len(items)},
                        )
                    if current_response.intent is AgentIntent.PREPARE_REPEAT_PAYMENT:
                        if len(items) == 1:
                            response_data = {
                                "type": "payment_draft_preview",
                                "source_document": items[0],
                                "requires_human_review": True,
                                "submitted": False,
                            }
                            assistant_message = (
                                "Нашёл исходный платёж и сформировал предложение для повторения. "
                                "Это только предварительный просмотр: банковский черновик не создан, "
                                "средства не списывались и платёж не отправлялся."
                            )
                        elif not items:
                            response_data = {"type": "transactions", "transactions": []}
                            assistant_message = "Подходящий исходный платёж не найден. Ничего не подготовлено."
                        else:
                            response_data = {"type": "transactions", "transactions": items}
                            assistant_message = f"Нашёл несколько операций ({len(items)}). Уточните исходный платёж."
                    elif len(items) == 1:
                        response_data = {"type": "transaction", "transaction": items[0]}
                        assistant_message = "Нашёл одну операцию по указанным параметрам."
                    else:
                        response_data = {"type": "transactions", "transactions": items}
                        assistant_message = (
                            f"Нашёл операций: {len(items)}."
                            if items else "По указанным условиям операций не найдено."
                        )
                elif tool_name == "search_counterparties":
                    response_data = {"type": "counterparties", "counterparties": items}
                    assistant_message = f"Найдено контрагентов: {len(items)}."
                elif tool_name == "get_account_balance":
                    response_data = {"type": "account_balance", "balance": items[0]}
                    assistant_message = "Получил актуальный остаток по выбранному счёту."
                elif tool_name == "get_client_profile":
                    response_data = {"type": "client_profile", "client": items[0]}
                    assistant_message = "Получил безопасную сводку профиля клиента."
                elif tool_name == "get_document":
                    response_data = {"type": "document", "document": items[0]}
                    assistant_message = "Получил документ."
                elif tool_name == "get_document_status":
                    response_data = {"type": "document_status", "document": items[0]}
                    assistant_message = "Получил статус документа."
                elif tool_name == "create_payment_draft":
                    response_data = {"type": "payment_draft", "payment": items[0]}
                    assistant_message = (
                        "Черновик создан и сохранён. Проверьте сумму, получателя и назначение. "
                        "Подписание и отправка не выполнялись; средства не списаны."
                    )
                    response_status = AgentStatus.DRAFT_REVIEW_REQUIRED
                else:
                    response_data = {"type": "accounts", "accounts": items}
                    assistant_message = f"Доступных счетов: {len(items)}."
                if tool_name != "create_payment_draft":
                    response_status = AgentStatus.COMPLETED
                    current_context = current_context.model_copy(
                        update={"payment_attempt_id": None, "payment_retry_pending": False}
                    )
                else:
                    current_context = current_context.model_copy(
                        update={
                            "payment_confirmation_pending": False,
                            "payment_retry_pending": False,
                            "payment_attempt_id": None,
                        }
                    )
                current_response = current_response.model_copy(
                    update={
                        "status": response_status,
                        "assistant_message": assistant_message,
                        "data": response_data,
                        "source_ids": result.source_ids,
                    }
                )
                current_context = current_context.model_copy(
                    update={"pending_tool_call_id": None, "pending_tool_name": None}
                )
            else:
                tool_name = tool_call.tool_name.value
                if tool_name == "create_payment_draft" and result.error and result.error.retryable:
                    if result.error.code == "PAYMENT_DRAFT_LOCAL_PERSIST_FAILED":
                        failure_message = (
                            "Банк подтвердил создание и заполнение черновика, но Backend не смог сохранить его локально. "
                            "Документ мог уже существовать в банке. Не начинайте новый платёж. Ответьте «повторить», "
                            "чтобы восстановить тот же документ с прежним ключом идемпотентности, или дождитесь сверки оператором. "
                            "Подписание и отправка не выполнялись."
                        )
                    else:
                        failure_message = (
                            "Backend не подтвердил результат создания черновика. Не начинайте новый платёж. "
                            "Ответьте «повторить», чтобы восстановить результат с тем же ключом идемпотентности. "
                            "Отказ от повтора не отменяет возможный запрос в банк. Подписание и отправка не выполнялись."
                        )
                    current_context = current_context.model_copy(
                        update={
                            "pending_tool_call_id": None,
                            "pending_tool_name": None,
                            "payment_confirmation_pending": False,
                            "payment_retry_pending": True,
                        }
                    )
                else:
                    failure_message = (
                        result.error.message if result.error else "Не удалось выполнить банковский инструмент."
                    )
                    current_context = current_context.model_copy(
                        update={
                            "pending_tool_call_id": None,
                            "pending_tool_name": None,
                            "payment_confirmation_pending": False,
                            "payment_retry_pending": False,
                            "payment_attempt_id": None,
                        }
                    )
                current_response = current_response.model_copy(
                    update={
                        "status": AgentStatus.FAILED,
                        "assistant_message": failure_message,
                        "data": None,
                    }
                )

            next_action = next(
                (
                    action for action in current_response.actions
                    if action.action_type == "call_tool" and action.tool_call is not None
                ),
                None,
            )
            if current_response.status is not AgentStatus.PROCESSING or next_action is None:
                break
        else:
            current_response = current_response.model_copy(
                update={
                    "status": AgentStatus.FAILED,
                    "assistant_message": "Сценарий остановлен: превышен безопасный лимит последовательных банковских запросов.",
                    "data": None,
                }
            )
            current_context = current_context.model_copy(
                update={"pending_tool_call_id": None, "pending_tool_name": None}
            )

        agent_response = current_response
        next_context = current_context
        if (
            agent_response.intent is AgentIntent.FINANCIAL_FORECAST
            and agent_response.status is AgentStatus.COMPLETED
        ):
            store.append_audit_event(
                request_id=request_id,
                session_id=payload.session_id,
                workflow_id=agent_response.workflow_id,
                event_type="FORECAST_CALCULATED",
                actor="agent",
                outcome="success",
                metadata={"source_count": len(agent_response.source_ids)},
            )
        if agent_response.status is AgentStatus.NEEDS_CLARIFICATION:
            workflow_status, current_step = "needs_clarification", "awaiting_user_input"
        elif agent_response.status is AgentStatus.COMPLETED:
            workflow_status, current_step = "completed", "completed"
        elif agent_response.status is AgentStatus.AWAITING_CONFIRMATION:
            workflow_status, current_step = "awaiting_confirmation", "awaiting_confirmation"
        elif agent_response.status is AgentStatus.AWAITING_RECOVERY_DECISION:
            workflow_status, current_step = "awaiting_recovery_decision", "awaiting_retry_decision"
        elif agent_response.status is AgentStatus.DRAFT_REVIEW_REQUIRED:
            workflow_status, current_step = "draft_review_required", "draft_review"
        elif agent_response.status is AgentStatus.FAILED:
            workflow_status, current_step = "failed", "failed"
        else:
            workflow_status, current_step = "processing", "tool_execution"

        store.update_workflow(
            workflow_id,
            collected_slots=next_context.collected_slots.model_dump(mode="json"),
            executed_tool_refs=executed_tool_refs,
            result_refs=result_refs,
            current_step=current_step,
            status=workflow_status,
        )

    store.update_session_context(
        payload.session_id, next_context.model_dump(mode="json")
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=payload.session_id,
        workflow_id=agent_response.workflow_id,
        event_type="AGENT_RESPONSE_CREATED",
        actor="agent",
        outcome=agent_response.status.value,
        metadata={
            "intent": agent_response.intent.value if agent_response.intent else None,
            "status": agent_response.status.value,
        },
    )

    return {
        "session_id": agent_response.session_id,
        "message_id": agent_response.message_id,
        "status": agent_response.status.value,
        "assistant_message": agent_response.assistant_message,
        "data": agent_response.data,
        "required_fields": agent_response.required_fields,
        "workflow_id": agent_response.workflow_id,
        "request_id": request_id,
    }

@app.post("/api/v1/payments/drafts/from-document", status_code=201)
async def create_reviewable_payment_draft(
    payload: PaymentDraftFromDocumentRequest,
    request: Request,
):
    """Create an internal review draft from a verified executed payment.

    This endpoint does not call bank create/sign/send operations. It resolves
    every payment field again from the authenticated client's banking data.
    """
    store: SQLiteStore = request.app.state.store
    client_id = get_authenticated_client_id(request)
    session = store.get_session(payload.session_id)
    require_resource_owner(session["client_id"], client_id)
    adapter = request.app.state.banking_adapter
    request_id = get_request_id(request)

    try:
        source = await adapter.get_document_for_repeat_payment(client_id, payload.source_document_id)
        if not isinstance(source, dict):
            raise BackendError(status_code=502, code="BANKING_INVALID_RESPONSE", message="Банковский сервис вернул некорректный документ.")
        source_status = source.get("status")
        source_payer_suffix = source.get("payer_account_suffix")
        if not isinstance(source_payer_suffix, str) or not re.fullmatch(r"[0-9]{4}", source_payer_suffix):
            raise BackendError(status_code=422, code="SOURCE_ACCOUNT_UNAVAILABLE", message="В исходном документе не удалось подтвердить счёт списания.")
        if payload.account_suffix and payload.account_suffix != source_payer_suffix:
            raise BackendError(status_code=422, code="SOURCE_ACCOUNT_MISMATCH", message="Выбранный счёт не совпадает со счётом исходного платежа.")
        if (
            source.get("docType") != "PAYDOCBY"
            or not isinstance(source_status, dict)
            or source_status.get("name") != "Исполнен"
        ):
            raise BackendError(
                status_code=422,
                code="SOURCE_DOCUMENT_NOT_REUSABLE",
                message="Повторный черновик можно подготовить только по исполненному платёжному поручению.",
            )

        counterparty_name = source.get("counterparty_name")
        purpose = source.get("purpose")
        currency = source.get("currency")
        try:
            amount = Decimal(str(source.get("amount")))
            if not amount.is_finite() or amount <= 0:
                raise InvalidOperation
        except (InvalidOperation, TypeError, ValueError):
            raise BackendError(status_code=502, code="BANKING_INVALID_RESPONSE", message="В исходном документе указана некорректная сумма.")

        if (
            not isinstance(counterparty_name, str)
            or not counterparty_name.strip()
            or not isinstance(purpose, str)
            or not purpose.strip()
            or currency not in {"BYN", "EUR", "USD", "RUB"}
        ):
            raise BackendError(status_code=422, code="SOURCE_DOCUMENT_INCOMPLETE", message="В исходном документе не хватает проверенных реквизитов для повтора.")

        counterparties = await adapter.search_counterparties(client_id, counterparty_name)
        exact_counterparties = [
            item for item in counterparties
            if isinstance(item, dict)
            and str(item.get("name", "")).strip().casefold() == counterparty_name.strip().casefold()
            and str(item.get("client_id")) == client_id
        ]
        if len(exact_counterparties) != 1:
            raise BackendError(
                status_code=409,
                code="COUNTERPARTY_NOT_UNAMBIGUOUS",
                message="Не удалось однозначно подтвердить получателя. Черновик не создан.",
            )
        counterparty = exact_counterparties[0]
        counterparty_id = counterparty.get("counterparty_id")
        counterparty_account = counterparty.get("account_masked")
        if not isinstance(counterparty_id, str) or not isinstance(counterparty_account, str):
            raise BackendError(status_code=502, code="BANKING_INVALID_RESPONSE", message="Банковский сервис вернул неполные реквизиты получателя.")

        accounts = await adapter.list_accounts(client_id)
        owned_accounts = [
            item for item in accounts
            if isinstance(item, dict)
            and str(item.get("clientId")) == client_id
            and isinstance(item.get("accountSuffix"), str)
            and re.fullmatch(r"[0-9]{4}", item["accountSuffix"])
            and isinstance(item.get("accountNumber"), str)
            and re.fullmatch(r"[A-Z]{2}\*\*\.\.\.[0-9]{4}", item["accountNumber"])
            and item["accountNumber"].endswith(item["accountSuffix"])
        ]
        selected_accounts = [
            item for item in owned_accounts
            if item["accountSuffix"] == source_payer_suffix
        ]
        if len(selected_accounts) != 1:
            suffixes = ", ".join(sorted({item["accountSuffix"] for item in owned_accounts}))
            raise BackendError(
                status_code=409,
                code="ACCOUNT_SELECTION_REQUIRED",
                message="Укажите последние четыре цифры счёта списания."
                + (f" Доступные варианты: {suffixes}." if suffixes else ""),
            )
        account = selected_accounts[0]
        balance = await adapter.get_account_balance(client_id, account["accountSuffix"])
        if (
            not isinstance(balance, dict)
            or str(balance.get("clientId")) != client_id
            or not isinstance(balance.get("accountNumber"), str)
            or not balance["accountNumber"].endswith(account["accountSuffix"])
        ):
            raise BackendError(status_code=502, code="BANKING_INVALID_RESPONSE", message="Не удалось подтвердить выбранный счёт списания.")
        balance_currency = balance.get("currency")
        balance_currency = balance_currency.get("alphaCode") if isinstance(balance_currency, dict) else None
        if balance_currency != currency:
            raise BackendError(status_code=422, code="CURRENCY_MISMATCH", message="Валюта исходного платежа не совпадает с валютой выбранного счёта.")
    except BackendError:
        raise
    except BankingApiError as exc:
        raise BackendError(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
        ) from exc
    except Exception as exc:
        raise BackendError(
            status_code=502,
            code="BANKING_LOOKUP_FAILED",
            message="Не удалось проверить исходный документ и банковские реквизиты. Черновик не создан.",
            retryable=True,
        ) from exc

    payment_id = f"pay_{uuid4().hex}"
    expires_at = (
        datetime.now(timezone.utc) + timedelta(minutes=15)
    ).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    draft = store.create_payment_draft(
        payment_id=payment_id,
        session_id=payload.session_id,
        client_id=client_id,
        source_document_id=payload.source_document_id,
        payer_account_id=account["accountSuffix"],
        payer_account_masked=account["accountNumber"],
        counterparty_id=counterparty_id,
        counterparty_name=counterparty_name.strip(),
        counterparty_account_masked=counterparty_account,
        amount=amount.quantize(Decimal("0.01")),
        currency=currency,
        purpose=purpose.strip(),
        expires_at=expires_at,
        request_id=request_id,
    )
    reviewed = store.mark_pending_confirmation(
        draft.payment_id,
        request_id=request_id,
        actor="backend",
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=payload.session_id,
        event_type="PAYMENT_REVIEW_DETAILS_RETURNED",
        actor="backend",
        outcome="success",
        resource_id=payment_id,
        metadata={"version": reviewed.version, "review_fingerprint_present": bool(reviewed.review_fingerprint)},
    )
    return {
        "payment": {
            "id": reviewed.payment_id,
            "status": reviewed.status,
            "amount": reviewed.amount,
            "currency": reviewed.currency,
            "counterparty_name": reviewed.counterparty_name,
            "counterparty_account_masked": reviewed.counterparty_account_masked,
            "payer_account_masked": reviewed.payer_account_masked,
            "purpose": reviewed.purpose,
            "source_document_id": reviewed.source_document_id,
            "review_fingerprint": reviewed.review_fingerprint,
            "expires_at": reviewed.expires_at,
            "version": reviewed.version,
        },
        "request_id": request_id,
    }


@app.post("/api/v1/forecasts/historical-run-rate")
async def historical_run_rate_forecast(
    payload: HistoricalForecastRequest,
    request: Request,
):
    """Project balance using a 30-day historical executed outflow run-rate."""
    store: SQLiteStore = request.app.state.store
    client_id = get_authenticated_client_id(request)
    session = store.get_session(payload.session_id)
    require_resource_owner(session["client_id"], client_id)
    request_id = get_request_id(request)
    if payload.horizon_days not in {7, 14, 30}:
        raise BackendError(
            status_code=422,
            code="INVALID_FORECAST_HORIZON",
            message="Поддерживаются горизонты прогноза 7, 14 или 30 дней.",
        )
    adapter = request.app.state.banking_adapter
    today = datetime.now(timezone.utc).date()
    period_start = today - timedelta(days=29)

    try:
        accounts = await adapter.list_accounts(client_id)
        owned_accounts = [
            item for item in accounts
            if isinstance(item, dict)
            and str(item.get("clientId")) == client_id
            and isinstance(item.get("accountSuffix"), str)
            and re.fullmatch(r"[0-9]{4}", item["accountSuffix"])
        ]
        selected_accounts = (
            [item for item in owned_accounts if item["accountSuffix"] == payload.account_suffix]
            if payload.account_suffix
            else owned_accounts if len(owned_accounts) == 1
            else []
        )
        if len(selected_accounts) != 1:
            raise BackendError(
                status_code=409,
                code="ACCOUNT_SELECTION_REQUIRED",
                message="Укажите последние четыре цифры счёта для прогноза.",
            )
        suffix = selected_accounts[0]["accountSuffix"]
        balance_data = await adapter.get_account_balance(client_id, suffix)
        currency_data = balance_data.get("currency") if isinstance(balance_data, dict) else None
        currency = currency_data.get("alphaCode") if isinstance(currency_data, dict) else None
        if (
            not isinstance(balance_data, dict)
            or str(balance_data.get("clientId")) != client_id
            or not isinstance(balance_data.get("accountNumber"), str)
            or not balance_data["accountNumber"].endswith(suffix)
            or not isinstance(currency, str)
        ):
            raise BackendError(status_code=502, code="BANKING_INVALID_RESPONSE", message="Не удалось подтвердить остаток выбранного счёта.")
        balance = Decimal(str(balance_data.get("balance")))
        if not balance.is_finite():
            raise InvalidOperation
        documents = await adapter.search_documents(
            client_id,
            {
                "account": suffix,
                "dateFrom": period_start.isoformat(),
                "dateTo": today.isoformat(),
            },
        )
    except BackendError:
        raise
    except BankingApiError as exc:
        raise BackendError(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
        ) from exc
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise BackendError(status_code=502, code="BANKING_INVALID_RESPONSE", message="Банковский сервис вернул некорректные данные для прогноза.") from exc
    except Exception as exc:
        raise BackendError(
            status_code=502,
            code="FORECAST_INPUTS_UNAVAILABLE",
            message="Не удалось получить подтверждённые данные для расчёта прогноза.",
            retryable=True,
        ) from exc

    if not isinstance(documents, list) or any(not isinstance(item, dict) for item in documents):
        raise BackendError(status_code=502, code="BANKING_INVALID_RESPONSE", message="Банковский сервис вернул некорректную историю операций.")
    unsupported = [item for item in documents if item.get("docType") != "PAYDOCBY"]
    if unsupported:
        raise BackendError(
            status_code=422,
            code="FORECAST_DIRECTION_UNCONFIRMED",
            message="В истории есть документы с неподтверждённым направлением движения средств. Прогноз остановлен.",
        )
    executed = [
        item for item in documents
        if isinstance(item.get("status"), dict)
        and item["status"].get("name") == "Исполнен"
    ]
    if not executed:
        raise BackendError(
            status_code=409,
            code="INSUFFICIENT_HISTORY",
            message="За последние 30 дней нет подтверждённых исполненных платежей для оценки темпа расходов.",
        )
    try:
        amounts = [Decimal(str(item.get("amount"))) for item in executed]
        if any(not amount.is_finite() or amount <= 0 for amount in amounts):
            raise InvalidOperation
        historical_outflow = sum(amounts, Decimal("0")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if not historical_outflow.is_finite() or historical_outflow <= 0:
            raise InvalidOperation
        daily_average = (historical_outflow / Decimal("30")).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
        projected_outflow = (
            historical_outflow * Decimal(payload.horizon_days) / Decimal("30")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        projected_balance = (balance - projected_outflow).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise BackendError(status_code=502, code="FORECAST_CALCULATION_FAILED", message="Не удалось рассчитать прогноз по истории операций.") from exc

    reserve_status = (
        "below_reserve" if payload.reserve_amount is not None and projected_balance < payload.reserve_amount
        else "at_or_above_reserve" if payload.reserve_amount is not None
        else "not_configured"
    )
    assumptions = [
        "Оценка экстраполирует средний дневной объём исполненных платёжных поручений за последние 30 дней.",
        "Будущие поступления и неподтверждённые обязательства не включены.",
        "Это сценарная оценка по историческому темпу расходов, а не гарантированный прогноз остатка.",
    ]
    source_ids = [str(item.get("id")) for item in executed if item.get("id") is not None]
    store.append_audit_event(
        request_id=request_id,
        session_id=payload.session_id,
        event_type="HISTORICAL_RUN_RATE_FORECAST_CALCULATED",
        actor="user",
        outcome="success",
        metadata={
            "account_suffix": suffix,
            "currency": currency,
            "horizon_days": payload.horizon_days,
            "historical_outflow": format(historical_outflow, ".2f"),
            "projected_outflow": format(projected_outflow, ".2f"),
            "projected_balance": format(projected_balance, ".2f"),
            "source_document_count": len(source_ids),
            "banking_state_changed": False,
        },
    )
    return {
        "type": "historical_run_rate_forecast",
        "account_suffix": suffix,
        "currency": currency,
        "balance": format(balance, ".2f"),
        "historical_outflow": format(historical_outflow, ".2f"),
        "average_daily_outflow": format(daily_average, ".4f"),
        "horizon_days": payload.horizon_days,
        "projected_outflow": format(projected_outflow, ".2f"),
        "projected_balance": format(projected_balance, ".2f"),
        "reserve_amount": format(payload.reserve_amount, ".2f") if payload.reserve_amount is not None else None,
        "reserve_status": reserve_status,
        "history_period": {"from": period_start.isoformat(), "to": today.isoformat()},
        "source_document_ids": source_ids,
        "document_count": len(source_ids),
        "assumptions": assumptions,
        "banking_state_changed": False,
        "request_id": request_id,
    }


@app.get("/api/v1/payments/{payment_id}")
def get_payment(payment_id: str, request: Request):
    store: SQLiteStore = request.app.state.store
    authenticated_client_id = get_authenticated_client_id(request)
    draft = store.get_payment_draft(payment_id)
    require_resource_owner(draft.client_id, authenticated_client_id)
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
    authenticated_client_id = get_authenticated_client_id(request)
    if session_id is not None:
        session = store.get_session(session_id)
        require_resource_owner(session["client_id"], authenticated_client_id)
    return {
        "events": store.list_audit_events(session_id=session_id, client_id=authenticated_client_id, limit=limit),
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
    authenticated_client_id = get_authenticated_client_id(request)
    existing_draft = store.get_payment_draft(payment_id)
    require_resource_owner(existing_draft.client_id, authenticated_client_id)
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
