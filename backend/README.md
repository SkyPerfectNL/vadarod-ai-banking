# Backend

## Local setup

Run from this directory:

    python -m venv .venv
    source .venv/bin/activate
    pip install -e "../ai"
    pip install -e ".[dev]"
    uvicorn app.main:app --reload --port 8000

Swagger: http://localhost:8000/docs

The application uses SQLite by default at `./vadarod.db`. Override the location with
`DATABASE_URL=sqlite:///./vadarod.db`. The database file must remain local and must
not be committed.

## Current API surface

- `GET /api/v1/health` — backend and integration readiness.
- `POST /api/v1/chat/sessions` — create a persisted session.
- `POST /api/v1/chat/messages` — call the AI Orchestrator, persist its context, and execute Backend-allow-listed tools.
- `GET /api/v1/payments/{payment_id}` — read a stored draft with masked account details.
- `POST /api/v1/payments/{payment_id}/reject` — persist user rejection of an existing draft.
- `GET /api/v1/activity?session_id=...` — read structured audit events.
- `POST /api/v1/payments/{payment_id}/confirm` — deliberately disabled (501) until the official sign/send contract and full human-confirmation workflow are integrated.

All API errors use the common error envelope and responses carry an `X-Request-ID`
correlation header. The AI Orchestrator uses the configured provider when available and falls back
to deterministic local parsing. The Backend executor supports the read-only organiser operations registered in
the AI ToolRegistry: client profile, account list/balance, counterparty search,
document search and document/status lookup. Configure `BANKING_API_BASE_URL`
and `BANKING_API_TOKEN` to enable the HTTP adapter. Without both settings the
adapter fails closed. The exact endpoint and payload mapping is documented in
`API_MOCK_MAPPING.md`.

Payment creation/fill methods are present in the adapter port, but they are not
yet exposed as an AI tool. The organiser specification's example values for
payment type, urgency, charges type and creator identity are not universal
defaults; the app must obtain those from an authorized user/role mapping and
validated form fields before enabling draft creation. Signing/submission is
not implemented and remains outside the AI allow-list.

## Persistence and payment safety

The SQLite layer stores sessions, workflows, normalized payment drafts and audit events.
Money is persisted as decimal strings. The review fingerprint is bound to the displayed
payment fields and draft version; changing a reviewed draft invalidates the fingerprint.
A single-use submission claim prevents concurrent/replayed confirmation attempts.
Audit metadata redacts sensitive fields. The LLM has no confirmation/signing tool.

The persistence layer is unit-tested but organiser-specific bank HTTP requests are not
implemented yet.

## Tests

From this directory:

    python -m pytest -q

GitHub Actions runs this suite for backend pull requests.

## Blocking input

Do not implement organiser HTTP calls until the exact eight API specification DOCX files
are available and transcribed into the repository's `API_MOCK_MAPPING.md`. The current
repository includes only the archive inventory, not the DOCX contents. In particular,
do not guess paths, methods, headers, payload properties, status enums or signing data.
