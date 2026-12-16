from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from app.banking.demo_adapter import DemoBankingAdapter
from app.agent.tool_executor import ToolExecutor
from vadarod_agent.models import AgentIntent, ToolCall, ToolName

DEFAULT_CLIENT = "2000000021"


def test_demo_adapter_uses_hackathon_archive_client_and_account_data():
    adapter = DemoBankingAdapter()
    profile = asyncio.run(adapter.get_client_profile(DEFAULT_CLIENT))
    accounts = asyncio.run(adapter.list_accounts(DEFAULT_CLIENT))
    balance = asyncio.run(adapter.get_account_balance(DEFAULT_CLIENT, "0011"))
    assert profile["client_id"] == DEFAULT_CLIENT
    assert "name" not in profile
    assert profile["accounts_count"] == 1
    assert accounts == [{"accountNumber": "BY**...0011", "accountSuffix": "0011", "clientId": 2000000021}]
    assert balance["balance"] == "36750.00"
    assert balance["currency"]["alphaCode"] == "BYN"


def test_demo_adapter_returns_only_counterparties_linked_to_active_client():
    parties = asyncio.run(DemoBankingAdapter().search_counterparties(DEFAULT_CLIENT, "Эпсилон"))
    assert len(parties) == 1
    assert parties[0]["counterparty_id"] == "CP-005"
    assert parties[0]["name"] == "ООО Эпсилон"
    assert parties[0]["account_masked"].endswith("0000")
    assert "BY97BPSB30121962750139370000" not in str(parties)


def test_demo_adapter_searches_real_archive_documents_and_statuses():
    adapter = DemoBankingAdapter()
    documents = asyncio.run(adapter.search_documents(
        DEFAULT_CLIENT, {"dateFrom": "2026-11-01", "dateTo": "2026-11-30", "counterparty": "Эпсилон"}
    ))
    assert [item["id"] for item in documents] == ["20095201", "20095200"]
    assert documents[0]["amount"] == "3120.75"
    assert documents[0]["currency"] == "BYN"
    assert documents[0]["status"]["name"] == "Исполнен"
    assert "direction" not in documents[0]
    assert "included_in_forecast" not in documents[0]
    detail = asyncio.run(adapter.get_document(DEFAULT_CLIENT, "20095201"))
    status = asyncio.run(adapter.get_document_status(DEFAULT_CLIENT, "20095201"))
    assert detail["counterparty_name"] == "ООО Эпсилон"
    assert status["status"]["id"] == 17041


def test_demo_adapter_rejects_cross_client_access():
    with pytest.raises(PermissionError):
        asyncio.run(DemoBankingAdapter().list_accounts("2000000030"))


def test_demo_adapter_does_not_reconcile_source_archive_account_mismatches():
    adapter = DemoBankingAdapter("2000000030")
    with pytest.raises(LookupError):
        asyncio.run(adapter.get_account_balance("2000000030", "0014"))
    with pytest.raises(PermissionError):
        asyncio.run(adapter.get_account_balance("2000000030", "BY02BPSB30121962750139330010"))


def test_tool_executor_uses_the_archive_adapter_for_all_seven_read_tools():
    adapter = DemoBankingAdapter()
    executor = ToolExecutor(adapter)
    calls = [
        (ToolName.GET_CLIENT_PROFILE, {"client_id": DEFAULT_CLIENT}, AgentIntent.SEARCH_TRANSACTION),
        (ToolName.LIST_ACCOUNTS, {"client_id": DEFAULT_CLIENT}, AgentIntent.SEARCH_TRANSACTION),
        (ToolName.GET_ACCOUNT_BALANCE, {"account_id": "0011"}, AgentIntent.FINANCIAL_FORECAST),
        (ToolName.SEARCH_COUNTERPARTIES, {"client_id": DEFAULT_CLIENT, "query": "Эпсилон"}, AgentIntent.PREPARE_REPEAT_PAYMENT),
        (ToolName.SEARCH_DOCUMENTS, {"client_id": DEFAULT_CLIENT, "filters": {"counterparty": "Эпсилон"}}, AgentIntent.SEARCH_TRANSACTION),
        (ToolName.GET_DOCUMENT, {"client_id": DEFAULT_CLIENT, "document_id": "20095201"}, AgentIntent.SEARCH_TRANSACTION),
        (ToolName.GET_DOCUMENT_STATUS, {"client_id": DEFAULT_CLIENT, "document_id": "20095201"}, AgentIntent.SEARCH_TRANSACTION),
    ]
    async def run_all():
        results = []
        for tool_name, arguments, intent in calls:
            results.append(await executor.execute(
                ToolCall(tool_name=tool_name, arguments=arguments), intent=intent, client_id=DEFAULT_CLIENT
            ))
        return results
    results = asyncio.run(run_all())
    assert all(result.success for result in results)
    assert [result.tool_name for result in results] == [item[0] for item in calls]


def test_demo_overview_returns_customer_facing_account_summary():
    adapter = DemoBankingAdapter()
    overview = adapter.get_overview(DEFAULT_CLIENT)
    assert overview["client"] == {"account_suffix": "0011"}
    assert overview["balance"] == "36750.00"
    assert overview["metrics"]["planned_documents"] == 0
    assert "source" not in overview and "source_note" not in overview

    documents = [adapter._normalize_document(item) for item in adapter._client_documents(DEFAULT_CLIENT)]
    dated = [item["date"] for item in documents if item.get("date")]
    latest_period = max(dated)[:7]
    expected_outflows = sum(
        (
            Decimal(str(item["amount"]))
            for item in documents
            if item.get("date", "").startswith(latest_period)
            and item.get("docType") == "PAYDOCBY"
            and item.get("currency") == "BYN"
            and item.get("status", {}).get("name") == "Исполнен"
            and item.get("amount") is not None
        ),
        Decimal("0"),
    )
    assert overview["metrics"]["outflows_month"] == format(expected_outflows, ".2f")
