import asyncio
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx

from app.banking.demo_adapter import DemoBankingAdapter
from app.main import app


CLIENT_ID = "2000000021"


class SyncASGITestClient:
    """Small synchronous wrapper without Starlette's deprecated httpx TestClient."""

    def __init__(self, application):
        self.application = application

    def request(self, method, url, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        payload = kwargs.get("json") or {}
        if payload.get("client_id"):
            headers.setdefault("X-Test-Client", payload["client_id"])
        kwargs["headers"] = headers

        async def send():
            transport = httpx.ASGITransport(app=self.application)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.request(method, url, **kwargs)

        return asyncio.run(send())

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)


app.state.client_identity_resolver = lambda request: request.headers.get('X-Test-Client')
client = SyncASGITestClient(app)


def future_timestamp() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()


def seed_reviewable_draft():
    store = app.state.store
    suffix = uuid4().hex
    session_id = f"sess_{suffix}"
    client_id = f"client_{suffix}"
    payment_id = f"pay_{suffix}"
    store.create_session(session_id, client_id)
    draft = store.create_payment_draft(
        payment_id=payment_id,
        session_id=session_id,
        client_id=client_id,
        payer_account_id=f"acc_{suffix}",
        payer_account_masked="BY**...1234",
        counterparty_id=f"cp_{suffix}",
        counterparty_name="Synthetic supplier",
        counterparty_account_masked="BY**...9999",
        amount="125.40",
        currency="BYN",
        purpose="Invoice 42",
        expires_at=future_timestamp(),
    )
    reviewed = store.mark_pending_confirmation(payment_id)
    return draft, reviewed


def test_health_returns_correlation_id():
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["persistence"] == "sqlite"
    assert response.headers["X-Request-ID"] == response.json()["request_id"]
    assert re.fullmatch(r"req_[0-9a-f]{32}", response.json()["request_id"])


def test_valid_request_id_is_preserved():
    response = client.get(
        "/api/v1/health",
        headers={"X-Request-ID": "demo-request:123"},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "demo-request:123"
    assert response.json()["request_id"] == "demo-request:123"


def test_invalid_request_id_is_replaced():
    response = client.get(
        "/api/v1/health",
        headers={"X-Request-ID": "invalid request id"},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] != "invalid request id"
    assert re.fullmatch(r"req_[0-9a-f]{32}", response.headers["X-Request-ID"])


def test_session_endpoint_creates_session_and_audit_event():
    response = client.post(
        "/api/v1/chat/sessions",
        json={"client_id": "synthetic-client"},
    )

    assert response.status_code == 201
    body = response.json()
    session = app.state.store.get_session(body["session_id"])
    assert session["client_id"] == "synthetic-client"
    assert body["request_id"] == response.headers["X-Request-ID"]

    events = app.state.store.list_audit_events(session_id=body["session_id"])
    assert any(event["event_type"] == "SESSION_CREATED" for event in events)


def test_chat_reports_unconfigured_dependencies_and_persists_safe_audit_event():
    session_id = f"sess_{uuid4().hex}"
    app.state.store.create_session(session_id, "synthetic-client")
    response = client.post(
        "/api/v1/chat/messages",
        json={
            "session_id": session_id,
            "message": "Найди последний платёж",
            "client_id": "synthetic-client",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["data"] is None
    assert "не подключён" in body["assistant_message"]
    assert body["request_id"] == response.headers["X-Request-ID"]

    events = app.state.store.list_audit_events(session_id=body["session_id"])
    message_event = next(event for event in events if event["event_type"] == "USER_MESSAGE_RECEIVED")
    assert message_event["metadata"]["message_length"] > 0
    assert "message" not in message_event["metadata"]


def test_chat_rejects_session_owned_by_another_client():
    session_id = f"sess_{uuid4().hex}"
    app.state.store.create_session(session_id, "client_owner")

    response = client.post(
        "/api/v1/chat/messages",
        json={
            "session_id": session_id,
            "message": "Найди платёж",
            "client_id": "different_client",
        },
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_activity_endpoint_returns_structured_events():
    session_id = f"sess_{uuid4().hex}"
    app.state.store.create_session(session_id, "client_1")
    app.state.store.append_audit_event(
        request_id="req_test",
        session_id=session_id,
        event_type="TEST_EVENT",
        actor="test",
        outcome="success",
    )

    response = client.get(f"/api/v1/activity?session_id={session_id}", headers={"X-Test-Client": "client_1"})

    assert response.status_code == 200
    assert any(event["event_type"] == "TEST_EVENT" for event in response.json()["events"])


def test_payment_detail_returns_masked_review_fields():
    draft, _ = seed_reviewable_draft()

    response = client.get(f"/api/v1/payments/{draft.payment_id}", headers={"X-Test-Client": draft.client_id})

    assert response.status_code == 200
    payment = response.json()["payment"]
    assert payment["status"] == "pending_confirmation"
    assert payment["payer_account_masked"] == "BY**...1234"
    assert payment["counterparty_account_masked"] == "BY**...9999"
    assert "account_number" not in payment


def test_missing_payment_returns_common_not_found_error():
    response = client.get(f"/api/v1/payments/pay_missing_{uuid4().hex}", headers={"X-Test-Client": "synthetic-client"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_confirmation_fails_closed_with_common_error_envelope():
    response = client.post(f"/api/v1/payments/pay_missing_{uuid4().hex}/confirm")

    assert response.status_code == 501
    assert response.json()["error"]["code"] == "PAYMENT_CONFIRMATION_DISABLED"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]


def test_rejection_is_persisted_and_does_not_submit():
    draft, _ = seed_reviewable_draft()

    response = client.post(
        f"/api/v1/payments/{draft.payment_id}/reject",
        json={"reason": "user_rejected"},
        headers={"X-Test-Client": draft.client_id},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["audit_event_id"]
    saved = app.state.store.get_payment_draft(draft.payment_id)
    assert saved.status == "rejected"
    assert saved.submission_started_at is None


def test_rejection_of_unknown_payment_returns_404():
    response = client.post(f"/api/v1/payments/pay_missing_{uuid4().hex}/reject", headers={"X-Test-Client": "synthetic-client"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_validation_error_uses_common_envelope_without_echoing_input():
    response = client.post(
        "/api/v1/chat/messages",
        json={
            "session_id": "",
            "message": "sensitive-value-must-not-be-echoed",
            "client_id": "synthetic-client",
        },
    )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    assert "sensitive-value-must-not-be-echoed" not in response.text


def test_create_reviewable_payment_draft_from_executed_document_and_reject():
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter(CLIENT_ID)
    session_id = f"sess_{uuid4().hex}"
    app.state.store.create_session(session_id, CLIENT_ID)
    try:
        created = client.post(
            "/api/v1/payments/drafts/from-document",
            json={"session_id": session_id, "source_document_id": "20095200"},
            headers={"X-Test-Client": CLIENT_ID},
        )
        assert created.status_code == 201
        payment = created.json()["payment"]
        assert payment["status"] == "pending_confirmation"
        assert payment["amount"] == "5600.00"
        assert payment["currency"] == "BYN"
        assert payment["counterparty_name"] == "ООО Эпсилон"
        assert payment["payer_account_masked"] == "BY**...0011"
        assert payment["counterparty_account_masked"].startswith("BY**...")
        assert payment["review_fingerprint"].startswith("sha256:")
        assert payment["source_document_id"] == "20095200"

        rejected = client.post(
            f"/api/v1/payments/{payment['id']}/reject",
            json={"reason": "user_rejected"},
            headers={"X-Test-Client": CLIENT_ID},
        )
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "rejected"
        assert app.state.store.get_payment_draft(payment["id"]).status == "rejected"
        events = app.state.store.list_audit_events(session_id=session_id)
        event_types = {event["event_type"] for event in events}
        assert "PAYMENT_DRAFT_CREATED" in event_types
        assert "PAYMENT_REVIEW_SHOWN" in event_types
        assert "PAYMENT_REJECTED" in event_types
    finally:
        app.state.banking_adapter = original_adapter


def test_payment_draft_rejects_account_different_from_source_document():
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter(CLIENT_ID)
    session_id = f"sess_{uuid4().hex}"
    app.state.store.create_session(session_id, CLIENT_ID)
    try:
        response = client.post(
            "/api/v1/payments/drafts/from-document",
            json={"session_id": session_id, "source_document_id": "20095200", "account_suffix": "9999"},
            headers={"X-Test-Client": CLIENT_ID},
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "SOURCE_ACCOUNT_MISMATCH"
    finally:
        app.state.banking_adapter = original_adapter


def test_payment_draft_rejects_foreign_session():
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter(CLIENT_ID)
    foreign_session = f"sess_{uuid4().hex}"
    app.state.store.create_session(foreign_session, "2000000020")
    try:
        response = client.post(
            "/api/v1/payments/drafts/from-document",
            json={"session_id": foreign_session, "source_document_id": "20095200"},
            headers={"X-Test-Client": CLIENT_ID},
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
    finally:
        app.state.banking_adapter = original_adapter


def test_historical_run_rate_forecast_returns_numeric_traceable_projection(monkeypatch):
    # The archive fixture is a fixed historical snapshot; freeze the API clock so
    # the rolling 30-day query remains deterministic as calendar time advances.
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 2, tzinfo=timezone.utc)

    monkeypatch.setattr("app.main.datetime", FrozenDateTime)
    original_adapter = app.state.banking_adapter
    app.state.banking_adapter = DemoBankingAdapter(CLIENT_ID)
    session_id = f"sess_{uuid4().hex}"
    app.state.store.create_session(session_id, CLIENT_ID)
    try:
        response = client.post(
            "/api/v1/forecasts/historical-run-rate",
            json={"session_id": session_id, "horizon_days": 7, "account_suffix": "0011"},
            headers={"X-Test-Client": CLIENT_ID},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["type"] == "historical_run_rate_forecast"
        assert body["balance"] == "36750.00"
        assert body["historical_outflow"] == "11360.75"
        assert body["projected_outflow"] == "2650.84"
        assert body["projected_balance"] == "34099.16"
        assert body["document_count"] == 4
        assert set(body["source_document_ids"]) == {"20095198", "20095199", "20095200", "20095201"}
        assert body["banking_state_changed"] is False
        events = app.state.store.list_audit_events(session_id=session_id)
        assert any(event["event_type"] == "HISTORICAL_RUN_RATE_FORECAST_CALCULATED" for event in events)
    finally:
        app.state.banking_adapter = original_adapter
