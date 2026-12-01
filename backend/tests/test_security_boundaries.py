import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest

from app.agent.tool_executor import ToolExecutor
from app.main import app
from app.storage.sqlite import SQLiteStore
from vadarod_agent.models import AgentIntent, ToolCall, ToolName


class LeakyAdapter:
    async def search_documents(self, client_id, filters):
        return [{
            "id": "doc-1",
            "date": "2026-12-01",
            "amount": "10.00",
            "currency": "BYN",
            "counterparty_name": "Synthetic supplier",
            "account_number": "BY123456789",
            "iban": "BY00SECRET",
            "raw_payload": {"token": "secret"},
            "unreviewed_extra": "must-not-leak",
        }]

    async def list_accounts(self, client_id):
        return [{"id": "acc-1", "name": "Main", "balance": "100.00", "iban": "secret"}]


class SyncClient:
    def request(self, method, url, **kwargs):
        async def send():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                return await client.request(method, url, **kwargs)
        return asyncio.run(send())

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)


client = SyncClient()


def test_unauthenticated_chat_session_creation_fails_closed():
    response = client.post("/api/v1/chat/sessions", json={"client_id": "victim"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"


def test_chat_uses_trusted_identity_and_never_creates_missing_session(monkeypatch):
    monkeypatch.setattr(app.state, "client_identity_resolver", lambda request: "trusted-client", raising=False)
    session_id = f"missing-{uuid4().hex}"
    response = client.post("/api/v1/chat/messages", json={
        "session_id": session_id,
        "message": "Покажи последний платёж",
        "client_id": "trusted-client",
    })
    assert response.status_code == 404
    with pytest.raises(Exception):
        app.state.store.get_session(session_id)


def test_chat_rejects_spoofed_client_id_claim(monkeypatch):
    monkeypatch.setattr(app.state, "client_identity_resolver", lambda request: "trusted-client", raising=False)
    response = client.post("/api/v1/chat/sessions", json={"client_id": "victim"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CLIENT_IDENTITY_MISMATCH"


def test_payment_detail_and_rejection_are_scoped_to_authenticated_client(monkeypatch):
    store = app.state.store
    suffix = uuid4().hex
    session_id = f"sess_{suffix}"
    payment_id = f"pay_{suffix}"
    store.create_session(session_id, "owner-client")
    store.create_payment_draft(
        payment_id=payment_id, session_id=session_id, client_id="owner-client",
        payer_account_id="internal-account", payer_account_masked="BY**1234",
        counterparty_id="cp-1", counterparty_name="Supplier",
        counterparty_account_masked="BY**9999", amount="10.00", currency="BYN",
        purpose="Invoice", expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
    )
    monkeypatch.setattr(app.state, "client_identity_resolver", lambda request: "other-client", raising=False)
    detail = client.get(f"/api/v1/payments/{payment_id}")
    reject = client.post(f"/api/v1/payments/{payment_id}/reject", json={"reason": "user_rejected"})
    assert detail.status_code == 404
    assert reject.status_code == 404
    assert store.get_payment_draft(payment_id).status == "draft"


def test_activity_is_scoped_to_authenticated_client(monkeypatch):
    store = app.state.store
    own_session = f"sess_{uuid4().hex}"
    foreign_session = f"sess_{uuid4().hex}"
    store.create_session(own_session, "trusted-client")
    store.create_session(foreign_session, "other-client")
    store.append_audit_event(request_id="req-own", session_id=own_session, event_type="OWN", actor="test", outcome="success")
    store.append_audit_event(request_id="req-foreign", session_id=foreign_session, event_type="FOREIGN", actor="test", outcome="success")
    monkeypatch.setattr(app.state, "client_identity_resolver", lambda request: "trusted-client", raising=False)
    response = client.get("/api/v1/activity")
    assert response.status_code == 200
    types = {event["event_type"] for event in response.json()["events"]}
    assert "OWN" in types
    assert "FOREIGN" not in types


def test_tool_executor_drops_unapproved_adapter_fields():
    call = ToolCall(tool_name=ToolName.SEARCH_DOCUMENTS, arguments={
        "client_id": "client-1", "filters": {"latest_only": True}
    })
    result = asyncio.run(ToolExecutor(LeakyAdapter()).execute(
        call, intent=AgentIntent.SEARCH_TRANSACTION, client_id="client-1"
    ))
    assert result.success is True
    item = result.data["items"][0]
    assert item == {
        "id": "doc-1", "date": "2026-12-01", "amount": "10.00",
        "currency": "BYN", "counterparty_name": "Synthetic supplier"
    }
    assert "account_number" not in item
    assert "iban" not in item
    assert "raw_payload" not in item
