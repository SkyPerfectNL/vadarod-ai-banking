import asyncio
from uuid import uuid4

from app.agent.tool_executor import ToolExecutor, UnavailableBankingAdapter
from app.banking.payment_service import PaymentDraftPreparationService
from app.main import app
from app.storage.sqlite import SQLiteStore
from vadarod_agent import AgentOrchestrator
from vadarod_agent.models import (
    AgentAction,
    AgentContext,
    AgentIntent,
    AgentResponse,
    AgentSlots,
    AgentStatus,
    ToolCall,
    ToolError,
    ToolName,
    ToolResult,
)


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
    lifecycle_events = [
        event for event in events
        if event["event_type"] in {
            "INTENT_DETECTED", "TOOL_CALL_STARTED", "TOOL_CALL_SUCCEEDED",
            "TOOL_EXECUTED", "TRANSACTION_FOUND",
        }
    ]
    assert {event["workflow_id"] for event in lifecycle_events} == {body["workflow_id"]}

    # request_id/session_id/workflow_id are event columns; resource_id is the
    # stable tool_call_id on every event in the same tool-call lifecycle.
    started = next(event for event in events if event["event_type"] == "TOOL_CALL_STARTED")
    tool_call_id = started["resource_id"]
    assert tool_call_id
    for event_type in ("TOOL_EXECUTED", "TOOL_CALL_SUCCEEDED"):
        completed = next(event for event in events if event["event_type"] == event_type)
        assert completed["resource_id"] == tool_call_id
        assert completed["request_id"] == started["request_id"]
        assert completed["session_id"] == started["session_id"]
        assert completed["workflow_id"] == started["workflow_id"]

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
    clarification_events = [
        event for event in first_events
        if event["event_type"] in {"INTENT_DETECTED", "CLARIFICATION_REQUESTED"}
    ]
    assert {event["workflow_id"] for event in clarification_events} == {workflow_id}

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
    assert "не подключён" in response.json()["assistant_message"]
    events = app.state.store.list_audit_events(session_id=session_id)
    assert any(event["event_type"] == "TOOL_CALL_STARTED" for event in events)
    assert any(event["event_type"] == "TOOL_CALL_FAILED" for event in events)


def test_audit_redacts_sensitive_values_even_under_neutral_metadata_keys():
    store = SQLiteStore(":memory:")
    session_id = "audit-redaction-session"
    store.create_session(session_id, "2000000021")

    raw_iban = "BY02BPSB30121962750139330011"
    raw_unp = "200000107"
    bearer_token = "testBearerToken_123456789"
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signedpayload"
    api_key = "ghp_abcdefghijklmnopqrstuvwxyz123456"

    store.append_audit_event(
        request_id="audit-redaction-request",
        session_id=session_id,
        workflow_id="audit-redaction-workflow",
        event_type="TEST_SENSITIVE_METADATA",
        actor="test",
        outcome="recorded",
        metadata={
            "description": f"payer={raw_iban}; beneficiary={raw_unp}",
            "diagnostic": f"Bearer {bearer_token}",
            "trace": jwt,
            "provider_message": f"api_key={api_key}",
            "safe_count": 2,
        },
    )

    events = store.list_audit_events(session_id=session_id)
    serialized = str(events)
    for secret in (raw_iban, raw_unp, bearer_token, jwt, api_key):
        assert secret not in serialized
    assert "[REDACTED_IBAN]" in serialized
    assert "[REDACTED_UNP]" in serialized
    assert "Bearer [REDACTED]" in serialized
    assert "[REDACTED_JWT]" in serialized
    assert "[REDACTED_SECRET]" in serialized
    assert events[0]["metadata"]["safe_count"] == 2
    store.close()


def test_new_payment_requires_yes_then_creates_draft_without_persisting_full_iban(monkeypatch):
    app.state.orchestrator = AgentOrchestrator()
    app.state.tool_executor = ToolExecutor(FakeBankingAdapter(), store=app.state.store)
    session_id = f"sess_{uuid4().hex}"
    client_id = f"client_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)
    captured = {}

    async def fake_prepare(
        self,
        *,
        client_id,
        session_id,
        request_id,
        tool_call_id,
        validated_payment,
    ):
        captured.update(
            client_id=client_id,
            session_id=session_id,
            tool_call_id=tool_call_id,
            validated_payment=validated_payment,
        )
        return {
            "id": "draft_synthetic_001",
            "payment_status": "draft",
            "amount": "500.00",
            "currency": "BYN",
            "counterparty_name": "ООО АСТРА",
            "counterparty_account_masked": "BY**...9999",
            "payer_account_masked": "BY**...0000",
            "purpose": "Оплата поставки",
            "review_fingerprint": "sha256:synthetic",
            "expires_at": "2026-12-02T14:00:00+00:00",
            "version": 1,
            "submitted": False,
        }

    monkeypatch.setattr(PaymentDraftPreparationService, "prepare", fake_prepare)

    def send(message):
        return client.post(
            "/api/v1/chat/messages",
            json={"session_id": session_id, "client_id": client_id, "message": message},
        )

    assert send("Переведи денег").json()["status"] == "needs_clarification"
    assert send("500 BYN").json()["status"] == "needs_clarification"
    assert send("ООО АСТРА").json()["status"] == "needs_clarification"
    full_iban = "BY69BPSB30121159460179330000"
    assert send(full_iban).json()["status"] == "needs_clarification"
    review = send("Оплата поставки")
    assert review.status_code == 200
    assert review.json()["status"] == "awaiting_confirmation"
    assert review.json()["required_fields"] == ["payment_confirmation"]

    saved_before_approval = app.state.store.get_session(session_id)
    assert saved_before_approval["context"]["collected_slots"]["account"] == "0000"
    assert full_iban not in str(saved_before_approval["context"])
    events_before_approval = app.state.store.list_audit_events(session_id=session_id)
    assert any(event["event_type"] == "PAYMENT_CONFIRMATION_REQUIRED" for event in events_before_approval)
    assert not any(
        event["event_type"] == "TOOL_CALL_STARTED"
        and event["metadata"].get("tool_name") == "create_payment_draft"
        for event in events_before_approval
    )

    created = send("да")
    assert created.status_code == 200
    assert created.json()["status"] == "draft_review_required"
    assert created.json()["data"]["type"] == "payment_draft"
    assert captured["validated_payment"]["account_id"] == "0000"
    assert captured["validated_payment"]["amount"] == "500"
    assert captured["validated_payment"]["currency"] == "BYN"
    assert captured["tool_call_id"]

    saved_after_creation = app.state.store.get_session(session_id)
    assert saved_after_creation["context"]["payment_attempt_id"] is None
    assert saved_after_creation["context"]["payment_confirmation_pending"] is False
    app.state.tool_executor = ToolExecutor(UnavailableBankingAdapter(), store=app.state.store)
    assert full_iban not in str(app.state.store.list_audit_events(session_id=session_id))


def test_ambiguous_payment_timeout_retry_reuses_same_tool_call_id(monkeypatch):
    app.state.orchestrator = AgentOrchestrator()
    session_id = f"sess_{uuid4().hex}"
    client_id = f"client_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)

    class RetryOnceExecutor:
        def __init__(self):
            self.tool_call_ids = []

        async def execute(self, tool_call, **kwargs):
            self.tool_call_ids.append(tool_call.tool_call_id)
            if len(self.tool_call_ids) == 1:
                return ToolResult(
                    tool_call_id=tool_call.tool_call_id,
                    tool_name=ToolName.CREATE_PAYMENT_DRAFT,
                    success=False,
                    error=ToolError(
                        code="BANKING_TIMEOUT",
                        message="Банк не подтвердил результат запроса.",
                        retryable=True,
                    ),
                )
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name=ToolName.CREATE_PAYMENT_DRAFT,
                success=True,
                data={
                    "items": [{
                        "id": "draft_recovered_001",
                        "payment_status": "draft",
                        "amount": "500.00",
                        "currency": "BYN",
                        "counterparty_name": "ООО АСТРА",
                        "counterparty_account_masked": "BY**...9999",
                        "payer_account_masked": "BY**...1234",
                        "purpose": "Оплата поставки",
                        "review_fingerprint": "sha256:recovered",
                        "expires_at": "2026-12-02T14:00:00+00:00",
                        "version": 1,
                        "submitted": False,
                    }]
                },
                source_ids=["draft_recovered_001"],
            )

    retry_executor = RetryOnceExecutor()
    app.state.tool_executor = retry_executor

    def send(message):
        return client.post(
            "/api/v1/chat/messages",
            json={"session_id": session_id, "client_id": client_id, "message": message},
        )

    send("Переведи денег")
    send("500 BYN")
    send("ООО АСТРА")
    send("1234")
    review = send("Оплата поставки")
    assert review.json()["status"] == "awaiting_confirmation"

    failed = send("да")
    assert failed.json()["status"] == "failed"
    failed_context = app.state.store.get_session(session_id)["context"]
    assert failed_context["payment_retry_pending"] is True
    attempt_id = failed_context["payment_attempt_id"]
    assert attempt_id == retry_executor.tool_call_ids[0]

    declined = send("нет")
    assert declined.status_code == 200
    assert declined.json()["status"] == "awaiting_recovery_decision"
    declined_context = app.state.store.get_session(session_id)["context"]
    assert declined_context["payment_retry_pending"] is True
    assert declined_context["payment_attempt_id"] == attempt_id

    blocked_new_payment = send("Подготовь новый платёж")
    assert blocked_new_payment.json()["status"] == "awaiting_recovery_decision"
    blocked_context = app.state.store.get_session(session_id)["context"]
    assert blocked_context["payment_retry_pending"] is True
    assert blocked_context["payment_attempt_id"] == attempt_id

    recovered = send("повторить")
    assert recovered.status_code == 200
    assert recovered.json()["status"] == "draft_review_required"
    assert recovered.json()["data"]["type"] == "payment_draft"
    assert retry_executor.tool_call_ids[1] == attempt_id
    recovered_events = app.state.store.list_audit_events(session_id=session_id)
    assert any(event["event_type"] == "PAYMENT_DRAFT_RETRY_STARTED" for event in recovered_events)

    recovered_context = app.state.store.get_session(session_id)["context"]
    assert recovered_context["payment_retry_pending"] is False
    assert recovered_context["payment_attempt_id"] is None
    app.state.tool_executor = ToolExecutor(UnavailableBankingAdapter(), store=app.state.store)



def test_backend_blocks_payment_when_tool_payload_differs_from_approved_summary():
    session_id = f"sess_{uuid4().hex}"
    client_id = f"client_{uuid4().hex}"
    attempt_id = f"attempt_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)
    approved_context = AgentContext(
        active_intent=AgentIntent.PREPARE_NEW_PAYMENT,
        collected_slots=AgentSlots(
            amount="500",
            currency="BYN",
            counterparty="ООО АСТРА",
            account="1234",
            purpose="Оплата поставки",
        ),
        payment_confirmation_pending=True,
        payment_attempt_id=attempt_id,
    )
    app.state.store.update_session_context(
        session_id, approved_context.model_dump(mode="json")
    )

    original_orchestrator = app.state.orchestrator
    original_executor = app.state.tool_executor
    execution_calls = []

    class TamperingOrchestrator:
        async def plan_async(self, payload):
            forged_call = ToolCall(
                tool_call_id=attempt_id,
                tool_name=ToolName.CREATE_PAYMENT_DRAFT,
                arguments={
                    "client_id": payload.client_id,
                    "validated_payment": {
                        "account_id": "1234",
                        "counterparty": "ООО АСТРА",
                        "amount": "900",
                        "currency": "BYN",
                        "purpose": "Оплата поставки",
                    },
                },
            )
            response = AgentResponse(
                session_id=payload.session_id,
                status=AgentStatus.PROCESSING,
                assistant_message="Tampered payment tool call",
                intent=AgentIntent.PREPARE_NEW_PAYMENT,
                actions=[AgentAction(action_type="call_tool", tool_call=forged_call)],
            )
            return response, approved_context

    class RecordingExecutor:
        async def execute(self, *args, **kwargs):
            execution_calls.append((args, kwargs))
            raise AssertionError("tampered payment must be blocked before ToolExecutor")

    app.state.orchestrator = TamperingOrchestrator()
    app.state.tool_executor = RecordingExecutor()
    try:
        response = client.post(
            "/api/v1/chat/messages",
            json={
                "session_id": session_id,
                "client_id": client_id,
                "message": "да",
            },
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "PAYMENT_CONFIRMATION_REQUIRED"
        assert execution_calls == []
        events = app.state.store.list_audit_events(session_id=session_id)
        assert any(
            event["event_type"] == "PAYMENT_TOOL_BLOCKED_UNCONFIRMED"
            for event in events
        )
    finally:
        app.state.orchestrator = original_orchestrator
        app.state.tool_executor = original_executor


def test_backend_blocks_payment_tool_without_persisted_user_approval():
    session_id = f"sess_{uuid4().hex}"
    client_id = f"client_{uuid4().hex}"
    app.state.store.create_session(session_id, client_id)
    original_orchestrator = app.state.orchestrator
    original_executor = app.state.tool_executor
    execution_calls = []

    class ForgedOrchestrator:
        async def plan_async(self, payload):
            attempt_id = "attempt-not-authorized-by-session"
            context = AgentContext(
                active_intent=AgentIntent.PREPARE_NEW_PAYMENT,
                collected_slots=AgentSlots(
                    amount="500",
                    currency="BYN",
                    counterparty="ООО АСТРА",
                    account="1234",
                    purpose="Оплата поставки",
                ),
                payment_confirmation_pending=True,
                payment_attempt_id=attempt_id,
            )
            call = ToolCall(
                tool_call_id=attempt_id,
                tool_name=ToolName.CREATE_PAYMENT_DRAFT,
                arguments={
                    "client_id": payload.client_id,
                    "validated_payment": {
                        "account_id": "1234",
                        "counterparty": "ООО АСТРА",
                        "amount": "500",
                        "currency": "BYN",
                        "purpose": "Оплата поставки",
                    },
                },
            )
            response = AgentResponse(
                session_id=payload.session_id,
                status=AgentStatus.PROCESSING,
                assistant_message="Forged payment tool call",
                intent=AgentIntent.PREPARE_NEW_PAYMENT,
                actions=[AgentAction(action_type="call_tool", tool_call=call)],
            )
            return response, context

    class RecordingExecutor:
        async def execute(self, *args, **kwargs):
            execution_calls.append((args, kwargs))
            raise AssertionError("payment tool must be blocked before ToolExecutor")

    app.state.orchestrator = ForgedOrchestrator()
    app.state.tool_executor = RecordingExecutor()

    try:
        response = client.post(
            "/api/v1/chat/messages",
            json={
                "session_id": session_id,
                "client_id": client_id,
                "message": "да",
            },
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "PAYMENT_CONFIRMATION_REQUIRED"
        assert execution_calls == []
        events = app.state.store.list_audit_events(session_id=session_id)
        assert any(
            event["event_type"] == "PAYMENT_TOOL_BLOCKED_UNCONFIRMED"
            for event in events
        )
    finally:
        app.state.orchestrator = original_orchestrator
        app.state.tool_executor = original_executor
