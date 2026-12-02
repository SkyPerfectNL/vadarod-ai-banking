# Internal API Contract v0.1

This defines the team's **frontend ↔ backend API**, not the organiser's mock banking API. Exact organiser endpoints belong in API_MOCK_MAPPING.md after reading the archive specifications.

Base path: /api/v1. Content-Type: application/json. Timestamps: ISO 8601 UTC. Money: decimal strings, never float. IDs: opaque strings.

## Common error envelope

    {
      "error": {
        "code": "UPSTREAM_TIMEOUT",
        "message": "Не удалось получить данные из банковского сервиса.",
        "retryable": true,
        "request_id": "req_123",
        "details": null
      }
    }

Never expose stack traces, access tokens, raw upstream headers or secrets.

## POST /chat/messages
Request:

    {
      "session_id": "sess_123",
      "message": "Найди последний платёж поставщику Альфа",
      "client_id": "synthetic-client-01"
    }

Response for completed transaction search:

    {
      "session_id": "sess_123",
      "message_id": "msg_456",
      "status": "completed",
      "assistant_message": "Нашёл платёж от 2026-11-12 на 480.00 BYN.",
      "data": {
        "type": "transaction",
        "transaction": {
          "id": "doc_789",
          "date": "2026-11-12",
          "amount": "480.00",
          "currency": "BYN",
          "counterparty_name": "Синтетическое ООО Альфа",
          "purpose": "Оплата поставки",
          "source": "mock_api.documents.search"
        }
      },
      "required_fields": [],
      "workflow_id": "wf_123",
      "request_id": "req_123"
    }

Allowed status values: completed, needs_clarification, awaiting_confirmation, failed, processing.

Clarification response:

    {
      "session_id": "sess_123",
      "message_id": "msg_457",
      "status": "needs_clarification",
      "assistant_message": "Уточните, пожалуйста, сумму и получателя.",
      "data": null,
      "required_fields": ["amount", "counterparty"],
      "workflow_id": "wf_124",
      "request_id": "req_124"
    }

Payment draft response:

    {
      "session_id": "sess_123",
      "message_id": "msg_458",
      "status": "awaiting_confirmation",
      "assistant_message": "Черновик подготовлен. Проверьте реквизиты и подтвердите действие.",
      "data": {
        "type": "payment_draft",
        "payment": {
          "id": "pay_123",
          "status": "pending_confirmation",
          "amount": "480.00",
          "currency": "BYN",
          "counterparty_name": "Синтетическое ООО Альфа",
          "counterparty_account_masked": "BY**...1234",
          "payer_account_masked": "BY**...9876",
          "purpose": "Оплата поставки",
          "review_fingerprint": "sha256:...",
          "expires_at": "2026-12-01T12:30:00Z"
        }
      },
      "required_fields": [],
      "workflow_id": "wf_125",
      "request_id": "req_125"
    }

## POST /payments/{payment_id}/confirm
This is a separate human action, never an LLM tool. Invoke only from an explicit UI confirmation.

Request:

    {
      "review_fingerprint": "sha256:...",
      "confirmation_phrase": "CONFIRM"
    }

Response (adapt status to actual documented mock API result):

    {
      "payment_id": "pay_123",
      "status": "submitted_in_simulation",
      "message": "Подтверждение принято. Результат симуляции получен.",
      "audit_event_id": "evt_123",
      "request_id": "req_126"
    }

Do not claim execution if API only creates, signs or queues a document.

## POST /payments/{payment_id}/reject
Request: {"reason": "user_rejected"}
Response:

    {
      "payment_id": "pay_123",
      "status": "rejected",
      "message": "Черновик отклонён. Отправка не выполнялась.",
      "audit_event_id": "evt_124"
    }

## GET /payments/{payment_id}
Returns current draft/payment state and safe-to-display details. No side effects.

## GET /accounts
Returns accounts for the trusted authenticated client only. The client identity is resolved by host authentication middleware; no client_id query/body override is accepted. IBANs are always masked.

Response:

    {
      "accounts": [
        {
          "accountNumber": "BY**...0011",
          "accountSuffix": "0011",
          "clientId": 2000000021
        }
      ],
      "request_id": "req_123"
    }

Backend validates every returned row and rejects a full IBAN or an account associated with a different client. The structured audit event records only the account count, never account numbers. Frontend never calls organiser API directly.

## GET /activity?session_id=...
Returns structured audit events, not just chat transcript.

## POST /chat/sessions
Optional explicit session creation. Request: {"client_id":"synthetic-client-01"}. Response: {"session_id":"sess_123","created_at":"2026-12-01T10:00:00Z"}.

## Contract rules
- Validate every request/response with Pydantic/Zod.
- Reject unknown fields for sensitive payment operations.
- Money is a decimal string parsed with Decimal.
- Error codes are stable identifiers.
- Every response carries request_id; workflow responses also carry workflow_id.
- A chat message may create a draft but never confirm/sign/send it.
- Confirmation is bound to the exact reviewed details. If a relevant field changes, invalidate fingerprint and request review again.
- Silence, timeout, rejection, expiry or fingerprint mismatch must not call sign/send.
- This is the team's internal contract; align changes across frontend/backend before merging.
