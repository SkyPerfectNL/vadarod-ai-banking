import asyncio
from uuid import uuid4

from app.agent.tool_executor import ToolExecutor, UnavailableBankingAdapter
from app.main import app
from vadarod_agent.models import AgentIntent, ToolCall, ToolName


class FakeBankingAdapter:
    async def search_documents(self, client_id, filters):
        return [
            {
                "id": "doc_synthetic_001",
                "date": "2026-11-28",
                "amount": "125.40",
                "currency": "BYN",
                "counterparty_name": "Синтетическое ООО Альфа",
                "purpose": "Тестовая поставка",
                "source": "synthetic_fixture",
            }
        ]

    async def list_accounts(self, client_id):
        return [
            {
                "id": "acc_synthetic_001",
                "name": "Основной счёт",
                "currency": "BYN",
                "balance": "2500.00",
                "source": "synthetic_fixture",
            }
        ]


class SyncASGITestClient:
    def __init__(self, application):
        self.application = application

    def post(self, url, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        payload = kwargs.get("json") or {}
        if payload.get("client_id"):
            headers.setdefault("X-Test-Client", payload["client_id"])
        kwargs["headers"] = headers

        async def send():
            import httpx

            transport = httpx.ASGITransport(app=self.application)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                return await client.post(url, **kwargs)

        return asyncio.run(send())


app.state.client_identity_resolver = lambda request: request.headers.get('X-Test-Client')
client = SyncASGITestClient(app)


def test_executor_requires_persisted_backend_context_for_payment_draft():
    call = ToolCall(
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        arguments={
            "client_id": "client-1",
            "validated_payment": {"amount": "1.00"},
        },
    )
    result = asyncio.run(
        ToolExecutor(FakeBankingAdapter()).execute(
            call,
            intent=AgentIntent.PREPARE_REPEAT_PAYMENT,
            client_id="client-1",
        )
    )
    assert result.success is False
    assert result.error.code == "PAYMENT_DRAFT_CONTEXT_REQUIRED"

def test_executor_binds_tool_to_session_client():
    call = ToolCall(
        tool_name=ToolName.SEARCH_DOCUMENTS,
        arguments={"client_id": "other-client", "filters": {"latest_only": True}},
    )
    result = asyncio.run(
        ToolExecutor(FakeBankingAdapter()).execute(
            call,
            intent=AgentIntent.SEARCH_TRANSACTION,
            client_id="session-client",
        )
    )
    assert result.success is False
    assert result.error.code == "CLIENT_SCOPE_MISMATCH"


def test_executor_fails_closed_when_banking_api_is_unconfigured():
    call = ToolCall(
        tool_name=ToolName.SEARCH_DOCUMENTS,
        arguments={"client_id": "client-1", "filters": {"latest_only": True}},
    )
    result = asyncio.run(
        ToolExecutor(UnavailableBankingAdapter()).execute(
            call,
            intent=AgentIntent.SEARCH_TRANSACTION,
            client_id="client-1",
        )
    )
    assert result.success is False
    assert result.error.code == "BANKING_API_NOT_CONFIGURED"


def test_chat_runs_orchestrator_and_executor_and_persists_context(monkeypatch):
    app.state.tool_executor = ToolExecutor(FakeBankingAdapter())
    session_id = f"sess_{uuid4().hex}"
    client_id = f"client_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)

    response = client.post(
        "/api/v1/chat/messages",
        json={
            "session_id": session_id,
            "message": "Покажи последний платёж",
            "client_id": client_id,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["data"]["type"] == "transaction"
    assert body["data"]["transaction"]["id"] == "doc_synthetic_001"
    assert body["request_id"] == response.headers["X-Request-ID"]

    saved = app.state.store.get_session(session_id)
    assert saved["context"]["active_intent"] == "search_transaction"
    events = app.state.store.list_audit_events(session_id=session_id)
    event_types = {event["event_type"] for event in events}
    assert {
        "INTENT_DETECTED",
        "TOOL_CALL_STARTED",
        "TOOL_CALL_SUCCEEDED",
        "TOOL_EXECUTED",
        "TRANSACTION_FOUND",
    }.issubset(event_types)
    serialized_events = str(events)
    assert "Покажи последний платёж" not in serialized_events


def test_chat_persists_clarification_context_between_messages(monkeypatch):
    app.state.tool_executor = ToolExecutor(FakeBankingAdapter())
    session_id = f"sess_{uuid4().hex}"
    client_id = f"client_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)

    first = client.post(
        "/api/v1/chat/messages",
        json={
            "session_id": session_id,
            "message": "Покажи операции",
            "client_id": client_id,
        },
    )
    assert first.status_code == 200
    assert first.json()["status"] == "needs_clarification"
    assert first.json()["required_fields"] == ["period"]
    workflow_id = first.json()["workflow_id"]
    assert workflow_id
    saved_after_first = app.state.store.get_session(session_id)
    assert saved_after_first["context"]["workflow_id"] == workflow_id
    first_workflow = app.state.store.get_workflow(workflow_id)
    assert first_workflow.session_id == session_id
    assert first_workflow.status == "needs_clarification"
    first_events = app.state.store.list_audit_events(session_id=session_id)
    assert any(event["event_type"] == "CLARIFICATION_REQUESTED" for event in first_events)

    second = client.post(
        "/api/v1/chat/messages",
        json={
            "session_id": session_id,
            "message": "за ноябрь",
            "client_id": client_id,
        },
    )
    assert second.status_code == 200
    assert second.json()["status"] == "completed"
    assert second.json()["data"]["type"] == "transaction"
    assert second.json()["workflow_id"] == workflow_id
    saved_after_second = app.state.store.get_session(session_id)
    assert saved_after_second["context"]["workflow_id"] == workflow_id
    resumed_workflow = app.state.store.get_workflow(workflow_id)
    assert resumed_workflow.session_id == session_id
    assert resumed_workflow.status == "completed"


def test_chat_does_not_claim_success_when_banking_adapter_is_unconfigured(monkeypatch):
    app.state.tool_executor = ToolExecutor(UnavailableBankingAdapter())
    session_id = f"sess_{uuid4().hex}"
    client_id = f"client_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)
    response = client.post(
        "/api/v1/chat/messages",
        json={
            "session_id": session_id,
            "message": "Покажи последний платёж",
            "client_id": client_id,
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["data"] is None
    assert "не настроен" in response.json()["assistant_message"]
    events = app.state.store.list_audit_events(session_id=session_id)
    assert any(event["event_type"] == "TOOL_CALL_STARTED" for event in events)
    assert any(event["event_type"] == "TOOL_CALL_FAILED" for event in events)
