from __future__ import annotations

import asyncio
from uuid import uuid4

import httpx

from app.banking.demo_adapter import DemoBankingAdapter
from app.main import app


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
    assert "Хакатон.rar" in body["data_source"]
    assert any("Будущие поступления" in item for item in body["assumptions"])\n    assert all("архив" not in item.lower() and "хакатон" not in item.lower() for item in body["assumptions"])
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
