# Backend

## Local setup

Run from this directory:

    python -m venv .venv
    source .venv/bin/activate
    pip install -e "../ai"
    pip install -e ".[dev]"
    uvicorn app.main:app --reload --port 8000

Swagger: http://localhost:8000/docs

The application uses SQLite by default at `./vadarod.db`. Override the location
with `DATABASE_URL=sqlite:///./vadarod.db`. The database file must remain local
and must not be committed.

## Banking Mock API

The backend connects to the organiser's Banking Mock API through
`app/banking/http_adapter.py`. Configure `BANKING_API_BASE_URL` (HTTPS) and
`BANKING_API_TOKEN` (JWT). Optionally set `BANKING_API_TIMEOUT_SECONDS`
(default 10, maximum 30).

Without valid configuration the backend fails closed and sends no banking
request. The adapter sends `Authorization: Bearer …` and a UUID
`X-Request-ID` with each call.

Supported read operations: client profile, owned account list, account balance,
counterparty search, document search, document lookup and document status.
The adapter also implements bank-side draft creation (`POST`) and draft field
updates (`PATCH`). A Backend-owned `PaymentDraftPreparationService` resolves
the payer account and the exact counterparty from authenticated-client bank
data, creates and fills a `PAYDOCBY` draft, then persists a normalized local
review record. The draft is returned as `awaiting_confirmation`; this is a
review state only and does not sign, submit or execute the payment.

Payment draft creation is fail-closed unless all server-side values are set:
`BANKING_CUSTOMER_CREATOR_ID`, `BANKING_SERVICE_TYPE`,
`BANKING_PAYMENT_TYPE`, `BANKING_PAYMENT_URGENCY`,
`BANKING_CHARGES_TYPE` and `BANKING_COUNTERPARTY_BANK_COUNTRY_CODE`.
`BANKING_PAYMENT_DRAFT_TTL_MINUTES` is optional (default 15; allowed 1–60).
Do not take these configuration values from user or LLM input. The demo adapter
remains read-only and refuses payment preparation.

Full payer/beneficiary IBANs and the beneficiary UNP are sent only inside the
adapter's organiser API calls. SQLite persists masked account values only; tool
results and audit events never contain full account numbers or UNP values.
Draft POST is not automatically retried after timeout because the organiser may
already have created the document; the idempotency key is stable for the same
tool call and ambiguous outcomes require reconciliation.

Signing/submission is not implemented or exposed. The `sign` operation requires
a real user-provided OTP or cryptographic signature and remains disabled behind
the separate human-confirmation boundary. Exact organiser request/response
mappings are recorded in the root `API_MOCK_MAPPING.md`.

## Current API surface

- `GET /api/v1/health` — backend and banking adapter readiness.
- `GET /api/v1/accounts` — list only masked accounts for the trusted authenticated client; rejects unmasked or cross-client adapter data.
- `POST /api/v1/chat/sessions` — create a persisted session.
- `POST /api/v1/chat/messages` — call the AI Orchestrator, persist its context
  and workflow id, and execute Backend-allow-listed tools.
- `GET /api/v1/payments/{payment_id}` — read a stored draft with masked account details.
- `POST /api/v1/payments/{payment_id}/reject` — persist user rejection of a draft.
- `GET /api/v1/activity?session_id=...` — read structured audit events.
- `POST /api/v1/payments/{payment_id}/confirm` — deliberately disabled (501).
- Internal Backend tool capability: prepare a payment draft after the approved
  Orchestrator flow emits a validated create-draft tool call. This is not a
  direct frontend-to-bank proxy route.

## Persistence and payment safety

The SQLite layer stores sessions, workflows, normalized payment drafts and
audit events. Money is persisted as decimal strings. The review fingerprint is
bound to the displayed payment fields and draft version; changing a reviewed
draft invalidates the fingerprint. A single-use submission claim prevents
concurrent/replayed confirmation attempts. Audit metadata redacts sensitive
fields. The LLM has no payment-confirmation, signing or submission tool. The current
`POST /api/v1/payments/{payment_id}/confirm` remains disabled (501); the stored
review fingerprint and expiry are prepared for a future separately approved
human-signature flow.

## Tests

From this directory:

    python -m pytest -q

GitHub Actions runs this suite for backend pull requests.


## Trusted identity and workflow ownership

Protected chat, activity and payment-resource routes require the host application
to validate the user's credential and populate
`request.state.authenticated_client_id` or provide
`app.state.client_identity_resolver(request)`. The JSON `client_id` field
is only a compatibility assertion; it never authenticates the caller. Until the
host auth layer is configured, protected routes return `401`. Tests use an
explicitly injected test-only resolver and do not add a production header-based
authentication mechanism.

Existing workflows are resumed only in their original session and for the same
intent. Foreign or mismatched workflow IDs fail closed.


## Local full-stack demonstration

For the React UI, persistent AI sessions, local-only demo authentication and
synthetic banking records, follow the repository-root **DEMO_QUICKSTART.md**.
Start the complete stack with `./scripts/run-demo.sh`. This mode is restricted
to `APP_ENV=development|demo`, uses a per-run bearer token, and must never be
enabled in production. The demo adapter does not call the organiser's Banking
Mock API. Payment preparation is preview-only; submission remains disabled.
