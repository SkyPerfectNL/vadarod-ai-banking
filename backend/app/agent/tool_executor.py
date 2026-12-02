"""Backend-owned execution boundary for AI-proposed tool calls."""
from __future__ import annotations

from typing import Any
import re

from vadarod_agent.models import (
    AgentIntent,
    ToolCall,
    ToolError,
    ToolName,
    ToolResult,
)
from vadarod_agent.tool_registry import ToolRegistry, ToolRegistryError

from app.banking.http_adapter import BankingApiError
from app.banking.payment_service import PaymentDraftPreparationService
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
    resolve_payment_details = _unavailable
    create_payment_draft = _unavailable
    fill_payment_draft = _unavailable



def _normalize_adapter_items(tool_name: ToolName, items: Any) -> list[dict[str, Any]]:
    """Allow-list every field that may cross from the banking adapter to the agent."""
    if not isinstance(items, list):
        raise TypeError("Banking adapter returned an invalid collection")
    allowed = {
        ToolName.GET_CLIENT_PROFILE: {"client_id", "name", "bank_name", "accounts_count"},
        ToolName.LIST_ACCOUNTS: {"accountNumber", "accountSuffix", "clientId"},
        ToolName.GET_ACCOUNT_BALANCE: {"accountNumber", "clientId", "currency", "balance"},
        ToolName.SEARCH_COUNTERPARTIES: {
            "counterparty_id", "name", "unp_masked", "account_masked", "bank", "bic", "client_id"
        },
        ToolName.SEARCH_DOCUMENTS: {
            "id", "docType", "date", "amount", "currency", "counterparty_name",
            "purpose", "status", "direction", "included_in_forecast"
        },
        ToolName.GET_DOCUMENT: {
            "id", "docType", "date", "amount", "currency", "counterparty_name", "purpose", "status"
        },
        ToolName.GET_DOCUMENT_STATUS: {"id", "status"},
        ToolName.CREATE_PAYMENT_DRAFT: {
            "id", "payment_status", "amount", "currency", "counterparty_name",
            "counterparty_account_masked", "payer_account_masked", "purpose",
            "review_fingerprint", "expires_at", "version", "submitted",
        },
    }.get(tool_name)
    if allowed is None:
        raise TypeError("No safe output schema is registered for this tool")

    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("Banking adapter returned an invalid row")
        row: dict[str, Any] = {}
        for key in allowed:
            value = item.get(key)
            if value is None:
                continue
            if key == "direction":
                if value not in {"inflow", "outflow"}:
                    raise TypeError("Banking adapter returned an invalid direction")
                row[key] = value
                continue
            if key == "included_in_forecast":
                if type(value) is not bool:
                    raise TypeError("Banking adapter returned an invalid forecast inclusion flag")
                row[key] = value
                continue
            if key == "currency" and isinstance(value, dict):
                nested = {k: value[k] for k in ("code", "alphaCode") if k in value}
                if not nested or any(not isinstance(v, str) or len(v) > 8 for v in nested.values()):
                    raise TypeError("Banking adapter returned invalid currency data")
                row[key] = nested
                continue
            if key == "status" and isinstance(value, dict):
                nested = {k: value[k] for k in ("id", "name") if k in value}
                if not isinstance(nested.get("name"), str):
                    raise TypeError("Banking adapter returned invalid status data")
                if nested.get("id") is not None and not isinstance(nested["id"], (str, int)):
                    raise TypeError("Banking adapter returned invalid status id")
                row[key] = nested
                continue
            if not isinstance(value, (str, int, float, bool)):
                raise TypeError("Banking adapter returned a non-scalar field")
            if isinstance(value, str) and len(value) > 500:
                raise TypeError("Banking adapter returned an oversized field")
            if isinstance(value, bool) and key in {"amount", "balance", "accounts_count", "clientId"}:
                raise TypeError("Banking adapter returned an invalid numeric field")
            row[key] = value

        if tool_name in {
            ToolName.SEARCH_DOCUMENTS, ToolName.GET_DOCUMENT, ToolName.GET_DOCUMENT_STATUS,
            ToolName.CREATE_PAYMENT_DRAFT,
        }:
            identifier = row.get("id")
            if not isinstance(identifier, (str, int)) or isinstance(identifier, bool):
                raise TypeError("Banking adapter row has no valid identifier")
            row["id"] = str(identifier)
        if tool_name is ToolName.LIST_ACCOUNTS:
            suffix = row.get("accountSuffix")
            if not isinstance(suffix, str) or not re.fullmatch(r"\d{4}", suffix):
                raise TypeError("Banking adapter row has no safe account suffix")
        normalized.append(row)
    return normalized


class ToolExecutor:
    """Validate tools, bind them to a session client, and enforce a strict allow-list."""

    ALLOWED_TOOLS = frozenset(
        {
            ToolName.GET_CLIENT_PROFILE,
            ToolName.LIST_ACCOUNTS,
            ToolName.GET_ACCOUNT_BALANCE,
            ToolName.SEARCH_COUNTERPARTIES,
            ToolName.SEARCH_DOCUMENTS,
            ToolName.GET_DOCUMENT,
            ToolName.GET_DOCUMENT_STATUS,
            ToolName.CREATE_PAYMENT_DRAFT,
        }
    )

    def __init__(
        self,
        banking_adapter: Any,
        registry: ToolRegistry | None = None,
        *,
        store: SQLiteStore | None = None,
    ):
        self._banking = banking_adapter
        self._registry = registry or ToolRegistry()
        self._payment_drafts = (
            PaymentDraftPreparationService(banking_adapter, store)
            if store is not None
            else None
        )

    async def execute(
        self,
        tool_call: ToolCall,
        *,
        intent: AgentIntent,
        client_id: str,
        session_id: str | None = None,
        request_id: str | None = None,
        payment_authorized: bool = False,
    ) -> ToolResult:
        if tool_call.tool_name not in self.ALLOWED_TOOLS:
            return self._failure(
                tool_call,
                "TOOL_NOT_ALLOWED",
                "Этот инструмент пока не разрешён на стороне Backend.",
            )
        try:
            validated = self._registry.create_call(
                tool_call.tool_name, intent, tool_call.arguments
            ).model_copy(update={"tool_call_id": tool_call.tool_call_id})
            args = validated.arguments
            requested_client = args.get("client_id")
            if requested_client is not None and str(requested_client) != str(client_id):
                return self._failure(
                    tool_call,
                    "CLIENT_SCOPE_MISMATCH",
                    "Инструмент запрошен вне области доступа текущей сессии.",
                )

            name = validated.tool_name
            if name is ToolName.GET_CLIENT_PROFILE:
                items = [await self._banking.get_client_profile(client_id)]
            elif name is ToolName.LIST_ACCOUNTS:
                items = await self._banking.list_accounts(client_id)
            elif name is ToolName.GET_ACCOUNT_BALANCE:
                # The adapter resolves the supplied IBAN/suffix against the
                # session client's profile before making the balance request.
                items = [
                    await self._banking.get_account_balance(
                        client_id, args["account_id"]
                    )
                ]
            elif name is ToolName.SEARCH_COUNTERPARTIES:
                items = await self._banking.search_counterparties(
                    client_id, args["query"]
                )
            elif name is ToolName.SEARCH_DOCUMENTS:
                filters = dict(args["filters"])
                if intent is AgentIntent.PREPARE_REPEAT_PAYMENT:
                    # A repeat-payment proposal must be based on a completed
                    # historical transaction, never a future scheduled item.
                    filters["latest_only"] = True
                items = await self._banking.search_documents(client_id, filters)
            elif name is ToolName.GET_DOCUMENT:
                items = [
                    await self._banking.get_document(
                        client_id, args["document_id"]
                    )
                ]
            elif name is ToolName.GET_DOCUMENT_STATUS:
                items = [
                    await self._banking.get_document_status(
                        client_id, args["document_id"]
                    )
                ]
            elif name is ToolName.CREATE_PAYMENT_DRAFT:
                if self._payment_drafts is None or session_id is None or request_id is None:
                    return self._failure(
                        tool_call,
                        "PAYMENT_DRAFT_CONTEXT_REQUIRED",
                        "Создание черновика недоступно без сохранённой сессии Backend.",
                    )
                if not payment_authorized:
                    return self._failure(
                        tool_call,
                        "PAYMENT_CONFIRMATION_REQUIRED",
                        "Backend не разрешил создание черновика без подтверждённого согласия пользователя.",
                    )
                items = [
                    await self._payment_drafts.prepare(
                        client_id=client_id,
                        session_id=session_id,
                        request_id=request_id,
                        tool_call_id=validated.tool_call_id,
                        validated_payment=args["validated_payment"],
                    )
                ]
            else:
                return self._failure(
                    tool_call,
                    "TOOL_NOT_ALLOWED",
                    "Этот инструмент пока не разрешён на стороне Backend.",
                )

            items = _normalize_adapter_items(name, items)

            # Defence in depth: reject a balance response that does not repeat
            # the active session client identity. No raw upstream body is exposed.
            if name is ToolName.GET_ACCOUNT_BALANCE:
                if str(items[0].get("clientId")) != str(int(client_id)):
                    return self._failure(
                        tool_call,
                        "CLIENT_SCOPE_MISMATCH",
                        "Остаток не относится к клиенту текущей сессии.",
                    )

            source_ids = [
                str(item["id"])
                for item in items
                if isinstance(item.get("id"), (str, int))
                and not isinstance(item.get("id"), bool)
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
                tool_call,
                "INVALID_TOOL_ARGUMENTS",
                "Аргументы инструмента не прошли проверку Backend.",
            )
        except BankingAdapterUnavailable:
            return self._failure(
                tool_call,
                "BANKING_API_NOT_CONFIGURED",
                "Банковский Mock API не настроен. Запрос не отправлялся.",
                retryable=True,
            )
        except BankingApiError as exc:
            return self._failure(
                tool_call,
                exc.code,
                exc.message,
                retryable=exc.retryable,
            )
        except Exception:
            # Do not expose upstream payloads, exception text, or credentials.
            return self._failure(
                tool_call,
                "TOOL_EXECUTION_FAILED",
                "Не удалось выполнить банковский инструмент.",
                retryable=True,
            )

    @staticmethod
    def _failure(
        tool_call: ToolCall,
        code: str,
        message: str,
        *,
        retryable: bool = False,
    ) -> ToolResult:
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name=tool_call.tool_name,
            success=False,
            error=ToolError(code=code, message=message, retryable=retryable),
        )
