from __future__ import annotations

import asyncio

import httpx
import pytest

from app.banking.http_adapter import BankingApiError, BankingMockHttpAdapter

CLIENT_ID = "2000000020"
PAYER_IBAN = "BY02BPSB30121962750139330010"
CP_IBAN = "BY96BPSB30121962750139390000"


def run(coro):
    return asyncio.run(coro)


def make_adapter(handler):
    client = httpx.AsyncClient(
        base_url="https://mock.bank.test",
        transport=httpx.MockTransport(handler),
    )
    adapter = BankingMockHttpAdapter(
        base_url="https://mock.bank.test",
        access_token="synthetic-test-token",
        client=client,
    )
    return adapter, client


def profile_payload():
    return {
        "Id": 2000000020,
        "name": "Synthetic client",
        "accounts": [PAYER_IBAN],
    }


def test_private_payment_resolution_returns_verified_details_for_backend_only():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == f"/api/v1/clients/{CLIENT_ID}":
            return httpx.Response(200, json=profile_payload())
        if request.url.path.endswith("/counterparties"):
            assert request.url.params["name"] == "ООО АСТРА"
            return httpx.Response(200, json={"counterparties": [{
                "counterparty_id": "CP-007",
                "name": "ООО АСТРА",
                "unp": "200000107",
                "account": CP_IBAN,
                "bank": "Synthetic Bank",
                "bic": "BPSBBY2X",
            }]})
        raise AssertionError(request.url.path)

    adapter, client = make_adapter(handler)
    result = run(adapter.resolve_payment_details(
        CLIENT_ID,
        payer_account_reference="0010",
        counterparty_name="ООО АСТРА",
    ))

    assert result["payer_account"] == PAYER_IBAN
    assert result["payer_account_masked"] == "BY**...0010"
    assert result["counterparty"]["account"] == CP_IBAN
    assert result["counterparty"]["account_masked"] == "BY**...0000"
    assert result["counterparty"]["unp"] == "200000107"
    assert len(seen) == 2
    run(client.aclose())


def test_private_payment_resolution_rejects_unowned_payer_before_counterparty_lookup():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=profile_payload())

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.resolve_payment_details(
            CLIENT_ID,
            payer_account_reference="9999",
            counterparty_name="ООО АСТРА",
        ))

    assert exc.value.code == "ACCOUNT_SCOPE_MISMATCH"
    assert len(calls) == 1
    run(client.aclose())


def test_private_payment_resolution_rejects_incomplete_counterparty():
    def handler(request):
        if request.url.path == f"/api/v1/clients/{CLIENT_ID}":
            return httpx.Response(200, json=profile_payload())
        return httpx.Response(200, json={"counterparties": [{
            "counterparty_id": "CP-007",
            "name": "ООО АСТРА",
            "unp": "200000107",
            "account": CP_IBAN,
            "bank": "Synthetic Bank",
            "bic": "INVALID",
        }]})

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.resolve_payment_details(
            CLIENT_ID,
            payer_account_reference=PAYER_IBAN,
            counterparty_name="ООО АСТРА",
        ))

    assert exc.value.code == "BANKING_INVALID_RESPONSE"
    run(client.aclose())

def test_private_payment_resolution_rejects_multiple_exact_counterparty_matches():
    def handler(request):
        if request.url.path == f"/api/v1/clients/{CLIENT_ID}":
            return httpx.Response(200, json=profile_payload())
        return httpx.Response(200, json={"counterparties": [
            {"counterparty_id": "CP-007", "name": "ООО АСТРА"},
            {"counterparty_id": "CP-008", "name": "ооо астра"},
        ]})

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.resolve_payment_details(
            CLIENT_ID,
            payer_account_reference=PAYER_IBAN,
            counterparty_name="ООО АСТРА",
        ))

    assert exc.value.code == "COUNTERPARTY_AMBIGUOUS"
    run(client.aclose())
