from __future__ import annotations

import asyncio
import json

import pytest

from app.agent.tool_executor import ToolExecutor
from app.banking.payment_service import PaymentDraftPreparationService
from app.storage.sqlite import SQLiteStore, StoreNotFound
from vadarod_agent.models import AgentIntent, ToolCall, ToolName


CLIENT_ID = "2000000021"
PAYER_IBAN = "BY02BPSB30121962750139330011"
CP_IBAN = "BY96BPSB30121962750139390000"
PAYER_MASKED = "BY**...0011"
CP_MASKED = "BY**...0000"
CP_UNP = "200000107"


def run(coro):
    return asyncio.run(coro)


def configure_payment(monkeypatch):
    monkeypatch.setenv("BANKING_CUSTOMER_CREATOR_ID", "30700047")
    monkeypatch.setenv("BANKING_SERVICE_TYPE", "MOBILE_CLIENT")
    monkeypatch.setenv("BANKING_PAYMENT_TYPE", "1")
    monkeypatch.setenv("BANKING_PAYMENT_URGENCY", "21")
    monkeypatch.setenv("BANKING_CHARGES_TYPE", "1")
    monkeypatch.setenv("BANKING_COUNTERPARTY_BANK_COUNTRY_CODE", "112")
    monkeypatch.setenv("BANKING_PAYMENT_DRAFT_TTL_MINUTES", "15")


class PaymentBank:
    def __init__(self):
        self.calls = []
        self.attributes = None

    async def resolve_payment_details(
        self, client_id, *, payer_account_reference, counterparty_name
    ):
        self.calls.append(("resolve", client_id, payer_account_reference, counterparty_name))
        return {
            "payer_account": PAYER_IBAN,
            "payer_account_masked": PAYER_MASKED,
            "counterparty": {
                "counterparty_id": "CP-007",
                "name": "ООО АСТРА",
                "unp": CP_UNP,
                "account": CP_IBAN,
                "account_masked": CP_MASKED,
                "bank": "Synthetic Bank",
                "bic": "BPSBBY2X",
            },
        }

    async def create_payment_draft(
        self, client_id, *, doc_type, service_type, customer_creator_id, idempotency_key
    ):
        self.calls.append(("create", client_id, doc_type, service_type, customer_creator_id, idempotency_key))
        return {"id": "20095192", "location": f"/api/v1/clients/{client_id}/documents/20095192"}

    async def fill_payment_draft(self, client_id, document_id, *, attributes, is_favorite=None):
        self.calls.append(("fill", client_id, document_id))
        self.attributes = attributes
        assert {item["enumName"] for item in attributes} >= {
            "COMMON_COLUMNS_CUSTOMER_ACCOUNT",
            "COMMON_COLUMNS_CONTRAGENT_ACCOUNT",
            "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER",
            "COMMON_COLUMNS_AMOUNT",
            "PAYMENT_PURPOSE",
        }
        return {
            "id": document_id,
            "docType": "PAYDOCBY",
            "status": {"id": 17010, "name": "Черновик"},
        }


def payment_data():
    return {
        "account_id": "0011",
        "counterparty": "ООО АСТРА",
        "amount": "125.40",
        "currency": "BYN",
        "purpose": "Оплата по договору №15",
    }


def create_store():
    store = SQLiteStore(":memory:")
    store.create_session("session-pay", CLIENT_ID)
    return store


def test_preparation_creates_fills_and_persists_masked_review_only(monkeypatch):
    configure_payment(monkeypatch)
    bank = PaymentBank()
    store = create_store()
    service = PaymentDraftPreparationService(bank, store)

    result = run(service.prepare(
        client_id=CLIENT_ID,
        session_id="session-pay",
        request_id="req-payment",
        tool_call_id="tool-call-stable",
        validated_payment=payment_data(),
    ))

    assert [item[0] for item in bank.calls] == ["resolve", "create", "fill"]
    assert result["id"] == "20095192"
    assert result["payment_status"] == "pending_confirmation"
    assert result["amount"] == "125.40"
    assert result["currency"] == "BYN"
    assert result["payer_account_masked"] == PAYER_MASKED
    assert result["counterparty_account_masked"] == CP_MASKED
    assert result["review_fingerprint"].startswith("sha256:")
    assert result["submitted"] is False
    assert PAYER_IBAN not in json.dumps(result)
    assert CP_IBAN not in json.dumps(result)
    assert CP_UNP not in json.dumps(result)

    saved = store.get_payment_draft("20095192")
    assert saved.status == "pending_confirmation"
    assert saved.payer_account_id == PAYER_MASKED
    assert saved.payer_account_masked == PAYER_MASKED
    assert saved.counterparty_account_masked == CP_MASKED
    assert saved.review_fingerprint == result["review_fingerprint"]

    # Raw payer IBAN, beneficiary IBAN and UNP are sent only to the organiser
    # adapter; they must never appear in SQLite audit events.
    events = store.list_audit_events(session_id="session-pay")
    audit_text = json.dumps(events, ensure_ascii=False)
    assert PAYER_IBAN not in audit_text
    assert CP_IBAN not in audit_text
    assert CP_UNP not in audit_text
    assert {event["event_type"] for event in events} >= {
        "PAYMENT_DRAFT_CREATED",
        "PAYMENT_REVIEW_SHOWN",
    }
    store.close()


def test_executor_requires_a_persisted_session_before_create(monkeypatch):
    configure_payment(monkeypatch)
    bank = PaymentBank()
    executor = ToolExecutor(bank)
    call = ToolCall(
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        arguments={
            "client_id": CLIENT_ID,
            "validated_payment": payment_data(),
        },
    )

    result = run(executor.execute(
        call,
        intent=AgentIntent.PREPARE_REPEAT_PAYMENT,
        client_id=CLIENT_ID,
    ))

    assert result.success is False
    assert result.error.code == "PAYMENT_DRAFT_CONTEXT_REQUIRED"
    assert bank.calls == []


def test_executor_returns_safe_draft_and_no_full_bank_identifiers(monkeypatch):
    configure_payment(monkeypatch)
    bank = PaymentBank()
    store = create_store()
    executor = ToolExecutor(bank, store=store)
    call = ToolCall(
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        arguments={
            "client_id": CLIENT_ID,
            "validated_payment": payment_data(),
        },
    )

    result = run(executor.execute(
        call,
        intent=AgentIntent.PREPARE_REPEAT_PAYMENT,
        client_id=CLIENT_ID,
        session_id="session-pay",
        request_id="req-payment",
        payment_authorized=True,
    ))

    assert result.success is True
    payload = result.data["items"][0]
    assert payload["payment_status"] == "pending_confirmation"
    assert payload["payer_account_masked"] == PAYER_MASKED
    assert PAYER_IBAN not in json.dumps(payload)
    assert CP_IBAN not in json.dumps(payload)
    assert CP_UNP not in json.dumps(payload)
    assert store.get_payment_draft("20095192").status == "pending_confirmation"
    store.close()


@pytest.mark.parametrize(
    "change, expected_code",
    [
        ({"amount": "-1.00"}, "INVALID_AMOUNT"),
        ({"amount": "1.001"}, "INVALID_AMOUNT"),
        ({"amount": 1.0}, "INVALID_AMOUNT"),
        ({"amount": "1e1000"}, "INVALID_AMOUNT"),
        ({"currency": "GBP"}, "UNSUPPORTED_CURRENCY"),
        ({"purpose": ""}, "INVALID_PAYMENT_PURPOSE"),
        ({"extra": "not-allowed"}, "INVALID_PAYMENT_DRAFT"),
    ],
)
def test_invalid_payment_values_are_rejected_before_upstream_calls(monkeypatch, change, expected_code):
    configure_payment(monkeypatch)
    bank = PaymentBank()
    store = create_store()
    service = PaymentDraftPreparationService(bank, store)
    payload = payment_data()
    payload.update(change)

    with pytest.raises(Exception) as exc:
        run(service.prepare(
            client_id=CLIENT_ID,
            session_id="session-pay",
            request_id="req-invalid",
            tool_call_id="tool-invalid",
            validated_payment=payload,
        ))

    from app.banking.http_adapter import BankingApiError
    assert isinstance(exc.value, BankingApiError)
    assert exc.value.code == expected_code
    assert bank.calls == []
    store.close()


def test_missing_server_payment_configuration_fails_before_adapter_calls(monkeypatch):
    for key in (
        "BANKING_CUSTOMER_CREATOR_ID",
        "BANKING_SERVICE_TYPE",
        "BANKING_PAYMENT_TYPE",
        "BANKING_PAYMENT_URGENCY",
        "BANKING_CHARGES_TYPE",
        "BANKING_COUNTERPARTY_BANK_COUNTRY_CODE",
    ):
        monkeypatch.delenv(key, raising=False)
    bank = PaymentBank()
    store = create_store()
    service = PaymentDraftPreparationService(bank, store)

    from app.banking.http_adapter import BankingApiError
    with pytest.raises(BankingApiError) as exc:
        run(service.prepare(
            client_id=CLIENT_ID,
            session_id="session-pay",
            request_id="req-unconfigured",
            tool_call_id="tool-unconfigured",
            validated_payment=payment_data(),
        ))
    assert exc.value.code == "BANKING_PAYMENT_CONFIG_MISSING"
    assert bank.calls == []
    store.close()


def test_duplicate_retry_reuses_existing_draft_with_same_idempotency_key(monkeypatch):
    configure_payment(monkeypatch)
    bank = PaymentBank()
    store = create_store()
    service = PaymentDraftPreparationService(bank, store)
    kwargs = {
        "client_id": CLIENT_ID,
        "session_id": "session-pay",
        "request_id": "req-retry",
        "tool_call_id": "same-tool-call-id",
        "validated_payment": payment_data(),
    }

    first = run(service.prepare(**kwargs))
    second = run(service.prepare(**kwargs))

    assert first["id"] == second["id"] == "20095192"
    assert [item[0] for item in bank.calls].count("create") == 2
    # The upstream idempotency UUID is stable across a retry of the same call.
    create_calls = [item for item in bank.calls if item[0] == "create"]
    assert create_calls[0][-1] == create_calls[1][-1]
    assert store.get_payment_draft("20095192").status == "pending_confirmation"
    store.close()


def test_local_persistence_failure_is_reported_without_claiming_review_ready(monkeypatch):
    configure_payment(monkeypatch)
    bank = PaymentBank()

    class FailingStore:
        def __init__(self):
            self.events = []

        def create_payment_draft(self, **kwargs):
            raise RuntimeError("local database detail must not leak")

        def append_audit_event(self, **kwargs):
            self.events.append(kwargs)

    store = FailingStore()
    service = PaymentDraftPreparationService(bank, store)

    from app.banking.http_adapter import BankingApiError
    with pytest.raises(BankingApiError) as exc:
        run(service.prepare(
            client_id=CLIENT_ID,
            session_id="session-pay",
            request_id="req-local-failure",
            tool_call_id="tool-local-failure",
            validated_payment=payment_data(),
        ))

    assert exc.value.code == "PAYMENT_DRAFT_LOCAL_PERSIST_FAILED"
    assert exc.value.retryable is True
    assert [item[0] for item in bank.calls] == ["resolve", "create", "fill"]
    assert store.events[0]["event_type"] == "PAYMENT_DRAFT_LOCAL_PERSIST_FAILED"
    assert "database detail" not in str(store.events)
    assert PAYER_IBAN not in json.dumps(store.events)
    assert CP_IBAN not in json.dumps(store.events)
    assert CP_UNP not in json.dumps(store.events)


def test_local_persistence_failure_recovers_same_draft_with_same_idempotency_key(monkeypatch):
    configure_payment(monkeypatch)
    bank = PaymentBank()
    inner_store = create_store()

    class FailFirstPersistenceStore:
        def __init__(self, wrapped):
            self.wrapped = wrapped
            self.create_attempts = 0

        def __getattr__(self, name):
            return getattr(self.wrapped, name)

        def create_payment_draft(self, **kwargs):
            self.create_attempts += 1
            if self.create_attempts == 1:
                raise RuntimeError("simulated local database outage")
            return self.wrapped.create_payment_draft(**kwargs)

    store = FailFirstPersistenceStore(inner_store)
    service = PaymentDraftPreparationService(bank, store)
    kwargs = {
        "client_id": CLIENT_ID,
        "session_id": "session-pay",
        "request_id": "req-local-recovery",
        "tool_call_id": "stable-local-persist-attempt",
        "validated_payment": payment_data(),
    }

    from app.banking.http_adapter import BankingApiError
    with pytest.raises(BankingApiError) as first_error:
        run(service.prepare(**kwargs))

    assert first_error.value.code == "PAYMENT_DRAFT_LOCAL_PERSIST_FAILED"
    assert first_error.value.retryable is True
    with pytest.raises(StoreNotFound):
        inner_store.get_payment_draft("20095192")

    recovered = run(service.prepare(**kwargs))
    assert recovered["id"] == "20095192"
    assert recovered["payment_status"] == "pending_confirmation"
    create_calls = [call for call in bank.calls if call[0] == "create"]
    fill_calls = [call for call in bank.calls if call[0] == "fill"]
    assert len(create_calls) == 2
    assert create_calls[0][-1] == create_calls[1][-1]
    assert len(fill_calls) == 2
    assert inner_store.get_payment_draft("20095192").status == "pending_confirmation"
    event_types = {
        event["event_type"]
        for event in inner_store.list_audit_events(session_id="session-pay")
    }
    assert "PAYMENT_DRAFT_LOCAL_PERSIST_FAILED" in event_types
    assert "PAYMENT_DRAFT_CREATED" in event_types
    inner_store.close()


def test_executor_rejects_payment_draft_without_backend_confirmation(monkeypatch):
    configure_payment(monkeypatch)
    bank = PaymentBank()
    store = create_store()
    executor = ToolExecutor(bank, store=store)
    call = ToolCall(
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        arguments={
            "client_id": CLIENT_ID,
            "validated_payment": payment_data(),
        },
    )

    result = run(executor.execute(
        call,
        intent=AgentIntent.PREPARE_REPEAT_PAYMENT,
        client_id=CLIENT_ID,
        session_id="session-pay",
        request_id="req-no-approval",
    ))

    assert result.success is False
    assert result.error.code == "PAYMENT_CONFIRMATION_REQUIRED"
    assert bank.calls == []
    store.close()

def test_create_timeout_is_ambiguous_and_retry_reuses_same_idempotency_key(monkeypatch):
    from app.banking.http_adapter import BankingApiError

    configure_payment(monkeypatch)

    class TimeoutOnceBank(PaymentBank):
        def __init__(self):
            super().__init__()
            self.create_keys = []

        async def create_payment_draft(
            self, client_id, *, doc_type, service_type, customer_creator_id, idempotency_key
        ):
            self.create_keys.append(idempotency_key)
            if len(self.create_keys) == 1:
                raise BankingApiError(
                    504, "BANKING_TIMEOUT",
                    "Истекло время ожидания ответа банковской системы.",
                    retryable=True,
                )
            # Simulate the organiser's idempotent replay of the first POST.
            return {"id": "20095192", "location": f"/api/v1/clients/{client_id}/documents/20095192"}

    bank = TimeoutOnceBank()
    store = create_store()
    service = PaymentDraftPreparationService(bank, store)
    kwargs = {
        "client_id": CLIENT_ID,
        "session_id": "session-pay",
        "request_id": "req-create-timeout",
        "tool_call_id": "stable-tool-call-after-timeout",
        "validated_payment": payment_data(),
    }

    with pytest.raises(BankingApiError) as first_error:
        run(service.prepare(**kwargs))

    assert first_error.value.code == "BANKING_TIMEOUT"
    assert first_error.value.retryable is True
    assert [call[0] for call in bank.calls] == ["resolve"]
    assert store.list_audit_events(session_id="session-pay")[-1]["event_type"] == "PAYMENT_DRAFT_UPSTREAM_FAILED"
    with pytest.raises(Exception):
        store.get_payment_draft("20095192")

    completed = run(service.prepare(**kwargs))

    assert completed["payment_status"] == "pending_confirmation"
    assert bank.create_keys[0] == bank.create_keys[1]
    assert len(bank.create_keys) == 2
    assert [call[0] for call in bank.calls].count("fill") == 1
    assert store.get_payment_draft("20095192").status == "pending_confirmation"
    store.close()


def test_fill_timeout_never_persists_or_exposes_review_ready_draft(monkeypatch):
    from app.banking.http_adapter import BankingApiError

    configure_payment(monkeypatch)

    class TimeoutOnceFillBank(PaymentBank):
        def __init__(self):
            super().__init__()
            self.create_keys = []
            self.fill_attempts = 0

        async def create_payment_draft(
            self, client_id, *, doc_type, service_type, customer_creator_id, idempotency_key
        ):
            self.create_keys.append(idempotency_key)
            return {"id": "20095192", "location": f"/api/v1/clients/{client_id}/documents/20095192"}

        async def fill_payment_draft(self, client_id, document_id, *, attributes, is_favorite=None):
            self.fill_attempts += 1
            if self.fill_attempts == 1:
                raise BankingApiError(
                    504, "BANKING_TIMEOUT",
                    "Истекло время ожидания ответа банковской системы.",
                    retryable=True,
                )
            return await super().fill_payment_draft(
                client_id, document_id, attributes=attributes, is_favorite=is_favorite
            )

    bank = TimeoutOnceFillBank()
    store = create_store()
    service = PaymentDraftPreparationService(bank, store)
    kwargs = {
        "client_id": CLIENT_ID,
        "session_id": "session-pay",
        "request_id": "req-fill-timeout",
        "tool_call_id": "stable-tool-call-after-fill-timeout",
        "validated_payment": payment_data(),
    }

    with pytest.raises(BankingApiError) as first_error:
        run(service.prepare(**kwargs))

    assert first_error.value.code == "BANKING_TIMEOUT"
    assert first_error.value.retryable is True
    assert bank.fill_attempts == 1
    assert bank.create_keys
    assert store.list_audit_events(session_id="session-pay")[-1]["event_type"] == "PAYMENT_DRAFT_UPSTREAM_FAILED"
    assert store.list_audit_events(session_id="session-pay")[-1]["metadata"]["phase"] == "fill"
    with pytest.raises(Exception):
        store.get_payment_draft("20095192")
    events_text = json.dumps(store.list_audit_events(session_id="session-pay"), ensure_ascii=False)
    assert "PAYMENT_DRAFT_CREATED" not in events_text
    assert "PAYMENT_REVIEW_SHOWN" not in events_text

    completed = run(service.prepare(**kwargs))

    assert completed["payment_status"] == "pending_confirmation"
    assert bank.create_keys[0] == bank.create_keys[1]
    assert bank.fill_attempts == 2
    assert store.get_payment_draft("20095192").status == "pending_confirmation"
    store.close()


def test_wrong_document_id_from_fill_response_requires_same_key_recovery(monkeypatch):
    from app.banking.http_adapter import BankingApiError

    configure_payment(monkeypatch)

    class WrongDocumentOnceBank(PaymentBank):
        def __init__(self):
            super().__init__()
            self.create_keys = []
            self.fill_attempts = 0

        async def create_payment_draft(
            self, client_id, *, doc_type, service_type, customer_creator_id, idempotency_key
        ):
            self.create_keys.append(idempotency_key)
            return {"id": "20095192", "location": f"/api/v1/clients/{client_id}/documents/20095192"}

        async def fill_payment_draft(self, client_id, document_id, *, attributes, is_favorite=None):
            self.fill_attempts += 1
            if self.fill_attempts == 1:
                await super().fill_payment_draft(
                    client_id, document_id, attributes=attributes, is_favorite=is_favorite
                )
                return {"id": "20095193", "status": {"id": 17010, "name": "Черновик"}}
            return await super().fill_payment_draft(
                client_id, document_id, attributes=attributes, is_favorite=is_favorite
            )

    bank = WrongDocumentOnceBank()
    store = create_store()
    service = PaymentDraftPreparationService(bank, store)
    kwargs = {
        "client_id": CLIENT_ID,
        "session_id": "session-pay",
        "request_id": "req-wrong-fill-id",
        "tool_call_id": "tool-wrong-fill-id",
        "validated_payment": payment_data(),
    }

    with pytest.raises(BankingApiError) as exc:
        run(service.prepare(**kwargs))

    assert exc.value.code == "PAYMENT_DRAFT_FILL_UNCONFIRMED"
    assert exc.value.retryable is True
    with pytest.raises(Exception):
        store.get_payment_draft("20095192")

    recovered = run(service.prepare(**kwargs))
    assert recovered["id"] == "20095192"
    assert recovered["payment_status"] == "pending_confirmation"
    assert bank.create_keys[0] == bank.create_keys[1]
    assert bank.fill_attempts == 2
    assert store.get_payment_draft("20095192").status == "pending_confirmation"
    events = store.list_audit_events(session_id="session-pay")
    failure_event = next(
        event for event in events
        if event["event_type"] == "PAYMENT_DRAFT_UPSTREAM_FAILED"
    )
    assert failure_event["metadata"]["phase"] == "fill"
    assert any(event["event_type"] == "PAYMENT_REVIEW_SHOWN" for event in events)
    store.close()


def test_nonretryable_fill_error_after_create_is_recoverable_with_same_key(monkeypatch):
    from app.banking.http_adapter import BankingApiError

    configure_payment(monkeypatch)

    class RejectOnceFillBank(PaymentBank):
        def __init__(self):
            super().__init__()
            self.create_keys = []
            self.fill_attempts = 0

        async def create_payment_draft(
            self, client_id, *, doc_type, service_type, customer_creator_id, idempotency_key
        ):
            self.create_keys.append(idempotency_key)
            return {"id": "20095192", "location": f"/api/v1/clients/{client_id}/documents/20095192"}

        async def fill_payment_draft(self, client_id, document_id, *, attributes, is_favorite=None):
            self.fill_attempts += 1
            if self.fill_attempts == 1:
                raise BankingApiError(
                    400, "BANKING_VALIDATION_FAILED",
                    "Банк отклонил заполнение документа.", retryable=False,
                )
            return await super().fill_payment_draft(
                client_id, document_id, attributes=attributes, is_favorite=is_favorite
            )

    bank = RejectOnceFillBank()
    store = create_store()
    service = PaymentDraftPreparationService(bank, store)
    kwargs = {
        "client_id": CLIENT_ID,
        "session_id": "session-pay",
        "request_id": "req-fill-rejected",
        "tool_call_id": "tool-fill-rejected-stable",
        "validated_payment": payment_data(),
    }

    with pytest.raises(BankingApiError) as exc:
        run(service.prepare(**kwargs))

    assert exc.value.code == "PAYMENT_DRAFT_FILL_UNCONFIRMED"
    assert exc.value.retryable is True
    with pytest.raises(Exception):
        store.get_payment_draft("20095192")

    recovered = run(service.prepare(**kwargs))
    assert recovered["id"] == "20095192"
    assert bank.create_keys[0] == bank.create_keys[1]
    assert bank.fill_attempts == 2
    assert store.get_payment_draft("20095192").status == "pending_confirmation"
    store.close()

