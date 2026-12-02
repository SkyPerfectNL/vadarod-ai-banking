from __future__ import annotations

import asyncio
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from app.banking.demo_adapter import DemoBankingAdapter
from app.core.errors import BackendError
from app.main import app, _validate_what_if_tool_call
from vadarod_agent import AgentOrchestrator
from vadarod_agent.models import AgentIntent, ToolCall, ToolName


CLIENT_ID = "2000000021"


class SyncASGITestClient:
    def __init__(self, application):
        self.application = application

    def post(self, url, *, json=None, headers=None):
        request_headers = dict(headers or {})
        request_headers.setdefault("X-Test-Client", CLIENT_ID)
        self.application.state.client_identity_resolver = (
            lambda request: request.headers.get("X-Test-Client")
        )

        async def send():
            transport = httpx.ASGITransport(app=self.application)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.post(url, json=json, headers=request_headers)

        return asyncio.run(send())


app.state.client_identity_resolver = lambda request: request.headers.get("X-Test-Client")
client = SyncASGITestClient(app)


def _session(client_id: str = CLIENT_ID) -> str:
    session_id = f"sess_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)
    return session_id


def test_what_if_uses_account_balance_and_records_simulation_audit():
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter()
    session_id = _session()
    try:
        response = client.post(
            "/api/v1/simulations/what-if",
            json={
                "session_id": session_id,
                "additional_expense": "20000.00",
                "currency": "BYN",
                "reserve_amount": "5000.00",
            },
        )
    finally:
        app.state.banking_adapter = original_adapter

    assert response.status_code == 200
    body = response.json()
    assert body["type"] == "what_if_simulation"
    assert body["account_suffix"] == "0011"
    assert body["balance_before"] == "36750.00"
    assert body["additional_expense"] == "20000.00"
    assert body["balance_after_scenario"] == "16750.00"
    assert body["delta"] == "-20000.00"
    assert body["reserve_status"] == "at_or_above_reserve"
    assert body["banking_state_changed"] is False
    assert "data_source" not in body
    assert any("Будущие поступления" in item for item in body["assumptions"])
    assert all("архив" not in item.lower() and "хакатон" not in item.lower() for item in body["assumptions"])
    assert "BY02BPSB30121962750139330011" not in response.text

    events = app.state.store.list_audit_events(session_id=session_id)
    event = next(item for item in events if item["event_type"] == "WHAT_IF_SCENARIO_CALCULATED")
    assert event["metadata"]["scenario_type"] == "single_additional_expense"
    assert event["metadata"]["balance_after_scenario"] == "16750.00"
    assert event["metadata"]["banking_state_changed"] is False


def test_what_if_warns_when_scenario_breaks_user_defined_reserve():
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter()
    try:
        response = client.post(
            "/api/v1/simulations/what-if",
            json={
                "session_id": _session(),
                "additional_expense": "15000.00",
                "currency": "BYN",
                "reserve_amount": "22000.00",
            },
        )
    finally:
        app.state.banking_adapter = original_adapter

    assert response.status_code == 200
    body = response.json()
    assert body["balance_after_scenario"] == "21750.00"
    assert body["reserve_status"] == "below_reserve"


def test_what_if_does_not_convert_currency_implicitly():
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter()
    try:
        response = client.post(
            "/api/v1/simulations/what-if",
            json={
                "session_id": _session(),
                "additional_expense": "100.00",
                "currency": "USD",
            },
        )
    finally:
        app.state.banking_adapter = original_adapter

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CURRENCY_MISMATCH"
    assert "Конвертация не выполняется" in response.json()["error"]["message"]


def test_what_if_requires_session_owned_by_authenticated_client():
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter()
    try:
        response = client.post(
            "/api/v1/simulations/what-if",
            json={
                "session_id": _session("2000000020"),
                "additional_expense": "100.00",
                "currency": "BYN",
            },
        )
    finally:
        app.state.banking_adapter = original_adapter

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_what_if_rejects_negative_expense_before_adapter_call():
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter()
    try:
        response = client.post(
            "/api/v1/simulations/what-if",
            json={
                "session_id": _session(),
                "additional_expense": "-1.00",
                "currency": "BYN",
            },
        )
    finally:
        app.state.banking_adapter = original_adapter

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_what_if_accepts_zero_expense_for_negated_scenario():
    original_adapter = app.state.banking_adapter
    session_id = _session()
    app.state.banking_adapter = DemoBankingAdapter()
    try:
        response = client.post(
            "/api/v1/simulations/what-if",
            json={
                "session_id": session_id,
                "additional_expense": "0.00",
                "currency": "BYN",
            },
        )
    finally:
        app.state.banking_adapter = original_adapter

    assert response.status_code == 200
    body = response.json()
    assert body["balance_before"] == "36750.00"
    assert body["additional_expense"] == "0.00"
    assert body["balance_after_scenario"] == "36750.00"
    assert body["delta"] == "0.00"
    assert body["banking_state_changed"] is False
    events = app.state.store.list_audit_events(session_id=session_id)
    event = next(item for item in events if item["event_type"] == "WHAT_IF_SCENARIO_CALCULATED")
    assert event["metadata"]["scenario_type"] == "no_additional_expense"



def test_chat_routes_natural_language_what_if_through_orchestrator():
    original_adapter = app.state.banking_adapter
    original_orchestrator = app.state.orchestrator
    app.state.banking_adapter = DemoBankingAdapter()
    app.state.orchestrator = AgentOrchestrator()
    session_id = _session()
    try:
        response = client.post(
            "/api/v1/chat/messages",
            json={
                "session_id": session_id,
                "client_id": CLIENT_ID,
                "message": "Что будет, если потрачу 20000 BYN, резерв 5000 BYN?",
            },
        )
    finally:
        app.state.banking_adapter = original_adapter
        app.state.orchestrator = original_orchestrator

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["data"]["type"] == "what_if_simulation"
    assert body["data"]["balance_before"] == "36750.00"
    assert body["data"]["balance_after_scenario"] == "16750.00"
    assert body["data"]["banking_state_changed"] is False
    assert "не изменяются" in body["assistant_message"]

    events = app.state.store.list_audit_events(session_id=session_id)
    what_if_event = next(
        item for item in events if item["event_type"] == "WHAT_IF_SCENARIO_CALCULATED"
    )
    tool_event = next(
        item for item in events if item["event_type"] == "TOOL_EXECUTED"
    )
    assert what_if_event["metadata"]["banking_state_changed"] is False
    assert tool_event["outcome"] == "success"
    assert tool_event["metadata"]["tool_name"] == "simulate_what_if"


def test_chat_what_if_backend_error_is_not_reported_as_success():
    original_adapter = app.state.banking_adapter
    original_orchestrator = app.state.orchestrator
    app.state.banking_adapter = DemoBankingAdapter()
    app.state.orchestrator = AgentOrchestrator()
    session_id = _session()
    try:
        response = client.post(
            "/api/v1/chat/messages",
            json={
                "session_id": session_id,
                "client_id": CLIENT_ID,
                "message": "Что будет, если потрачу 500 USD?",
            },
        )
    finally:
        app.state.banking_adapter = original_adapter
        app.state.orchestrator = original_orchestrator

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["data"] is None
    assert "Конвертация не выполняется" in body["assistant_message"]
    events = app.state.store.list_audit_events(session_id=session_id)
    tool_event = next(
        item for item in events if item["event_type"] == "TOOL_EXECUTED"
    )
    assert tool_event["outcome"] == "failed"

def test_backend_what_if_boundary_rejects_wrong_tool_and_intent():
    session_id = _session()
    arguments = {"additional_expense": "500", "currency": "BYN"}

    wrong_tool = ToolCall(
        tool_name=ToolName.LIST_ACCOUNTS,
        arguments=arguments,
    )
    with pytest.raises(BackendError) as tool_error:
        _validate_what_if_tool_call(
            wrong_tool, AgentIntent.WHAT_IF_SIMULATION, session_id
        )
    assert tool_error.value.code == "TOOL_NOT_ALLOWED"

    wrong_intent = ToolCall(
        tool_name=ToolName.SIMULATE_WHAT_IF,
        arguments=arguments,
    )
    with pytest.raises(BackendError) as intent_error:
        _validate_what_if_tool_call(
            wrong_intent, AgentIntent.FINANCIAL_FORECAST, session_id
        )
    assert intent_error.value.code == "TOOL_INTENT_MISMATCH"


def test_backend_what_if_boundary_rejects_extra_and_negative_arguments():
    session_id = _session()
    extra_argument = ToolCall(
        tool_name=ToolName.SIMULATE_WHAT_IF,
        arguments={
            "additional_expense": "500",
            "currency": "BYN",
            "account_suffix": "0011",
        },
    )
    with pytest.raises(BackendError) as extra_error:
        _validate_what_if_tool_call(
            extra_argument, AgentIntent.WHAT_IF_SIMULATION, session_id
        )
    assert extra_error.value.code == "INVALID_WHAT_IF_ARGUMENTS"

    negative_reserve = ToolCall(
        tool_name=ToolName.SIMULATE_WHAT_IF,
        arguments={
            "additional_expense": "500",
            "currency": "BYN",
            "reserve_amount": "-100",
        },
    )
    with pytest.raises(BackendError) as reserve_error:
        _validate_what_if_tool_call(
            negative_reserve, AgentIntent.WHAT_IF_SIMULATION, session_id
        )
    assert reserve_error.value.code == "INVALID_WHAT_IF_ARGUMENTS"


def test_backend_what_if_boundary_returns_typed_decimal_request():
    request = _validate_what_if_tool_call(
        ToolCall(
            tool_name=ToolName.SIMULATE_WHAT_IF,
            arguments={
                "additional_expense": "500.00",
                "currency": "BYN",
                "reserve_amount": "100.00",
            },
        ),
        AgentIntent.WHAT_IF_SIMULATION,
        _session(),
    )

    assert request.additional_expense == Decimal("500.00")
    assert request.reserve_amount == Decimal("100.00")
    assert request.currency == "BYN"
