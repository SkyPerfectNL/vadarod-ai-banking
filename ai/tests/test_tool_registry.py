import pytest

from vadarod_agent.models import AgentIntent, ToolName
from vadarod_agent.tool_registry import ToolRegistry, ToolRegistryError


def test_search_documents_accepts_normalized_filter_contract() -> None:
    call = ToolRegistry().create_call(
        ToolName.SEARCH_DOCUMENTS,
        AgentIntent.SEARCH_TRANSACTION,
        {
            "client_id": "synthetic-client-01",
            "filters": {
                "counterparty": "ООО Альфа",
                "amount": "500.00",
                "currency": "BYN",
                "period": "за ноябрь",
            },
        },
    )

    assert call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert call.arguments["filters"]["amount"] == "500.00"


def test_registry_rejects_tool_not_allowed_for_intent() -> None:
    with pytest.raises(ToolRegistryError, match="not allowed"):
        ToolRegistry().create_call(
            ToolName.GET_ACCOUNT_BALANCE,
            AgentIntent.SEARCH_TRANSACTION,
            {"account_id": "account-1"},
        )


def test_registry_rejects_unknown_arguments() -> None:
    with pytest.raises(ToolRegistryError, match="Unsupported arguments"):
        ToolRegistry().create_call(
            ToolName.LIST_ACCOUNTS,
            AgentIntent.FINANCIAL_FORECAST,
            {"client_id": "synthetic-client-01", "include_private_data": True},
        )


@pytest.mark.parametrize("amount", ["0", "-1", "NaN", "Infinity", "invalid"])
def test_registry_rejects_invalid_money_filters(amount: str) -> None:
    with pytest.raises(ToolRegistryError):
        ToolRegistry().create_call(
            ToolName.SEARCH_DOCUMENTS,
            AgentIntent.SEARCH_TRANSACTION,
            {
                "client_id": "synthetic-client-01",
                "filters": {"amount": amount},
            },
        )


def test_registry_rejects_currency_that_is_not_iso_code() -> None:
    with pytest.raises(ToolRegistryError, match="three-letter uppercase"):
        ToolRegistry().create_call(
            ToolName.SEARCH_DOCUMENTS,
            AgentIntent.SEARCH_TRANSACTION,
            {
                "client_id": "synthetic-client-01",
                "filters": {"currency": "рубли"},
            },
        )


def test_registry_exposes_only_tools_for_current_intent() -> None:
    names = {spec.name for spec in ToolRegistry().allowed_for(AgentIntent.FINANCIAL_FORECAST)}

    assert ToolName.LIST_ACCOUNTS in names
    assert ToolName.GET_ACCOUNT_BALANCE in names
    assert ToolName.CREATE_PAYMENT_DRAFT not in names


def test_registry_allows_create_payment_draft_for_new_payment_intent() -> None:
    call = ToolRegistry().create_call(
        ToolName.CREATE_PAYMENT_DRAFT,
        AgentIntent.PREPARE_NEW_PAYMENT,
        {
            "client_id": "synthetic-client-01",
            "validated_payment": {
                "account_id": "1234",
                "counterparty": "ООО АСТРА",
                "amount": "500",
                "currency": "BYN",
                "purpose": "Оплата по договору",
            },
        },
    )
    assert call.tool_name is ToolName.CREATE_PAYMENT_DRAFT
