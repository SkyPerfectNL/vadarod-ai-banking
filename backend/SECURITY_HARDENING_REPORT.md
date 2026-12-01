# Backend/Security hardening report

## Scope

This report covers the Backend/Security findings identified while reviewing PR #5. Changes are isolated to `backend/` and its documentation/tests. No Frontend or AI source files were changed.

## Findings and remediation

### 1. Client identity was controlled by the request body

**Before:** chat requests could create a session using `payload.client_id`; subsequent ownership checks compared two values supplied by the same caller. This was not authentication.

**Remediation:**
- Added `app/core/identity.py` as a fail-closed identity boundary.
- Protected chat session creation, chat messages, payment detail/rejection, and activity history now require a client identity supplied by trusted authentication middleware or a trusted resolver.
- `client_id` in JSON is only a compatibility assertion and must match the authenticated identity.
- Chat no longer auto-creates sessions from a client-supplied session/client pair.
- Cross-client resources return 404; activity history is filtered by authenticated client in SQLite.

### 2. Banking adapter output was forwarded without a field boundary

**Before:** arbitrary adapter dictionaries could pass through `ToolResult` and appear in API responses.

**Remediation:**
- Added operation-specific field allowlists for document search and account listing.
- Each returned row must be an object with a valid identifier.
- Unknown fields, account numbers, IBANs, raw payloads, and other unapproved values are omitted.
- Nested/non-scalar values and oversized strings in approved fields fail closed.

### 3. Additional resource-scope gap

Payment detail, payment rejection, and activity history now enforce the same authenticated client ownership boundary rather than relying on resource IDs alone.

## Verification

- Added `backend/tests/test_security_boundaries.py` covering missing identity, spoofed client IDs, non-existent sessions, cross-client payment access/rejection, activity isolation, and adapter field filtering.
- Updated existing API/integration tests to inject a trusted test identity provider. The test header is test-only and is not an accepted production identity source.
- GitHub Actions on PR #6:
  - Backend tests: **success**.
  - AI tests: **success**.

## Required team integration / open dependency

The repository still does not define the actual authentication mechanism (JWT, organiser identity gateway, signed session, etc.). This patch deliberately does not invent one. Before protected endpoints are used by the real client, the team must connect the approved authentication layer so that it validates credentials and sets `request.state.authenticated_client_id`, or provides an equivalent trusted `app.state.client_identity_resolver(request)`.

**Do not** populate the trusted identity from an unverified header or from the JSON `client_id`. Until the trusted identity provider is wired, protected endpoints correctly return HTTP 401.

## Payment safety unchanged

AI tool allowlist still contains only document search and account listing. Payment confirmation remains disabled (501); this work does not enable signing, confirmation, or submission.
