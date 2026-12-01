import asyncio
import json

import httpx

from app.banking.http_adapter import BankingApiError, BankingMockHttpAdapter


def run(coro):
    return asyncio.run(coro)


def test_create_payment_draft_uses_documented_path_headers_and_body():
    seen = {}

    def handler(request: httpx.Request):
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": 20095192})

    client = httpx.AsyncClient(
        base_url="https://mock.bank.test",
        transport=httpx.MockTransport(handler),
    )
    adapter = BankingMockHttpAdapter(
        base_url="https://mock.bank.test",
        access_token="synthetic-test-token",
        client=client,
    )

    result = run(adapter.create_payment_document(
        "2000000020",
        customer_creator_id=30700047,
        idempotency_key="test-idempotency-key",
    ))

    assert result == {"id": 20095192}
    assert seen["method"] == "POST"
    assert seen["path"] == "/api/v1/clients/2000000020/documents"
    assert seen["headers"]["Authorization"] == "Bearer synthetic-test-token"
    assert seen["headers"]["X-Request-ID"]
    assert seen["headers"]["X-Idempotency-Key"] == "test-idempotency-key"
    assert seen["body"] == {
        "docType": "PAYDOCBY",
        "serviceType": "MOBILE_CLIENT",
        "customerCreatorId": 30700047,
    }
    run(adapter.aclose())


def test_fill_payment_document_sends_attributes_to_document_path():
    seen = {}

    def handler(request: httpx.Request):
        seen["method"] = request.method
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": 20095192, "docType": "PAYDOCBY"})

    client = httpx.AsyncClient(
        base_url="https://mock.bank.test",
        transport=httpx.MockTransport(handler),
    )
    adapter = BankingMockHttpAdapter(
        base_url="https://mock.bank.test",
        access_token="synthetic-test-token",
        client=client,
    )
    attributes = [
        {"enumName": "PAYMENT_PURPOSE", "value": "Оплата по договору"},
        {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "5000.00"},
    ]

    result = run(adapter.fill_payment_document("2000000020", "20095192", attributes))

    assert result["id"] == 20095192
    assert seen["method"] == "PATCH"
    assert seen["path"] == "/api/v1/clients/2000000020/documents/20095192"
    assert seen["body"] == {"attributes": attributes}
    run(adapter.aclose())


def test_fill_rejects_duplicate_attribute_names_before_http_call():
    adapter = BankingMockHttpAdapter(
        base_url="https://mock.bank.test",
        access_token="synthetic-test-token",
    )
    duplicate_attributes = [
        {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "10.00"},
        {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "20.00"},
    ]

    try:
        run(adapter.fill_payment_document("2000000020", "20095192", duplicate_attributes))
    except ValueError as exc:
        assert "Duplicate enumName" in str(exc)
    else:
        raise AssertionError("duplicate enumName values must be rejected")


def test_upstream_error_is_sanitized():
    def handler(request: httpx.Request):
        return httpx.Response(
            403,
            json={"error": {"code": "ACCESS_DENIED", "message": "sensitive account value"}},
        )

    client = httpx.AsyncClient(
        base_url="https://mock.bank.test",
        transport=httpx.MockTransport(handler),
    )
    adapter = BankingMockHttpAdapter(
        base_url="https://mock.bank.test",
        access_token="synthetic-test-token",
        client=client,
    )

    try:
        run(adapter.get_client_profile("2000000020"))
    except BankingApiError as exc:
        assert exc.status_code == 403
        assert exc.code == "ACCESS_DENIED"
        assert "sensitive account value" not in str(exc)
    else:
        raise AssertionError("403 response must become a sanitized BankingApiError")
    run(adapter.aclose())
