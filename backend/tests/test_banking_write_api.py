from __future__ import annotations

import asyncio
import json
import uuid

import httpx
import pytest

from app.banking.http_adapter import BankingApiError, BankingMockHttpAdapter
from app.banking.demo_adapter import DemoBankingAdapter

CLIENT_ID = "2000000020"
OWNED_IBAN = "BY02BPSB30121962750139330010"
IDEMPOTENCY_KEY = "e5f6a7b8-c9d0-1234-ef01-345678901234"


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
        "branch": {"nameBic": "Synthetic bank"},
        "accounts": [OWNED_IBAN],
    }


def document_payload(document_id="20095192"):
    return {
        "id": int(document_id),
        "docType": "PAYDOCBY",
        "attributes": [
            {"enumName": "COMMON_COLUMNS_DOC_DATE", "value": "24.11.2026"},
            {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "5000.00"},
            {"enumName": "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE", "value": "933"},
            {"enumName": "COMMON_COLUMNS_CONTRAGENT", "value": "ООО АСТРА"},
            {"enumName": "PAYMENT_PURPOSE", "value": "Оплата по договору"},
        ],
        "status": {
            "id": 17010,
            "name": "Готов к подписанию",
            "businessDescription": None,
        },
        "isFavorite": False,
    }


def test_profile_list_wrapper_from_archive_is_resolved_by_requested_client():
    payload = {
        "clients": [
            {"id": 2000000021, "name": "Other", "accounts": []},
            profile_payload(),
        ]
    }
    adapter, client = make_adapter(lambda request: httpx.Response(200, json=payload))
    result = run(adapter.get_client_profile(CLIENT_ID))
    assert result["client_id"] == CLIENT_ID
    assert result["name"] == "Synthetic client"
    run(client.aclose())


def test_counterparty_and_document_wrappers_are_accepted():
    def handler(request):
        if request.url.path.endswith("/counterparties"):
            return httpx.Response(200, json={"counterparties": [{
                "counterparty_id": "CP-007",
                "name": "ООО АСТРА",
                "unp": "200000107",
                "account": "BY96BPSB30121962750139390000",
                "bank": "Synthetic bank",
                "bic": "BPSBBY2X",
            }]})
        if request.url.path.endswith("/documents"):
            return httpx.Response(200, json={"documents": [{
                "id": 20095192,
                "docType": "PAYDOCBY",
                "attributes": [
                    {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "5000.00"},
                    {"enumName": "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE", "value": "933"},
                ],
                "status": {"id": 17041, "name": "Исполнен"},
            }]})
        raise AssertionError(request.url.path)

    adapter, client = make_adapter(handler)
    parties = run(adapter.search_counterparties(CLIENT_ID, "АСТРА"))
    documents = run(adapter.search_documents(CLIENT_ID, {}))
    assert parties[0]["counterparty_id"] == "CP-007"
    assert documents[0]["id"] == "20095192"
    run(client.aclose())


def test_create_draft_posts_exact_body_and_required_headers():
    seen = []

    def handler(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=profile_payload())
        assert request.method == "POST"
        assert request.url.path == f"/api/v1/clients/{CLIENT_ID}/documents"
        assert request.headers["Authorization"] == "Bearer synthetic-test-token"
        assert request.headers["X-Request-ID"]
        assert uuid.UUID(request.headers["X-Request-ID"])
        assert request.headers["X-Idempotency-Key"] == IDEMPOTENCY_KEY
        assert request.headers["Content-Type"].startswith("application/json")
        assert json.loads(request.content) == {
            "docType": "PAYDOCBY",
            "serviceType": "MOBILE_CLIENT",
            "customerCreatorId": 30700047,
        }
        return httpx.Response(
            201,
            json={"id": 20095192},
            headers={"Location": f"/api/v1/clients/{CLIENT_ID}/documents/20095192"},
        )

    adapter, client = make_adapter(handler)
    result = run(adapter.create_payment_draft(
        CLIENT_ID,
        doc_type="PAYDOCBY",
        service_type="MOBILE_CLIENT",
        customer_creator_id=30700047,
        idempotency_key=IDEMPOTENCY_KEY,
    ))
    assert result == {
        "id": "20095192",
        "location": f"/api/v1/clients/{CLIENT_ID}/documents/20095192",
    }
    assert len(seen) == 2
    run(client.aclose())


def test_create_draft_rejects_invalid_idempotency_key_before_network_write():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=profile_payload())

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.create_payment_draft(
            CLIENT_ID,
            doc_type="PAYDOCBY",
            service_type="MOBILE_CLIENT",
            customer_creator_id=30700047,
            idempotency_key="not-a-uuid",
        ))
    assert exc.value.status_code == 400
    assert exc.value.code == "INVALID_IDEMPOTENCY_KEY"
    assert len(calls) == 0
    run(client.aclose())


def test_fill_draft_patches_only_validated_attributes_and_normalizes_response():
    seen = []

    def handler(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=profile_payload())
        assert request.method == "PATCH"
        assert request.url.path == f"/api/v1/clients/{CLIENT_ID}/documents/20095192"
        assert request.headers["X-Request-ID"]
        assert request.headers["Content-Type"].startswith("application/json")
        body = json.loads(request.content)
        assert body == {
            "isFavorite": True,
            "attributes": [
                {"enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT", "value": OWNED_IBAN},
                {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "5000.00"},
                {"enumName": "PAYMENT_PURPOSE", "value": "Оплата по договору №15"},
            ],
        }
        result = document_payload()
        result["isFavorite"] = True
        result["attributes"].append({
            "enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT",
            "value": OWNED_IBAN,
        })
        return httpx.Response(200, json=result)

    adapter, client = make_adapter(handler)
    result = run(adapter.fill_payment_draft(
        CLIENT_ID,
        "20095192",
        is_favorite=True,
        attributes=[
            {"enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT", "value": OWNED_IBAN},
            {"enumName": "COMMON_COLUMNS_AMOUNT", "value": "5000.00"},
            {"enumName": "PAYMENT_PURPOSE", "value": "Оплата по договору №15"},
        ],
    ))
    assert result["id"] == "20095192"
    assert result["status"]["id"] == 17010
    assert result["isFavorite"] is True
    assert OWNED_IBAN not in json.dumps(result)
    assert len(seen) == 2
    run(client.aclose())


@pytest.mark.parametrize(
    "attributes, expected_code",
    [
        (
            [
                {"enumName": "PAYMENT_PURPOSE", "value": "A"},
                {"enumName": "PAYMENT_PURPOSE", "value": "B"},
            ],
            "DUPLICATE_DOCUMENT_ATTRIBUTE",
        ),
        ([{"enumName": "COMMON_COLUMNS_DOC_REFERENCE", "value": "system"}], "READ_ONLY_OR_UNKNOWN_ATTRIBUTE"),
        ([{"enumName": "COMMON_COLUMNS_AMOUNT", "value": "-1.00"}], "INVALID_AMOUNT"),
        ([{"enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT", "value": "BY00BAD"}], "INVALID_IBAN"),
        ([{"enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT", "value": "BY02BPSB30121962750139330011"}], "ACCOUNT_SCOPE_MISMATCH"),
    ],
)
def test_fill_draft_rejects_invalid_or_unsafe_attributes(attributes, expected_code):
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=profile_payload())
        raise AssertionError("PATCH must not be sent for invalid attributes")

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.fill_payment_draft(CLIENT_ID, "20095192", attributes=attributes))
    assert exc.value.code == expected_code
    assert len(calls) == 1
    run(client.aclose())


def test_fill_draft_rejects_duplicate_and_unknown_path_ids():
    calls = []
    adapter, client = make_adapter(lambda request: calls.append(request))
    with pytest.raises(BankingApiError):
        run(adapter.fill_payment_draft(CLIENT_ID, "../foreign", attributes=[
            {"enumName": "PAYMENT_PURPOSE", "value": "x"}
        ]))
    assert calls == []
    run(client.aclose())


def test_upstream_conflict_is_preserved_as_a_safe_bank_conflict():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json=profile_payload())
        return httpx.Response(409, json={"message": "sensitive document data"})

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.fill_payment_draft(
            CLIENT_ID, "20095192",
            attributes=[{"enumName": "PAYMENT_PURPOSE", "value": "Оплата"}],
        ))
    assert exc.value.status_code == 409
    assert exc.value.code == "BANKING_CONFLICT"
    assert "sensitive" not in str(exc.value)
    run(client.aclose())


def test_create_draft_timeout_is_safe_and_never_automatically_retried():
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=profile_payload())
        assert request.method == "POST"
        assert request.headers["X-Idempotency-Key"] == IDEMPOTENCY_KEY
        raise httpx.ReadTimeout("upstream timeout with private response details")

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.create_payment_draft(
            CLIENT_ID,
            doc_type="PAYDOCBY",
            service_type="MOBILE_CLIENT",
            customer_creator_id=30700047,
            idempotency_key=IDEMPOTENCY_KEY,
        ))

    assert exc.value.status_code == 504
    assert exc.value.code == "BANKING_TIMEOUT"
    assert exc.value.retryable is True
    assert "private response details" not in str(exc.value)
    assert [request.method for request in calls].count("POST") == 1
    run(client.aclose())


def test_create_draft_upstream_server_error_is_sanitized():
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(200, json=profile_payload())
        return httpx.Response(
            500,
            json={"error": {"code": "INTERNAL_SECRET", "message": "private bank data"}},
        )

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.create_payment_draft(
            CLIENT_ID,
            doc_type="PAYDOCBY",
            service_type="MOBILE_CLIENT",
            customer_creator_id=30700047,
            idempotency_key=IDEMPOTENCY_KEY,
        ))

    assert exc.value.status_code == 500
    assert exc.value.code == "BANKING_INTERNAL_ERROR"
    assert "private bank data" not in str(exc.value)
    assert "INTERNAL_SECRET" not in str(exc.value)
    assert [request.method for request in calls].count("POST") == 1
    run(client.aclose())


def test_fill_draft_timeout_is_sanitized():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json=profile_payload())
        assert request.method == "PATCH"
        raise httpx.ReadTimeout("private upstream response")

    adapter, client = make_adapter(handler)
    with pytest.raises(BankingApiError) as exc:
        run(adapter.fill_payment_draft(
            CLIENT_ID,
            "20095192",
            attributes=[{"enumName": "PAYMENT_PURPOSE", "value": "Оплата"}],
        ))

    assert exc.value.status_code == 504
    assert exc.value.code == "BANKING_TIMEOUT"
    assert exc.value.retryable is True
    assert "private upstream response" not in str(exc.value)
    run(client.aclose())


def test_archive_demo_adapter_refuses_draft_create_and_fill():
    adapter = DemoBankingAdapter("2000000021")

    with pytest.raises(RuntimeError, match="read-only"):
        run(adapter.create_payment_draft(
            "2000000021",
            doc_type="PAYDOCBY",
            service_type="MOBILE_CLIENT",
            customer_creator_id=30700047,
            idempotency_key=IDEMPOTENCY_KEY,
        ))

    with pytest.raises(RuntimeError, match="read-only"):
        run(adapter.fill_payment_draft(
            "2000000021",
            "20095192",
            attributes=[{"enumName": "PAYMENT_PURPOSE", "value": "Оплата"}],
        ))
