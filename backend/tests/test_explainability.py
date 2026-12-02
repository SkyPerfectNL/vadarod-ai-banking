from __future__ import annotations

import asyncio
from uuid import uuid4

import httpx

from app.main import app


CLIENT_ID = "2000000021"


class SyncASGITestClient:
    def __init__(self, application):
        self.application = application

    def get(self, url, *, headers=None):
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
                return await client.get(url, headers=request_headers)

        return asyncio.run(send())


app.state.client_identity_resolver = lambda request: request.headers.get("X-Test-Client")
client = SyncASGITestClient(app)


def _seed_session(client_id: str = CLIENT_ID) -> str:
    session_id = f"sess_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)
    return session_id


def test_explain_last_action_reconstructs_legacy_tool_trace_and_sources():
    session_id = _seed_session()
    workflow_id = f"wf_{uuid4().hex}"
    request_id = f"req_{uuid4().hex}"
    store = app.state.store
    store.create_workflow(
        workflow_id=workflow_id,
        session_id=session_id,
        intent="search_transaction",
        status="completed",
    )
    store.update_workflow(
        workflow_id,
        collected_slots={
            "counterparty": "ООО Эпсилон",
            "period": "за ноябрь 2026",
            "account": "BY02BPSB30121962750139330011",
        },
        executed_tool_refs=["call-search-1"],
        current_step="completed",
        result_refs=["20095201"],
        status="completed",
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=session_id,
        event_type="USER_MESSAGE_RECEIVED",
        actor="user",
        outcome="accepted",
        metadata={"message_length": 36},
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=session_id,
        workflow_id=workflow_id,
        event_type="TOOL_EXECUTED",
        actor="backend",
        resource_id="call-search-1",
        outcome="success",
        metadata={"tool_name": "search_documents", "source_count": 1, "step": 1},
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=session_id,
        workflow_id=workflow_id,
        event_type="AGENT_RESPONSE_CREATED",
        actor="agent",
        outcome="completed",
        metadata={"intent": "search_transaction", "status": "completed"},
    )

    response = client.get(
        f"/api/v1/activity/explain?session_id={session_id}"
    )

    assert response.status_code == 200
    body = response.json()
    data = body["data"]
    assert data["type"] == "action_explanation"
    assert data["intent_label"] == "Поиск платёжных документов"
    assert data["status"] == "completed"
    assert data["steps"][0]["tool"] == "search_documents"
    assert data["steps"][0]["source_count"] == 1
    assert data["sources"] == ["20095201"]
    assert data["parameters"] == [
        {"label": "Контрагент", "value": "ООО Эпсилон"},
        {"label": "Период", "value": "за ноябрь 2026"},
    ]
    assert "BY02BPSB30121962750139330011" not in response.text
    assert workflow_id == data["workflow_id"]


def test_explain_last_action_prefers_explicit_tool_result_events():
    session_id = _seed_session()
    workflow_id = f"wf_{uuid4().hex}"
    request_id = f"req_{uuid4().hex}"
    store = app.state.store
    store.create_workflow(
        workflow_id=workflow_id,
        session_id=session_id,
        intent="search_transaction",
        status="completed",
    )
    store.update_workflow(
        workflow_id,
        executed_tool_refs=["call-search-2"],
        result_refs=["20095200", "20095201"],
        status="completed",
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=session_id,
        event_type="USER_MESSAGE_RECEIVED",
        actor="user",
        outcome="accepted",
        metadata={"message_length": 20},
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=session_id,
        workflow_id=workflow_id,
        event_type="TOOL_CALL_STARTED",
        actor="backend",
        resource_id="call-search-2",
        outcome="started",
        metadata={"tool_name": "search_documents", "step": 1},
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=session_id,
        workflow_id=workflow_id,
        event_type="TOOL_CALL_SUCCEEDED",
        actor="backend",
        resource_id="call-search-2",
        outcome="success",
        metadata={"tool_name": "search_documents", "source_count": 2, "step": 1},
    )
    store.append_audit_event(
        request_id=request_id,
        session_id=session_id,
        workflow_id=workflow_id,
        event_type="AGENT_RESPONSE_CREATED",
        actor="agent",
        outcome="completed",
        metadata={"intent": "search_transaction", "status": "completed"},
    )

    response = client.get(
        f"/api/v1/activity/explain?session_id={session_id}"
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data["steps"]) == 1
    assert data["steps"][0]["result"] == "Получено источников: 2"
    assert data["source_count"] == 2


def test_explain_last_action_prefers_newer_what_if_scenario_over_previous_chat_action():
    import time

    session_id = _seed_session()
    workflow_id = f"wf_{uuid4().hex}"
    previous_request = f"req_{uuid4().hex}"
    store = app.state.store
    store.create_workflow(
        workflow_id=workflow_id,
        session_id=session_id,
        intent="search_transaction",
        status="completed",
    )
    store.update_workflow(workflow_id, result_refs=["20095201"], status="completed")
    store.append_audit_event(
        request_id=previous_request,
        session_id=session_id,
        event_type="USER_MESSAGE_RECEIVED",
        actor="user",
        outcome="accepted",
        metadata={"message_length": 24},
    )
    store.append_audit_event(
        request_id=previous_request,
        session_id=session_id,
        workflow_id=workflow_id,
        event_type="AGENT_RESPONSE_CREATED",
        actor="agent",
        outcome="completed",
        metadata={"intent": "search_transaction", "status": "completed"},
    )

    time.sleep(0.01)
    scenario_request = f"req_{uuid4().hex}"
    store.append_audit_event(
        request_id=scenario_request,
        session_id=session_id,
        event_type="WHAT_IF_SCENARIO_CALCULATED",
        actor="user",
        outcome="success",
        metadata={
            "scenario_type": "single_additional_expense",
            "additional_expense": "20000.00",
            "currency": "BYN",
            "balance_before": "36750.00",
            "balance_after_scenario": "16750.00",
            "reserve_amount": "5000.00",
            "reserve_status": "at_or_above_reserve",
            "data_source": "Хакатон.rar",
            "banking_state_changed": False,
        },
    )

    response = client.get(
        f"/api/v1/activity/explain?session_id={session_id}"
    )

    assert response.status_code == 200
    body = response.json()
    data = body["data"]
    assert data["intent"] == "what_if_simulation"
    assert data["intent_label"] == "Моделирование What-if сценария"
    assert data["request_id"] == scenario_request
    assert data["data_source"] == "Хакатон.rar"
    assert {"label": "Дополнительная трата", "value": "20000.00 BYN"} in data["parameters"]
    assert "16750.00 BYN" in body["assistant_message"]
    assert "не изменялись" in data["safety_note"]


def test_explain_last_action_returns_clear_message_when_session_has_no_actions():
    session_id = _seed_session()

    response = client.get(
        f"/api/v1/activity/explain?session_id={session_id}"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["data"]["available"] is False
    assert "нет завершённого действия" in body["assistant_message"]


def test_explain_last_action_hides_sessions_owned_by_another_client():
    session_id = _seed_session("2000000020")

    response = client.get(
        f"/api/v1/activity/explain?session_id={session_id}"
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
