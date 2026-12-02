import asyncio
import json

import httpx
import pytest

from app.banking.http_adapter import BankingApiError, BankingMockHttpAdapter


CLIENT_ID = "2000000020"
OWNED_IBAN = "BY02BPSB30121962750139330010"
OTHER_IBAN = "BY02BPSB30121962750139330011"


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
        "unp": "791006979",
        "lawAddress": {"address": "Synthetic address"},
        "contacts": {"chiefPhone": "375331234567"},
        "branch": {"nameBic": "Synthetic bank", "bic": "BPSBBY2X"},
        "accounts": [OWNED_IBAN],
    }


def test_client_profile_uses_documented_get_headers_and_filters_sensitive_fields():
    seen = {}

    def handler(request):
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["headers"] = request.headers
        return httpx.Response(200, json=profile_payload())

    adapter, client = make_adapter(handler)
    result = run(adapter.get_client_profile(CLIENT_ID))

    assert seen["method"] == "GET"
    assert seen["path"] == f"/api/v1/clients/{CLIENT_ID}"
    assert seen["headers"]["Authorization"] == "Bearer synthetic-test-token"
    assert seen["headers"]["X-Request-ID"]
    assert seen["headers"]["Accept"] == "application/json"
    assert result == {
        "client_id": CLIENT_ID,
        "name": "Synthetic client",
        "bank_name": "Synthetic bank",
        "accounts_count": 1,
    }
    assert "unp" not in result
    assert "lawAddress" not in result
    assert "contacts" not in result
    assert OWNED_IBAN not in json.dumps(result)
    run(client.aclose())


def test_accounts_are_masked_and_never_return_full_iban():
    adapter, client = make_adapter(
        lambda request: httpx.Response(200, json=profile_payload())
    )

    result = run(adapter.list_accounts(CLIENT_ID))

    assert result == [{
        "accountNumber": "BY**...0010",
        "accountSuffix": "0010",
        "clientId": 2000000020,
    }]
    assert OWNED_IBAN not in json.dumps(result)
    run(client.aclose())


def test_balance_resolves_owned_account_and_uses_documented_endpoint():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, request.headers))
        if request.url.path == f"/api/v1/clients/{CLIENT_ID}":
            return httpx.Response(200, json=profile_payload())
        return httpx.Response(200, json={
            "accountNumber": OWNED_IBAN,
            "clientId": 2000000020,
            "currency": {"code": "933", "alphaCode": "BYN"},
            "balance": "15420.50",
        })

    adapter, client = make_adapter(handler)
    result = run(adapter.get_account_balance(CLIENT_ID, "0010"))

    assert [item[0] for item in seen] == ["GET", "GET"]
    assert seen[1][1] == f"/api/v1/accounts/{OWNED_IBAN}/balance"
    assert all(item[2]["Authorization"] == "Bearer synthetic-test-token" for item in seen)
    assert result == {
        "accountNumber": "BY**...0010",
        "clientId": 2000000020,
        "currency": {"code": "933", "alphaCode": "BYN"},
        "balance": "15420.50",
    }
    assert OWNED_IBAN not in json.dumps(result)
    run(client.aclose())


def test_balance_rejects_foreign_account_before_balance_endpoint_is_called():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path == f"/api/v1/clients/{CLIENT_ID}":
            return httpx.Response(200, json=profile_payload())
        raise AssertionError("balance endpoint must not be called for a foreign account")

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.get_account_balance(CLIENT_ID, OTHER_IBAN))

    assert exc.value.code == "ACCOUNT_SCOPE_MISMATCH"
    assert paths == [f"/api/v1/clients/{CLIENT_ID}"]
    run(client.aclose())


def test_counterparty_search_maps_query_to_name_and_masks_unp_and_account():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json=[{
            "counterparty_id": "CP-007",
            "name": "Synthetic Astra",
            "unp": "200000107",
            "account": "BY96BPSB30121962750139390000",
            "bank": "Synthetic bank",
            "bic": "BPSBBY2X",
        }])

    adapter, client = make_adapter(handler)
    result = run(adapter.search_counterparties(CLIENT_ID, "АСТРА"))

    assert seen["path"] == f"/api/v1/clients/{CLIENT_ID}/counterparties"
    assert seen["params"] == {"name": "АСТРА"}
    assert result[0]["name"] == "Synthetic Astra"
    assert result[0]["account_masked"] == "BY**...0000"
    assert result[0]["unp_masked"] == "***...107"
    assert "account" not in result[0]
    assert "unp" not in result[0]
    assert "BY96BPSB30121962750139390000" not in json.dumps(result)
    run(client.aclose())


def test_documents_are_reduced_and_sensitive_attributes_are_not_forwarded():
    attributes = [
        {"enumName": "COMMON_COLUMNS_DOC_DATE", "value": "10.11.2026"},
        {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "5000.00"},
        {"enumName": "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE", "value": "933"},
        {"enumName": "COMMON_COLUMNS_CONTRAGENT", "value": "Synthetic Astra"},
        {"enumName": "PAYMENT_PURPOSE", "value": "Invoice"},
        {"enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT", "value": OWNED_IBAN},
        {"enumName": "COMMON_COLUMNS_CONTRAGENT_ACCOUNT", "value": OTHER_IBAN},
        {"enumName": "COMMON_COLUMNS_CUSTOMER_UNP", "value": "300001736"},
        {"enumName": "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER", "value": "200000100"},
    ]
    seen = {}

    def handler(request):
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json=[{
            "id": 20095191,
            "attributes": attributes,
            "docType": "PAYDOCBY",
            "status": {
                "id": 17041,
                "name": "Исполнен",
                "businessDescription": "sensitive status text",
                "iconName": "Success",
                "statusColor": "#21A19A",
            },
            "customerCreatorId": 30700047,
            "postClientCreatorId": 1100000025,
            "serviceType": "MOBILE_CLIENT",
            "isFavorite": False,
        }])

    adapter, client = make_adapter(handler)
    result = run(adapter.search_documents(CLIENT_ID, {}))

    assert seen["method"] == "GET"
    assert seen["path"] == f"/api/v1/clients/{CLIENT_ID}/documents"
    assert seen["params"]["limit"] == "100"
    assert seen["params"]["offset"] == "0"
    assert result == [{
        "id": "20095191",
        "docType": "PAYDOCBY",
        "date": "2026-11-10",
        "amount": "5000.00",
        "currency": "BYN",
        "counterparty_name": "Synthetic Astra",
        "purpose": "Invoice",
        "status": {"id": 17041, "name": "Исполнен"},
    }]
    serialized = json.dumps(result)
    for sensitive in (OWNED_IBAN, OTHER_IBAN, "300001736", "200000100",
                      "30700047", "1100000025", "sensitive status text"):
        assert sensitive not in serialized
    run(client.aclose())


def test_repeat_payment_source_exposes_only_verified_payer_account_suffix():
    attributes = [
        {"enumName": "COMMON_COLUMNS_DOC_DATE", "value": "10.11.2026"},
        {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "5000.00"},
        {"enumName": "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE", "value": "933"},
        {"enumName": "COMMON_COLUMNS_CONTRAGENT", "value": "Synthetic Astra"},
        {"enumName": "PAYMENT_PURPOSE", "value": "Invoice"},
        {"enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT", "value": OWNED_IBAN},
    ]

    def handler(request):
        if request.url.path == f"/api/v1/clients/{CLIENT_ID}":
            return httpx.Response(200, json=profile_payload())
        if request.url.path == f"/api/v1/clients/{CLIENT_ID}/documents":
            return httpx.Response(200, json=[{
                "id": 20095191,
                "attributes": attributes,
                "docType": "PAYDOCBY",
                "status": {"id": 17041, "name": "Исполнен"},
            }])
        raise AssertionError(f"Unexpected path: {request.url.path}")

    adapter, client = make_adapter(handler)
    result = run(adapter.get_document_for_repeat_payment(CLIENT_ID, "20095191"))

    assert result["payer_account_suffix"] == "0010"
    assert OWNED_IBAN not in json.dumps(result)
    run(client.aclose())


def test_documents_paginate_when_local_filter_is_needed():
    offsets = []

    def handler(request):
        offset = int(request.url.params["offset"])
        offsets.append(offset)
        if offset == 0:
            return httpx.Response(200, json=[{
                "id": 1, "docType": "PAYDOCBY",
                "attributes": [
                    {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "1.00"},
                    {"enumName": "COMMON_COLUMNS_CONTRAGENT", "value": "Other"},
                ],
                "status": {"id": 17041, "name": "Исполнен"},
            }] * 100)
        return httpx.Response(200, json=[{
            "id": 2, "docType": "PAYDOCBY",
            "attributes": [
                {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "5.00"},
                {"enumName": "COMMON_COLUMNS_CONTRAGENT", "value": "Synthetic Astra"},
            ],
            "status": {"id": 17041, "name": "Исполнен"},
        }])

    adapter, client = make_adapter(handler)
    result = run(adapter.search_documents(CLIENT_ID, {"counterparty": "astra"}))

    assert offsets == [0, 100]
    assert [item["id"] for item in result] == ["2"]
    run(client.aclose())


def test_natural_language_period_is_rejected_instead_of_dropped():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=[])

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.search_documents(CLIENT_ID, {"period": "за ноябрь"}))

    assert exc.value.code == "UNSUPPORTED_PERIOD_FILTER"
    assert not calls
    run(client.aclose())


def test_timeout_maps_to_safe_retryable_error():
    def handler(request):
        raise httpx.ReadTimeout("secret-bearing transport exception")

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.get_client_profile(CLIENT_ID))

    assert exc.value.status_code == 504
    assert exc.value.code == "BANKING_TIMEOUT"
    assert exc.value.retryable is True
    assert "secret-bearing" not in str(exc.value)
    run(client.aclose())


def test_upstream_error_body_is_not_exposed():
    def handler(request):
        return httpx.Response(
            403,
            json={"error": {"code": "ACCESS_DENIED", "message": "secret IBAN value"}},
        )

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.get_client_profile(CLIENT_ID))

    assert exc.value.status_code == 403
    assert exc.value.code == "BANKING_FORBIDDEN"
    assert "secret IBAN value" not in str(exc.value)
    run(client.aclose())


def test_invalid_success_json_and_wrong_content_type_fail_closed():
    cases = [
        httpx.Response(200, content=b"{not-json", headers={"content-type": "application/json"}),
        httpx.Response(200, text="ok", headers={"content-type": "text/plain"}),
    ]
    for response in cases:
        adapter, client = make_adapter(lambda request, item=response: item)
        with pytest.raises(BankingApiError) as exc:
            run(adapter.get_client_profile(CLIENT_ID))
        assert exc.value.code == "BANKING_INVALID_RESPONSE"
        run(client.aclose())


def test_invalid_base_url_and_timeout_are_rejected():
    with pytest.raises(ValueError):
        BankingMockHttpAdapter(
            base_url="http://mock.bank.test",
            access_token="synthetic",
        )
    with pytest.raises(ValueError):
        BankingMockHttpAdapter(
            base_url="https://mock.bank.test",
            access_token="synthetic",
            timeout_seconds=60,
        )
