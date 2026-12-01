"""Backend-owned execution boundary for AI-proposed tool calls."""
from __future__ import annotations

from typing import Any

from vadarod_agent.models import (
    AgentIntent,
    ToolCall,
    ToolError,
    ToolName,
    ToolResult,
)
from vadarod_agent.tool_registry import ToolRegistry, ToolRegistryError

from app.banking.http_adapter import BankingApiError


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
        }
    )

    def __init__(self, banking_adapter: Any, registry: ToolRegistry | None = None):
        self._banking = banking_adapter
        self._registry = registry or ToolRegistry()

    async def execute(
        self,
        tool_call: ToolCall,
        *,
        intent: AgentIntent,
        client_id: str,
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
                items = await self._banking.search_documents(
                    client_id, args["filters"]
                )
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
            else:
                return self._failure(
                    tool_call,
                    "TOOL_NOT_ALLOWED",
                    "Этот инструмент пока не разрешён на стороне Backend.",
                )

            if not isinstance(items, list) or any(
                not isinstance(item, dict) for item in items
            ):
                raise TypeError("Banking adapter returned an invalid collection")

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
