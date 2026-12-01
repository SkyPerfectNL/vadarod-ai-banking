import re

import asyncio
import re

import httpx

from app.main import app


class SyncASGITestClient:
    """Small synchronous wrapper without Starlette's deprecated httpx TestClient."""

    def __init__(self, application):
        self.application = application

    def request(self, method, url, **kwargs):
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


client = SyncASGITestClient(app)


def test_health_returns_correlation_id():
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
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


def test_chat_reports_unconfigured_dependencies_without_claiming_success():
    response = client.post(
        "/api/v1/chat/messages",
        json={
            "session_id": "sess-demo",
            "message": "Найди последний платёж",
            "client_id": "synthetic-client",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["data"] is None
    assert "не подключены" in body["assistant_message"]
    assert body["request_id"] == response.headers["X-Request-ID"]


def test_confirmation_fails_closed_with_common_error_envelope():
    response = client.post("/api/v1/payments/demo/confirm")

    assert response.status_code == 501
    assert response.json()["error"]["code"] == "PAYMENT_CONFIRMATION_DISABLED"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]


def test_rejection_is_not_reported_as_persisted_without_store():
    response = client.post("/api/v1/payments/demo/reject")

    assert response.status_code == 501
    assert response.json()["error"]["code"] == "PAYMENT_STORE_NOT_CONFIGURED"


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
