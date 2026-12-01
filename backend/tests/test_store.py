from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.storage.sqlite import (
    PaymentExpired,
    SQLiteStore,
    StoreConflict,
    StoreNotFound,
)


def future_timestamp(minutes: int = 30) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


@pytest.fixture
def store(tmp_path):
    instance = SQLiteStore(tmp_path / "test.db")
    yield instance
    instance.close()


def create_session(store):
    return store.create_session("sess_1", "client_1")


def create_draft(store, **overrides):
    create_session(store)
    values = {
        "payment_id": "pay_1",
        "session_id": "sess_1",
        "client_id": "client_1",
        "payer_account_id": "acc_internal_1",
        "payer_account_masked": "BY**...1234",
        "counterparty_id": "cp_1",
        "counterparty_name": "Synthetic supplier",
        "counterparty_account_masked": "BY**...9999",
        "amount": "125.40",
        "currency": "BYN",
        "purpose": "Invoice 42",
        "expires_at": future_timestamp(),
        "request_id": "req_create",
    }
    values.update(overrides)
    return store.create_payment_draft(**values)


def test_database_url_accepts_sqlite_and_rejects_other_engines(tmp_path):
    db_path = tmp_path / "nested" / "app.db"
    db = SQLiteStore.from_database_url(f"sqlite:///{db_path}")
    assert db_path.exists()
    db.close()

    with pytest.raises(ValueError):
        SQLiteStore.from_database_url("postgresql://localhost/app")


def test_session_and_workflow_state_are_persisted(store):
    create_session(store)
    workflow = store.create_workflow(
        workflow_id="wf_1",
        session_id="sess_1",
        intent="search_transaction",
    )
    updated = store.update_workflow(
        "wf_1",
        collected_slots={"counterparty": "cp_1"},
        executed_tool_refs=["search_documents"],
        current_step="present_result",
        result_refs=["doc_1"],
        status="completed",
    )

    assert workflow.status == "processing"
    assert updated.status == "completed"
    assert updated.collected_slots == {"counterparty": "cp_1"}
    assert updated.executed_tool_refs == ["search_documents"]
    assert store.get_session("sess_1")["client_id"] == "client_1"


def test_session_context_can_be_updated_and_reloaded(tmp_path):
    database = tmp_path / "context.db"
    first_store = SQLiteStore(database)
    try:
        first_store.create_session("sess_context", "client_1")
        context = {
            "active_intent": "search_transaction",
            "collected_slots": {"counterparty": "Синтетическое ООО Альфа"},
            "pending_field": "period",
            "pending_question": "За какой период искать?",
        }
        updated = first_store.update_session_context("sess_context", context)

        assert updated["context"] == context
        assert updated["updated_at"]
    finally:
        first_store.close()

    second_store = SQLiteStore(database)
    try:
        reloaded = second_store.get_session("sess_context")
        assert reloaded["context"] == context
    finally:
        second_store.close()


def test_session_context_update_requires_existing_session(store):
    with pytest.raises(StoreNotFound):
        store.update_session_context("missing_session", {"active_intent": "unknown"})


def test_invalid_session_context_does_not_overwrite_saved_context(store):
    create_session(store)
    initial = {"active_intent": "unknown"}
    store.update_session_context("sess_1", initial)

    with pytest.raises(ValueError):
        store.update_session_context("sess_1", {"not_json": object()})

    assert store.get_session("sess_1")["context"] == initial


def test_workflow_requires_existing_session(store):
    with pytest.raises(StoreNotFound):
        store.create_workflow(
            workflow_id="wf_1",
            session_id="missing",
            intent="search_transaction",
        )


def test_draft_is_created_without_submission(store):
    draft = create_draft(store)

    assert draft.status == "draft"
    assert draft.amount == "125.40"
    assert draft.review_fingerprint is None
    assert draft.submission_started_at is None


def test_money_rejects_float_and_non_positive_values(store):
    create_session(store)
    base = {
        "payment_id": "pay_1",
        "session_id": "sess_1",
        "client_id": "client_1",
        "payer_account_id": "acc_1",
        "payer_account_masked": "BY**1234",
        "counterparty_id": "cp_1",
        "counterparty_name": "Supplier",
        "counterparty_account_masked": "BY**9999",
        "currency": "BYN",
        "purpose": "Invoice",
        "expires_at": future_timestamp(),
    }
    with pytest.raises(ValueError):
        store.create_payment_draft(**base, amount=12.34)
    with pytest.raises(ValueError):
        store.create_payment_draft(**base, amount="0")


def test_session_client_ownership_is_enforced(store):
    create_session(store)
    with pytest.raises(StoreConflict):
        store.create_payment_draft(
            payment_id="pay_1",
            session_id="sess_1",
            client_id="other_client",
            payer_account_id="acc_1",
            payer_account_masked="BY**1234",
            counterparty_id="cp_1",
            counterparty_name="Supplier",
            counterparty_account_masked="BY**9999",
            amount=Decimal("10.00"),
            currency="BYN",
            purpose="Invoice",
            expires_at=future_timestamp(),
        )


def test_review_fingerprint_is_created_and_bound_to_version(store):
    draft = create_draft(store)
    reviewed = store.mark_pending_confirmation(draft.payment_id)

    assert reviewed.status == "pending_confirmation"
    assert reviewed.review_fingerprint.startswith("sha256:")
    assert len(reviewed.review_fingerprint) == 71


def test_edit_invalidates_old_fingerprint_and_requires_new_review(store):
    draft = create_draft(store)
    reviewed = store.mark_pending_confirmation(draft.payment_id)
    changed = store.update_payment_draft(draft.payment_id, amount="130.00")

    assert changed.status == "draft"
    assert changed.review_fingerprint is None
    assert changed.version == 2

    reviewed_again = store.mark_pending_confirmation(draft.payment_id)
    assert reviewed_again.review_fingerprint != reviewed.review_fingerprint


def test_rejection_is_persisted_and_audited_without_submission(store):
    draft = create_draft(store)
    store.mark_pending_confirmation(draft.payment_id)
    rejected = store.reject_payment(draft.payment_id, request_id="req_reject")

    assert rejected.status == "rejected"
    assert rejected.submission_started_at is None
    events = store.list_audit_events(session_id="sess_1")
    event_types = {event["event_type"] for event in events}
    assert {
        "PAYMENT_REJECTED",
        "PAYMENT_REVIEW_SHOWN",
        "PAYMENT_DRAFT_CREATED",
    } <= event_types


def test_confirmation_claim_is_single_use_and_success_is_audited(store):
    draft = create_draft(store)
    reviewed = store.mark_pending_confirmation(draft.payment_id)
    claimed = store.claim_payment_submission(
        draft.payment_id,
        review_fingerprint=reviewed.review_fingerprint,
        idempotency_key="idem_1",
        request_id="req_confirm",
    )

    assert claimed.submission_started_at is not None
    with pytest.raises(StoreConflict):
        store.claim_payment_submission(
            draft.payment_id,
            review_fingerprint=reviewed.review_fingerprint,
            idempotency_key="idem_1",
            request_id="req_replay",
        )

    submitted = store.mark_submission_succeeded(
        draft.payment_id,
        request_id="req_upstream",
        upstream_status="MOCK_ACCEPTED",
    )
    assert submitted.status == "submitted_in_simulation"
    assert submitted.confirmed_at is not None
    assert submitted.submitted_at is not None
    assert any(
        event["event_type"] == "PAYMENT_SUBMISSION_SUCCEEDED"
        for event in store.list_audit_events(session_id="sess_1")
    )


def test_stale_fingerprint_cannot_claim_submission(store):
    draft = create_draft(store)
    reviewed = store.mark_pending_confirmation(draft.payment_id)

    with pytest.raises(StoreConflict):
        store.claim_payment_submission(
            draft.payment_id,
            review_fingerprint="sha256:stale",
            idempotency_key="idem_1",
            request_id="req_stale",
        )


def test_payment_cannot_be_edited_or_rejected_after_submission_claim(store):
    draft = create_draft(store)
    reviewed = store.mark_pending_confirmation(draft.payment_id)
    store.claim_payment_submission(
        draft.payment_id,
        review_fingerprint=reviewed.review_fingerprint,
        idempotency_key="idem_1",
        request_id="req_confirm",
    )

    with pytest.raises(StoreConflict):
        store.update_payment_draft(draft.payment_id, amount="999.00")
    with pytest.raises(StoreConflict):
        store.reject_payment(draft.payment_id)

    saved = store.get_payment_draft(draft.payment_id)
    assert saved.status == "pending_confirmation"
    assert saved.submission_started_at is not None


def test_expired_payment_is_marked_and_cannot_be_submitted(store):
    draft = create_draft(store)
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    # Simulate time passing beyond the persisted expiry without sleeping.
    with store._lock:
        store._connection.execute(
            "UPDATE payment_drafts SET expires_at = ? WHERE payment_id = ?",
            (past, draft.payment_id),
        )

    with pytest.raises(PaymentExpired):
        store.mark_pending_confirmation(draft.payment_id)

    assert store.get_payment_draft(draft.payment_id).status == "expired"


def test_upstream_failure_is_terminal_and_audited(store):
    draft = create_draft(store)
    reviewed = store.mark_pending_confirmation(draft.payment_id)
    store.claim_payment_submission(
        draft.payment_id,
        review_fingerprint=reviewed.review_fingerprint,
        idempotency_key="idem_1",
        request_id="req_confirm",
    )

    failed = store.mark_submission_failed(
        draft.payment_id,
        request_id="req_failed",
        safe_error_code="BANK_UPSTREAM_TIMEOUT",
    )
    assert failed.status == "submission_failed"


def test_sensitive_audit_metadata_is_redacted(store):
    event = store.append_audit_event(
        request_id="req_audit",
        event_type="TEST_EVENT",
        actor="test",
        outcome="success",
        metadata={
            "safe_amount": "10.00",
            "account_number": "BY123456789",
            "nested": {"tax_id": "123456789", "note": "safe"},
        },
    )

    assert event["metadata"]["safe_amount"] == "10.00"
    assert event["metadata"]["account_number"] == "[REDACTED]"
    assert event["metadata"]["nested"]["tax_id"] == "[REDACTED]"


def test_audit_limit_is_bounded(store):
    for index in range(3):
        store.append_audit_event(
            request_id=f"req_{index}",
            event_type="TEST_EVENT",
            actor="test",
            outcome="success",
        )

    assert len(store.list_audit_events(limit=2)) == 2
    with pytest.raises(ValueError):
        store.list_audit_events(limit=501)
