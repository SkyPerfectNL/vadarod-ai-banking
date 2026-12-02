"""Allow-listed internal tool registry and argument validation.

These are team-internal tool contracts from API_MOCK_MAPPING.md, not organiser
HTTP endpoints. Backend must still enforce authorization and domain policy.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from .models import AgentIntent, ToolCall, ToolName


class ToolRegistryError(ValueError):
    """Raised when a tool is unavailable or its arguments violate the contract."""


_FILTER_FIELDS = frozenset(
    {
        "counterparty", "exclude_counterparty", "amount", "currency", "period",
        "account", "purpose", "latest_only", "dateFrom", "dateTo",
    }
)
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class ToolSpec:
    name: ToolName
    description: str
    allowed_intents: frozenset[AgentIntent]
    required_arguments: frozenset[str]
    optional_arguments: frozenset[str] = frozenset()


_ALL_OPERATION_INTENTS = frozenset(
    {
        AgentIntent.SEARCH_TRANSACTION,
        AgentIntent.PREPARE_REPEAT_PAYMENT,
        AgentIntent.FINANCIAL_FORECAST,
        AgentIntent.EXPLAIN_LAST_ACTION,
    }
)


_DEFAULT_SPECS = (
    ToolSpec(
        ToolName.GET_CLIENT_PROFILE,
        "Read the active synthetic client profile.",
        _ALL_OPERATION_INTENTS,
        frozenset({"client_id"}),
    ),
    ToolSpec(
        ToolName.LIST_ACCOUNTS,
        "List accounts owned by the active synthetic client.",
        frozenset(
            {
                AgentIntent.SEARCH_TRANSACTION,
                AgentIntent.PREPARE_REPEAT_PAYMENT,
                AgentIntent.FINANCIAL_FORECAST,
            }
        ),
        frozenset({"client_id"}),
    ),
    ToolSpec(
        ToolName.GET_ACCOUNT_BALANCE,
        "Read the balance of a previously resolved account.",
        frozenset({AgentIntent.FINANCIAL_FORECAST}),
        frozenset({"account_id"}),
    ),
    ToolSpec(
        ToolName.SEARCH_COUNTERPARTIES,
        "Resolve a counterparty using Backend-owned synthetic records.",
        frozenset({AgentIntent.PREPARE_REPEAT_PAYMENT}),
        frozenset({"client_id", "query"}),
    ),
    ToolSpec(
        ToolName.SEARCH_DOCUMENTS,
        "Search transaction/document records using normalized filters.",
        frozenset(
            {
                AgentIntent.SEARCH_TRANSACTION,
                AgentIntent.PREPARE_REPEAT_PAYMENT,
                AgentIntent.FINANCIAL_FORECAST,
            }
        ),
        frozenset({"client_id", "filters"}),
    ),
    ToolSpec(
        ToolName.GET_DOCUMENT,
        "Read a single document returned by a prior search.",
        frozenset(
            {
                AgentIntent.SEARCH_TRANSACTION,
                AgentIntent.PREPARE_REPEAT_PAYMENT,
                AgentIntent.EXPLAIN_LAST_ACTION,
            }
        ),
        frozenset({"client_id", "document_id"}),
    ),
    ToolSpec(
        ToolName.CREATE_PAYMENT_DRAFT,
        "Create a payment draft after required fields are validated.",
        frozenset({AgentIntent.PREPARE_NEW_PAYMENT, AgentIntent.PREPARE_REPEAT_PAYMENT}),
        frozenset({"client_id", "validated_payment"}),
    ),
    ToolSpec(
        ToolName.FILL_PAYMENT_DRAFT,
        "Fill an existing payment draft with validated attributes.",
        frozenset({AgentIntent.PREPARE_REPEAT_PAYMENT}),
        frozenset({"client_id", "document_id", "attributes"}),
    ),
    ToolSpec(
        ToolName.SIMULATE_WHAT_IF,
        "Calculate a hypothetical additional expense without changing banking state.",
        frozenset({AgentIntent.WHAT_IF_SIMULATION}),
        frozenset({"additional_expense", "currency"}),
        frozenset({"reserve_amount"}),
    ),
    ToolSpec(
        ToolName.GET_DOCUMENT_STATUS,
        "Read the status of an existing document.",
        frozenset(
            {
                AgentIntent.SEARCH_TRANSACTION,
                AgentIntent.PREPARE_REPEAT_PAYMENT,
                AgentIntent.EXPLAIN_LAST_ACTION,
            }
        ),
        frozenset({"client_id", "document_id"}),
    ),
)


class ToolRegistry:
    """Registry for safe, normalized tools available to the orchestrator."""

    def __init__(self, specs: tuple[ToolSpec, ...] = _DEFAULT_SPECS) -> None:
        self._specs = {spec.name: spec for spec in specs}
        if len(self._specs) != len(specs):
            raise ValueError("tool registry contains duplicate tool names")

    def get(self, name: ToolName) -> ToolSpec:
        try:
            return self._specs[name]
        except KeyError as exc:
            raise ToolRegistryError(f"Tool is not registered: {name.value}") from exc

    def allowed_for(self, intent: AgentIntent) -> tuple[ToolSpec, ...]:
        return tuple(
            spec for spec in self._specs.values() if intent in spec.allowed_intents
        )

    def create_call(
        self,
        name: ToolName,
        intent: AgentIntent,
        arguments: dict[str, Any],
    ) -> ToolCall:
        spec = self.get(name)
        if intent not in spec.allowed_intents:
            raise ToolRegistryError(
                f"Tool {name.value} is not allowed for intent {intent.value}"
            )

        if not isinstance(arguments, dict):
            raise ToolRegistryError("Tool arguments must be an object")

        supplied = frozenset(arguments)
        missing = spec.required_arguments - supplied
        extra = supplied - spec.required_arguments - spec.optional_arguments
        if missing:
            raise ToolRegistryError(
                f"Missing required arguments for {name.value}: {', '.join(sorted(missing))}"
            )
        if extra:
            raise ToolRegistryError(
                f"Unsupported arguments for {name.value}: {', '.join(sorted(extra))}"
            )

        self._validate_common_arguments(arguments)
        if name is ToolName.SEARCH_DOCUMENTS:
            self._validate_search_filters(arguments["filters"])
        elif name is ToolName.SEARCH_COUNTERPARTIES:
            self._require_text(arguments["query"], "query")
        elif name is ToolName.CREATE_PAYMENT_DRAFT:
            self._require_object(arguments["validated_payment"], "validated_payment")
        elif name is ToolName.FILL_PAYMENT_DRAFT:
            self._require_text(arguments["document_id"], "document_id")
            self._require_object(arguments["attributes"], "attributes")
        elif name in {ToolName.GET_DOCUMENT, ToolName.GET_DOCUMENT_STATUS}:
            self._require_text(arguments["document_id"], "document_id")
        elif name is ToolName.GET_ACCOUNT_BALANCE:
            self._require_text(arguments["account_id"], "account_id")
        elif name is ToolName.SIMULATE_WHAT_IF:
            try:
                expense = Decimal(str(arguments["additional_expense"]))
                reserve = Decimal(str(arguments["reserve_amount"])) if arguments.get("reserve_amount") is not None else None
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise ToolRegistryError("What-if amounts must be valid decimals") from exc
            if not expense.is_finite() or expense < 0:
                raise ToolRegistryError("additional_expense must be non-negative")
            if reserve is not None and (not reserve.is_finite() or reserve < 0):
                raise ToolRegistryError("reserve_amount must be non-negative")
            if not isinstance(arguments["currency"], str) or arguments["currency"] not in {"BYN", "EUR", "USD", "RUB"}:
                raise ToolRegistryError("currency is not supported for What-if")

        return ToolCall(tool_name=name, arguments=arguments)

    @staticmethod
    def _require_text(value: Any, field_name: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise ToolRegistryError(f"{field_name} must be a non-empty string")

    @classmethod
    def _require_object(cls, value: Any, field_name: str) -> None:
        if not isinstance(value, dict):
            raise ToolRegistryError(f"{field_name} must be an object")

    @classmethod
    def _validate_common_arguments(cls, arguments: dict[str, Any]) -> None:
        if "client_id" in arguments:
            cls._require_text(arguments["client_id"], "client_id")
        if "document_id" in arguments:
            cls._require_text(arguments["document_id"], "document_id")

    @classmethod
    def _validate_search_filters(cls, filters: Any) -> None:
        cls._require_object(filters, "filters")
        extra = set(filters) - _FILTER_FIELDS
        if extra:
            raise ToolRegistryError(
                f"Unsupported search filters: {', '.join(sorted(extra))}"
            )

        for field_name in ("counterparty", "exclude_counterparty", "period", "account", "purpose"):
            if field_name in filters:
                cls._require_text(filters[field_name], field_name)

        if "latest_only" in filters and type(filters["latest_only"]) is not bool:
            raise ToolRegistryError("latest_only must be a boolean")

        if "amount" in filters:
            try:
                amount = Decimal(str(filters["amount"]))
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise ToolRegistryError("amount must be a valid decimal") from exc
            if not amount.is_finite() or amount <= 0:
                raise ToolRegistryError("amount must be greater than zero")

        if "currency" in filters:
            currency = filters["currency"]
            if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
                raise ToolRegistryError("currency must be a three-letter uppercase code")

        date_from = filters.get("dateFrom")
        date_to = filters.get("dateTo")
        if (date_from is None) != (date_to is None):
            raise ToolRegistryError("dateFrom and dateTo must be supplied together")
        if date_from is not None:
            from datetime import date

            if (
                not isinstance(date_from, str)
                or not isinstance(date_to, str)
                or not _DATE_PATTERN.fullmatch(date_from)
                or not _DATE_PATTERN.fullmatch(date_to)
            ):
                raise ToolRegistryError("dateFrom and dateTo must use YYYY-MM-DD")
            try:
                if date.fromisoformat(date_from) > date.fromisoformat(date_to):
                    raise ToolRegistryError("dateFrom cannot be after dateTo")
            except ValueError as exc:
                raise ToolRegistryError("dateFrom and dateTo must be valid calendar dates") from exc
