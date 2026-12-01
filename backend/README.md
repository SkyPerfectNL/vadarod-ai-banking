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
to deterministic local parsing. The Backend executor currently supports only
document search and account listing. The default banking adapter fails closed
until the organiser's exact API contract is verified; tests inject synthetic
fixtures and never represent them as live bank data.

## Authentication boundary

Protected chat, payment and activity routes require a trusted identity to be established by the host authentication middleware. That middleware must validate the caller's credential and set `request.state.authenticated_client_id` before the route runs, or provide an equivalent `app.state.client_identity_resolver(request)` integration. The JSON `client_id` is retained only as a compatibility assertion and must match the authenticated identity; it is never trusted as the identity source. Requests without a trusted identity fail with HTTP 401. The current hackathon repository does not yet define or implement the organiser's authentication mechanism, so the application intentionally fails closed until the team wires one in. Do not copy an arbitrary client ID from an unverified header into this trusted state.

Payment detail, payment rejection, and activity history are scoped to the authenticated client. Foreign resources return 404. Activity queries are filtered by client ownership in SQLite.

## Persistence and payment safety

The SQLite layer stores sessions, workflows, normalized payment drafts and audit events.
Money is persisted as decimal strings. The review fingerprint is bound to the displayed
payment fields and draft version; changing a reviewed draft invalidates the fingerprint.
A single-use submission claim prevents concurrent/replayed confirmation attempts.
Audit metadata redacts sensitive fields. Banking adapter results are projected onto per-tool allowlists; unknown fields, account identifiers, IBANs, credentials and raw payloads are not forwarded to the agent/API. The LLM has no confirmation/signing tool.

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
