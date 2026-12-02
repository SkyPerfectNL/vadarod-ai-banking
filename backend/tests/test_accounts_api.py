from __future__ import annotations

import asyncio

import httpx

from app.main import app


CLIENT_ID = "2000000021"
MASKED_ACCOUNT = "BY**...0011"
RAW_ACCOUNT = "BY02BPSB30121962750139330011"


class AccountsAdapter:
    def __init__(self, rows=None):
        self.rows = rows if rows is not None else [
            {
                "accountNumber": MASKED_ACCOUNT,
                "accountSuffix": "0011",
                "clientId": int(CLIENT_ID),
            }
        ]
        self.calls = []

    async def list_accounts(self, client_id: str):
        self.calls.append(client_id)
        return self.rows


def get_accounts(headers=None):
    async def send():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            return await client.get("/api/v1/accounts", headers=headers or {})

    return asyncio.run(send())


def test_accounts_endpoint_returns_only_masked_accounts_and_request_id():
    adapter = AccountsAdapter()
    app.state.banking_adapter = adapter
    app.state.client_identity_resolver = lambda request: request.headers.get("X-Test-Client")

    response = get_accounts({"X-Test-Client": CLIENT_ID})

    assert response.status_code == 200
    body = response.json()
    assert body["accounts"] == [
        {
            "accountNumber": MASKED_ACCOUNT,
            "accountSuffix": "0011",
            "clientId": int(CLIENT_ID),
        }
    ]
    assert RAW_ACCOUNT not in response.text
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert adapter.calls == [CLIENT_ID]


def test_accounts_endpoint_fails_closed_when_adapter_returns_full_iban():
    adapter = AccountsAdapter(
        [
            {
                "accountNumber": RAW_ACCOUNT,
                "accountSuffix": "0011",
                "clientId": int(CLIENT_ID),
            }
        ]
    )
    app.state.banking_adapter = adapter
    app.state.client_identity_resolver = lambda request: request.headers.get("X-Test-Client")

    response = get_accounts({"X-Test-Client": CLIENT_ID})

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "BANKING_INVALID_RESPONSE"
    assert RAW_ACCOUNT not in response.text

def test_accounts_endpoint_requires_trusted_client_identity():
    adapter = AccountsAdapter()
    app.state.banking_adapter = adapter
    app.state.client_identity_resolver = lambda request: None

    response = get_accounts()

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert adapter.calls == []
    app.state.client_identity_resolver = lambda request: request.headers.get("X-Test-Client")


def test_accounts_endpoint_rejects_foreign_client_account_even_when_masked():
    foreign_client_id = "2000000022"
    adapter = AccountsAdapter(
        [
            {
                "accountNumber": "BY**...0099",
                "accountSuffix": "0099",
                "clientId": int(foreign_client_id),
            }
        ]
    )
    app.state.banking_adapter = adapter
    app.state.client_identity_resolver = lambda request: request.headers.get("X-Test-Client")

    response = get_accounts({"X-Test-Client": CLIENT_ID})

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "BANKING_INVALID_RESPONSE"
    assert response.json()["error"]["message"]
    assert adapter.calls == [CLIENT_ID]
    assert foreign_client_id not in response.text


def test_accounts_endpoint_rejects_mismatched_mask_suffix():
    adapter = AccountsAdapter(
        [
            {
                "accountNumber": "BY**...0011",
                "accountSuffix": "0099",
                "clientId": int(CLIENT_ID),
            }
        ]
    )
    app.state.banking_adapter = adapter
    app.state.client_identity_resolver = lambda request: request.headers.get("X-Test-Client")

    response = get_accounts({"X-Test-Client": CLIENT_ID})

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "BANKING_INVALID_RESPONSE"
    assert RAW_ACCOUNT not in response.text


def test_accounts_endpoint_does_not_allow_request_to_override_authenticated_client():
    adapter = AccountsAdapter()
    app.state.banking_adapter = adapter
    app.state.client_identity_resolver = lambda request: request.headers.get("X-Test-Client")

    response = get_accounts(
        {
            "X-Test-Client": CLIENT_ID,
            "X-Client-Id": "2000000022",
        }
    )

    assert response.status_code == 200
    assert adapter.calls == [CLIENT_ID]
    assert response.json()["accounts"][0]["clientId"] == int(CLIENT_ID)
