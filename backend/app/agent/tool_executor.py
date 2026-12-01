"""Backend-owned execution boundary for AI-proposed tool calls."""
from __future__ import annotations

from typing import Any
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid5, NAMESPACE_URL

from vadarod_agent.models import (
    AgentIntent, ToolCall, ToolError, ToolName, ToolResult,
)
from vadarod_agent.tool_registry import ToolRegistry, ToolRegistryError

from app.banking.http_adapter import BankingApiError
from app.storage.sqlite import SQLiteStore


class BankingAdapterUnavailable(RuntimeError):
    """Raised when organiser Mock API credentials are not configured."""


class UnavailableBankingAdapter:
    """Fail-closed adapter used when deployment settings are absent."""

    async def _unavailable(self, *args, **kwargs):
        raise BankingAdapterUnavailable(
            "Банковский Mock API не настроен. Запрос не отправлялся."
        )

    get_client_profile = _unavailable
    list_accounts = _unavailable
    get_account_balance = _unavailable
    search_counterparties = _unavailable
    search_documents = _unavailable
    get_document = _unavailable
    get_document_status = _unavailable
    create_payment_document = _unavailable
    fill_payment_document = _unavailable


class ToolExecutor:
    """Validate tools, bind them to a session client, and enforce a strict allow-list."""

    ALLOWED_TOOLS = frozenset({
        ToolName.GET_CLIENT_PROFILE,
        ToolName.LIST_ACCOUNTS,
        ToolName.GET_ACCOUNT_BALANCE,
        ToolName.SEARCH_COUNTERPARTIES,
        ToolName.SEARCH_DOCUMENTS,
        ToolName.GET_DOCUMENT,
        ToolName.GET_DOCUMENT_STATUS,
        ToolName.CREATE_PAYMENT_DRAFT,
    })

    def __init__(self, banking_adapter: Any, registry: ToolRegistry | None = None, store: SQLiteStore | None = None):
        self._banking = banking_adapter
        self._registry = registry or ToolRegistry()
        self._store = store

    async def execute(
        self, tool_call: ToolCall, *, intent: AgentIntent, client_id: str, session_id: str | None = None, request_id: str | None = None
    ) -> ToolResult:
        if tool_call.tool_name not in self.ALLOWED_TOOLS:
            return self._failure(
                tool_call, "TOOL_NOT_ALLOWED",
                "Этот инструмент пока не разрешён на стороне Backend.",
            )
        try:
            spec = self._registry.get(tool_call.tool_name)
            if intent not in spec.allowed_intents:
                return self._failure(
                    tool_call, "TOOL_NOT_ALLOWED",
                    "Этот инструмент не разрешён для текущего сценария.",
                )
            validated = self._registry.create_call(
                tool_call.tool_name, intent, tool_call.arguments
            ).model_copy(update={"tool_call_id": tool_call.tool_call_id})
            args = validated.arguments
            requested_client = args.get("client_id")
            if requested_client is not None and str(requested_client) != str(client_id):
                return self._failure(
                    tool_call, "CLIENT_SCOPE_MISMATCH",
                    "Инструмент запрошен вне области доступа текущей сессии.",
                )

            name = validated.tool_name
            if name is ToolName.GET_CLIENT_PROFILE:
                data = await self._banking.get_client_profile(client_id)
                items = [data]
            elif name is ToolName.LIST_ACCOUNTS:
                items = await self._banking.list_accounts(client_id)
            elif name is ToolName.GET_ACCOUNT_BALANCE:
                account_id = args["account_id"]
                owned_accounts = await self._banking.list_accounts(client_id)
                if account_id not in {item.get("accountNumber") for item in owned_accounts}:
                    return self._failure(
                        tool_call, "ACCOUNT_SCOPE_MISMATCH",
                        "Счёт не принадлежит клиенту текущей сессии.",
                    )
                items = [await self._banking.get_account_balance(account_id)]
            elif name is ToolName.SEARCH_COUNTERPARTIES:
                items = await self._banking.search_counterparties(client_id, args["query"])
            elif name is ToolName.SEARCH_DOCUMENTS:
                items = await self._banking.search_documents(client_id, args["filters"])
            elif name is ToolName.GET_DOCUMENT:
                items = [await self._banking.get_document(client_id, args["document_id"])]
            elif name is ToolName.GET_DOCUMENT_STATUS:
                items = [await self._banking.get_document_status(client_id, args["document_id"])]
            elif name is ToolName.CREATE_PAYMENT_DRAFT:
                items = [await self._create_payment_draft(client_id=client_id, session_id=session_id, request_id=request_id, tool_call_id=validated.tool_call_id, payment=args["validated_payment"])]
            else:
                return self._failure(
                    tool_call, "TOOL_NOT_ALLOWED",
                    "Этот инструмент пока не разрешён на стороне Backend.",
                )

            if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                raise TypeError("Banking adapter returned an invalid collection")
            source_ids = [
                str(item["id"]) for item in items
                if isinstance(item.get("id"), (str, int))
            ]
            return ToolResult(
                tool_call_id=validated.tool_call_id,
                tool_name=name,
                success=True,
                data={"items": items},
                source_ids=source_ids,
            )
        except ToolRegistryError:
            return self._failure(
                tool_call, "INVALID_TOOL_ARGUMENTS",
                "Аргументы инструмента не прошли проверку Backend.",
            )
        except BankingAdapterUnavailable:
            return self._failure(
                tool_call, "BANKING_API_NOT_CONFIGURED",
                "Банковский Mock API не настроен. Запрос не отправлялся.",
                retryable=True,
            )
        except ValueError:
            return self._failure(
                tool_call, "INVALID_PAYMENT_DRAFT",
                "Платёжный черновик не прошёл проверку. Проверьте реквизиты и повторите запрос.",
            )
        except BankingApiError as exc:
            return self._failure(
                tool_call, exc.code, exc.message, retryable=exc.retryable
            )
        except Exception:
            return self._failure(
                tool_call, "TOOL_EXECUTION_FAILED",
                "Не удалось выполнить банковский инструмент.", retryable=True,
            )


    async def _create_payment_draft(
        self, *, client_id: str, session_id: str | None,
        request_id: str | None, tool_call_id: str, payment: dict[str, Any]
    ) -> dict[str, Any]:
        """Resolve bank-owned data, then create and fill a draft. Never sign it."""
        if not session_id or self._store is None:
            raise ValueError("Payment draft persistence is not configured.")
        required = {"account_id", "counterparty", "amount", "currency", "purpose"}
        if set(payment) != required:
            raise ValueError("Payment fields do not match the strict draft contract.")
        if str(payment["currency"]).upper() != "BYN":
            raise ValueError("PAYDOCBY supports BYN payments only.")
        try:
            amount = Decimal(str(payment["amount"]))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError("Invalid payment amount.") from exc
        if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
            raise ValueError("Payment amount must be positive with at most two decimals.")
        purpose = str(payment["purpose"]).strip()
        if not purpose or len(purpose) > 240:
            raise ValueError("Payment purpose is required and must be at most 240 characters.")

        creator_id = os.getenv("BANKING_CUSTOMER_CREATOR_ID")
        payment_type = os.getenv("BANKING_PAYMENT_TYPE")
        urgency = os.getenv("BANKING_PAYMENT_URGENCY")
        charges_type = os.getenv("BANKING_CHARGES_TYPE")
        if not all((creator_id, payment_type, urgency, charges_type)):
            raise BankingAdapterUnavailable(
                "Не настроены серверные параметры создания платежа. Черновик не создавался."
            )

        profile = await self._banking.get_client_profile(client_id)
        account_id = str(payment["account_id"])
        if account_id not in profile.get("accounts", []):
            raise ValueError("Счёт списания не принадлежит текущему клиенту.")
        counterparties = await self._banking.search_counterparties(client_id, "")
        matches = [item for item in counterparties if str(item.get("name", "")).casefold() == str(payment["counterparty"]).strip().casefold()]
        if len(matches) != 1:
            raise ValueError("Контрагент не найден однозначно в банковском справочнике.")
        cp = matches[0]
        if any(not cp.get(key) for key in ("name", "unp", "account", "bank", "bic")):
            raise ValueError("В справочнике контрагента отсутствуют обязательные реквизиты.")
        if not profile.get("unp"):
            raise ValueError("В профиле клиента отсутствует УНП плательщика.")

        idem = str(uuid5(NAMESPACE_URL, f"vadarod:{client_id}:{session_id}:{tool_call_id}"))
        created = await self._banking.create_payment_document(
            client_id, customer_creator_id=int(creator_id), idempotency_key=idem
        )
        document_id = str(created["id"])
        now = datetime.now(timezone.utc)
        attrs = [
            {"enumName": "PAYMENT_TYPE", "value": payment_type},
            {"enumName": "PAYMENT_PURPOSE", "value": purpose},
            {"enumName": "PAYMENT_URGENCY", "value": urgency},
            {"enumName": "CHARGES_TYPE", "value": charges_type},
            {"enumName": "COMMON_COLUMNS_DOC_DATE", "value": now.astimezone().strftime("%d.%m.%Y")},
            {"enumName": "COMMON_COLUMNS_DOC_NUMBER", "value": now.strftime("%Y%m%d%H%M%S")},
            {"enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT", "value": account_id},
            {"enumName": "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE", "value": "933"},
            {"enumName": "COMMON_COLUMNS_CONTRAGENT", "value": str(cp["name"])},
            {"enumName": "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER", "value": str(cp["unp"])},
            {"enumName": "COMMON_COLUMNS_CONTRAGENT_ACCOUNT", "value": str(cp["account"])},
            {"enumName": "CONTRAGENT_BANK_NAME", "value": str(cp["bank"])},
            {"enumName": "COMMON_COLUMNS_CONTRAGENT_BANK_BIC", "value": str(cp["bic"])},
            {"enumName": "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE", "value": "112"},
            {"enumName": "COMMON_COLUMNS_AMOUNT", "value": format(amount, ".2f")},
        ]
        filled = await self._banking.fill_payment_document(client_id, document_id, attrs)
        expires = (now + timedelta(hours=24)).isoformat().replace("+00:00", "Z")
        def mask(value: str) -> str:
            return f"{value[:4]}…{value[-4:]}" if len(value) > 10 else "••••"
        self._store.create_payment_draft(
            payment_id=document_id, session_id=session_id, client_id=client_id,
            payer_account_id=account_id, payer_account_masked=mask(account_id),
            counterparty_id=str(cp["counterparty_id"]), counterparty_name=str(cp["name"]),
            counterparty_account_masked=mask(str(cp["account"])),
            amount=format(amount, ".2f"), currency="BYN", purpose=purpose,
            expires_at=expires, source_document_id=document_id,
            request_id=request_id, actor="ai_backend",
        )
        return {
            "id": document_id, "status": filled.get("status", {}),
            "amount": format(amount, ".2f"), "currency": "BYN",
            "counterparty": cp["name"], "purpose": purpose,
            "message": "Черновик подготовлен. Подписание и отправка не выполнялись.",
        }

    @staticmethod
    def _failure(
        tool_call: ToolCall, code: str, message: str, *, retryable: bool = False
    ) -> ToolResult:
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name=tool_call.tool_name,
            success=False,
            error=ToolError(code=code, message=message, retryable=retryable),
        )
