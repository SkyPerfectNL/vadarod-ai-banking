from __future__ import annotations

import asyncio
import pytest

from app.banking.demo_adapter import DemoBankingAdapter
from app.agent.tool_executor import ToolExecutor
from vadarod_agent.models import AgentIntent, ToolCall, ToolName


def test_demo_adapter_returns_only_masked_account_identifiers():
    accounts = asyncio.run(DemoBankingAdapter().list_accounts("100200300"))
    assert accounts == [{"accountNumber": "BY**...4821", "accountSuffix": "4821", "clientId": 100200300}]
    assert "BY11VADR00000000000000004821" not in str(accounts)


def test_demo_adapter_rejects_foreign_client_scope():
    with pytest.raises(PermissionError):
        asyncio.run(DemoBankingAdapter().list_accounts("999999999"))


def test_demo_forecast_fixtures_have_explicit_verified_direction():
    records = asyncio.run(DemoBankingAdapter().search_documents(
        "100200300", {"dateFrom": "2026-12-02", "dateTo": "2026-12-31", "account": "4821"}
    ))
    assert len(records) == 7
    assert all(record["direction"] in {"inflow", "outflow"} for record in records)
    assert all(type(record["included_in_forecast"]) is bool for record in records)


def test_tool_executor_preserves_only_validated_forecast_metadata():
    executor = ToolExecutor(DemoBankingAdapter())
    call = ToolCall(tool_name=ToolName.SEARCH_DOCUMENTS, arguments={
        "client_id": "100200300",
        "filters": {"dateFrom": "2026-12-02", "dateTo": "2026-12-31", "account": "4821"},
    })
    result = asyncio.run(executor.execute(call, intent=AgentIntent.FINANCIAL_FORECAST, client_id="100200300"))
    assert result.success
    item = result.data["items"][0]
    assert item["direction"] in {"inflow", "outflow"}
    assert type(item["included_in_forecast"]) is bool


def test_demo_http_api_runs_forecast_and_repeat_preview_end_to_end():
    import httpx

    from app.main import app

    old_resolver = getattr(app.state, "client_identity_resolver", None)
    old_adapter = app.state.banking_adapter
    old_executor = app.state.tool_executor
    adapter = DemoBankingAdapter()
    app.state.client_identity_resolver = lambda request: "100200300"
    app.state.banking_adapter = adapter
    app.state.tool_executor = ToolExecutor(adapter)

    async def exercise_api():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            session_response = await client.post(
                "/api/v1/chat/sessions",
                json={"client_id": "100200300"},
            )
            assert session_response.status_code == 201
            forecast_session = session_response.json()["session_id"]

            forecast = await client.post(
                "/api/v1/chat/messages",
                json={
                    "session_id": forecast_session,
                    "client_id": "100200300",
                    "message": "Хватит ли денег на основном счёте до конца этого месяца?",
                },
            )
            assert forecast.status_code == 200
            forecast_body = forecast.json()
            assert forecast_body["status"] == "completed", forecast_body
            assert forecast_body["data"]["type"] == "financial_forecast"
            assert forecast_body["data"]["projected_balance"] == "143900.80"
            assert len(forecast_body["data"]["source_documents"]) == 7

            repeat_session_response = await client.post(
                "/api/v1/chat/sessions",
                json={"client_id": "100200300"},
            )
            repeat_session = repeat_session_response.json()["session_id"]
            repeat = await client.post(
                "/api/v1/chat/messages",
                json={
                    "session_id": repeat_session,
                    "client_id": "100200300",
                    "message": "Подготовь повторный платёж поставщику Северный поток",
                },
            )
            assert repeat.status_code == 200
            repeat_body = repeat.json()
            assert repeat_body["status"] == "completed", repeat_body
            assert repeat_body["data"]["type"] == "payment_draft_preview"
            assert repeat_body["data"]["source_document"]["id"] == "D-02841"
            assert repeat_body["data"]["submitted"] is False
            assert "не отправлялся" in repeat_body["assistant_message"]

    try:
        asyncio.run(exercise_api())
    finally:
        app.state.banking_adapter = old_adapter
        app.state.tool_executor = old_executor
        if old_resolver is None:
            try:
                delattr(app.state, "client_identity_resolver")
            except AttributeError:
                pass
        else:
            app.state.client_identity_resolver = old_resolver
