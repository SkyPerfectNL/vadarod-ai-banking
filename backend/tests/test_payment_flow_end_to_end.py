from __future__ import annotations

import asyncio
import json
from uuid import uuid4

from app.agent.tool_executor import ToolExecutor, UnavailableBankingAdapter
from app.main import app
from app.storage.sqlite import SQLiteStore, StoreNotFound
from vadarod_agent import AgentOrchestrator


PAYER_IBAN = "BY02BPSB30121962750139330011"
COUNTERPARTY_IBAN = "BY96BPSB30121962750139390000"
COUNTERPARTY_UNP = "200000107"
PAYER_MASKED = "BY**...0011"
COUNTERPARTY_MASKED = "BY**...0000"


class FakePaymentBankingAdapter:
    """A deterministic bank boundary; the real Backend payment service is not mocked."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.create_idempotency_keys: list[str] = []
        self.fill_attributes: list[dict] = []

    async def resolve_payment_details(
        self, client_id: str, *, payer_account_reference: str, counterparty_name: str
    ) -> dict:
        self.calls.append(("resolve", client_id, payer_account_reference, counterparty_name))
        assert payer_account_reference == "0011"
        assert counterparty_name == "ООО АСТРА"
        return {
            "payer_account": PAYER_IBAN,
            "payer_account_masked": PAYER_MASKED,
            "counterparty": {
                "counterparty_id": "CP-E2E-001",
                "name": "ООО АСТРА",
                "unp": COUNTERPARTY_UNP,
                "account": COUNTERPARTY_IBAN,
                "account_masked": COUNTERPARTY_MASKED,
                "bank": "Synthetic Test Bank",
                "bic": "BPSBBY2X",
            },
        }

    async def create_payment_draft(
        self,
        client_id: str,
        *,
        doc_type: str,
        service_type: str,
        customer_creator_id: int,
        idempotency_key: str,
    ) -> dict:
        self.calls.append(("create", client_id, doc_type, service_type, customer_creator_id))
        self.create_idempotency_keys.append(idempotency_key)
        assert doc_type == "PAYDOCBY"
        assert idempotency_key
        return {
            "id": "20095192",
            "location": f"/api/v1/clients/{client_id}/documents/20095192",
        }

    async def fill_payment_draft(
        self, client_id: str, document_id: str, *, attributes: list[dict], is_favorite=None
    ) -> dict:
        self.calls.append(("fill", client_id, document_id))
        self.fill_attributes = attributes
        values = {item["enumName"]: item["value"] for item in attributes}
        assert values["COMMON_COLUMNS_CUSTOMER_ACCOUNT"] == PAYER_IBAN
        assert values["COMMON_COLUMNS_CONTRAGENT_ACCOUNT"] == COUNTERPARTY_IBAN
        assert values["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"] == COUNTERPARTY_UNP
        assert values["COMMON_COLUMNS_AMOUNT"] == "500.00"
        assert values["PAYMENT_PURPOSE"] == "Оплата поставки"
        return {
            "id": document_id,
            "docType": "PAYDOCBY",
            "status": {"id": 17010, "name": "Черновик"},
        }


class SyncASGITestClient:
    def __init__(self, application):
        self.application = application

    def post(self, url: str, **kwargs):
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
            ) as http_client:
                return await http_client.post(url, **kwargs)

        return asyncio.run(send())


client = SyncASGITestClient(app)


def test_chat_payment_confirmation_runs_real_backend_service_and_persists_safe_draft(
    monkeypatch,
):
    # These are non-secret server-side configuration values for the test adapter.
    monkeypatch.setenv("BANKING_CUSTOMER_CREATOR_ID", "30700047")
    monkeypatch.setenv("BANKING_SERVICE_TYPE", "MOBILE_CLIENT")
    monkeypatch.setenv("BANKING_PAYMENT_TYPE", "1")
    monkeypatch.setenv("BANKING_PAYMENT_URGENCY", "21")
    monkeypatch.setenv("BANKING_CHARGES_TYPE", "1")
    monkeypatch.setenv("BANKING_COUNTERPARTY_BANK_COUNTRY_CODE", "112")
    monkeypatch.setenv("BANKING_PAYMENT_DRAFT_TTL_MINUTES", "15")

    # Keep one shared test store on app.state: other API tests use the same
    # module-level FastAPI app without running its lifespan.
    store = getattr(app.state, "store", None)
    if store is None:
        store = SQLiteStore(":memory:")
        app.state.store = store

    original_orchestrator = getattr(app.state, "orchestrator", None)
    original_executor = getattr(app.state, "tool_executor", None)
    original_resolver = getattr(app.state, "client_identity_resolver", None)

    session_id = f"sess_e2e_{uuid4().hex}"
    client_id = f"client_e2e_{uuid4().hex}"
    store.create_session(session_id, client_id)

    bank = FakePaymentBankingAdapter()
    app.state.orchestrator = AgentOrchestrator()
    app.state.tool_executor = ToolExecutor(bank, store=store)
    app.state.client_identity_resolver = (
        lambda request: request.headers.get("X-Test-Client")
    )

    def send(message: str):
        response = client.post(
            "/api/v1/chat/messages",
            json={
                "session_id": session_id,
                "client_id": client_id,
                "message": message,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()

    try:
        assert send("Переведи денег")["status"] == "needs_clarification"
        assert send("500 BYN")["status"] == "needs_clarification"
        assert send("ООО АСТРА")["status"] == "needs_clarification"
        assert send(PAYER_IBAN)["status"] == "needs_clarification"
        review = send("Оплата поставки")
        assert review["status"] == "awaiting_confirmation"
        assert review["required_fields"] == ["payment_confirmation"]

        # No bank write may happen before the user's explicit approval.
        assert bank.calls == []
        assert bank.create_idempotency_keys == []
        assert store.list_audit_events(session_id=session_id)
        try:
            store.get_payment_draft("20095192")
        except StoreNotFound:
            pass
        else:
            raise AssertionError("A local payment draft was created before approval")

        created = send("да")
        assert created["status"] == "awaiting_confirmation"
        assert created["data"]["type"] == "payment_draft"
        payment = created["data"]["payment"]
        assert payment["id"] == "20095192"
        assert payment["payment_status"] == "pending_confirmation"
        assert payment["submitted"] is False
        assert created["workflow_id"]

        # This is the real ToolExecutor -> PaymentDraftPreparationService -> SQLite path.
        assert [call[0] for call in bank.calls] == ["resolve", "create", "fill"]
        assert len(bank.create_idempotency_keys) == 1
        assert bank.create_idempotency_keys[0]
        assert store.get_payment_draft("20095192").status == "pending_confirmation"

        saved_session = store.get_session(session_id)
        saved_context = saved_session["context"]
        assert saved_context["collected_slots"]["account"] == "0011"
        assert PAYER_IBAN not in json.dumps(saved_context, ensure_ascii=False)

        saved_draft = store.get_payment_draft("20095192")
        assert saved_draft.payer_account_id == PAYER_MASKED
        assert saved_draft.payer_account_masked == PAYER_MASKED
        assert saved_draft.counterparty_account_masked == COUNTERPARTY_MASKED

        audit_events = store.list_audit_events(session_id=session_id)
        event_types = {event["event_type"] for event in audit_events}
        assert {
            "PAYMENT_CONFIRMATION_REQUIRED",
            "TOOL_CALL_STARTED",
            "TOOL_EXECUTED",
            "TOOL_CALL_SUCCEEDED",
            "PAYMENT_DRAFT_CREATED",
            "PAYMENT_REVIEW_SHOWN",
        }.issubset(event_types)

        # Full bank identifiers are allowed only at the adapter boundary.
        persisted_text = json.dumps(
            {
                "session": saved_session,
                "draft": saved_draft.__dict__,
                "audit": audit_events,
                "response": created,
            },
            ensure_ascii=False,
            default=str,
        )
        for secret in (PAYER_IBAN, COUNTERPARTY_IBAN, COUNTERPARTY_UNP):
            assert secret not in persisted_text
        assert payment["submitted"] is False
        assert "подписание и отправка не выполнялись" in created["assistant_message"].lower()
    finally:
        if original_orchestrator is not None:
            app.state.orchestrator = original_orchestrator
        else:
            app.state.orchestrator = AgentOrchestrator()
        if original_executor is not None:
            app.state.tool_executor = original_executor
        else:
            app.state.tool_executor = ToolExecutor(UnavailableBankingAdapter(), store=store)
        if original_resolver is not None:
            app.state.client_identity_resolver = original_resolver
