"""Backend-owned execution boundary for AI-proposed tool calls.

The LLM/Orchestrator can propose only typed ToolCall objects. This executor
re-validates the call, enforces a deliberately small allow-list, binds every
operation to the session's client_id, and returns a normalized ToolResult.
No payment confirmation, signing, or submission operation exists here.
"""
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


class BankingAdapterUnavailable(RuntimeError):
    """Raised when no organiser-compatible banking adapter is configured."""


class UnavailableBankingAdapter:
    """Fail-closed adapter used until organiser API specifications are verified."""

    async def search_documents(self, client_id: str, filters: dict[str, Any]):
        raise BankingAdapterUnavailable(
            "Банковский Mock API ещё не настроен. Запрос не отправлялся в банк."
        )

    async def list_accounts(self, client_id: str):
        raise BankingAdapterUnavailable(
            "Банковский Mock API ещё не настроен. Запрос не отправлялся в банк."
        )


def _normalize_adapter_items(tool_name: ToolName, items: Any) -> list[dict[str, Any]]:
    """Project untrusted adapter rows onto operation-specific public fields."""
    if not isinstance(items, list):
        raise TypeError("Banking adapter returned an invalid collection")
    allowed = (
        {"id", "date", "amount", "currency", "counterparty_name", "purpose", "source"}
        if tool_name is ToolName.SEARCH_DOCUMENTS
        else {"id", "name", "currency", "balance", "source"}
    )
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("Banking adapter returned an invalid row")
        identifier = item.get("id")
        if not isinstance(identifier, (str, int)) or isinstance(identifier, bool):
            raise TypeError("Banking adapter row has no valid identifier")
        row: dict[str, Any] = {"id": str(identifier)}
        for key in allowed - {"id"}:
            value = item.get(key)
            if value is None:
                continue
            if not isinstance(value, (str, int, float, bool)) or isinstance(value, bool) and key in {"amount", "balance"}:
                raise TypeError("Banking adapter returned a non-scalar field")
            if isinstance(value, str) and len(value) > 500:
                raise TypeError("Banking adapter returned an oversized field")
            row[key] = value
        normalized.append(row)
    return normalized

class ToolExecutor:
    """Validate and execute the backend-supported subset of agent tools."""

    ALLOWED_TOOLS = frozenset(
        {
            ToolName.SEARCH_DOCUMENTS,
            ToolName.LIST_ACCOUNTS,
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
                "Этот инструмент не разрешён на стороне Backend.",
            )

        try:
            validated = self._registry.create_call(
                tool_call.tool_name, intent, tool_call.arguments
            )
            validated = validated.model_copy(
                update={"tool_call_id": tool_call.tool_call_id}
            )
            requested_client = validated.arguments.get("client_id")
            if requested_client != client_id:
                return self._failure(
                    tool_call,
                    "CLIENT_SCOPE_MISMATCH",
                    "Инструмент запрошен вне области доступа текущей сессии.",
                )

            if validated.tool_name is ToolName.SEARCH_DOCUMENTS:
                items = await self._banking.search_documents(
                    client_id, validated.arguments["filters"]
                )
            elif validated.tool_name is ToolName.LIST_ACCOUNTS:
                items = await self._banking.list_accounts(client_id)
            else:  # Defensive: keep the executor fail-closed if the enum grows.
                return self._failure(
                    tool_call,
                    "TOOL_NOT_ALLOWED",
                    "Этот инструмент не разрешён на стороне Backend.",
                )

            items = _normalize_adapter_items(validated.tool_name, items)
            source_ids = [item["id"] for item in items]
            return ToolResult(
                tool_call_id=validated.tool_call_id,
                tool_name=validated.tool_name,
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
                "Банковский Mock API ещё не настроен. Запрос не отправлялся в банк.",
                retryable=True,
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
