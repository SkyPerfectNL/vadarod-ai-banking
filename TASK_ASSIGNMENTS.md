# Team Task Assignments

Three owners are accountable for their module, tests and integration. Agree contracts before parallel implementation.

# Role 1 — Team Lead + Frontend + Speaker

**Mission:** deliver a clear interface that makes agent actions, sources, uncertainty and payment confirmation visible.

### A. UI foundation
- Set up React + TypeScript + Vite.
- Build responsive application shell.
- Implement Chat, Activity, transaction details, forecast and payment review views.
- Add loading, empty, error, clarification and confirmation states.
- Add synthetic client selector only if multiple supplied cases are needed for demo.

### B. Chat
- Render user/assistant messages.
- Send messages to POST /api/v1/chat/messages.
- Preserve session ID during demo.
- Render needs_clarification with missing fields.
- Render progress only from real backend workflow events; never fake API activity.

### C. Result cards
- Transaction: date, amount/currency, counterparty, purpose, status and source.
- Forecast: current balance, known inflows/outflows, projected amount, period, gaps and assumptions.
- Activity: structured audit events, not merely transcript.

### D. Payment review
- Display full required payment details before confirmation.
- Clearly label draft/pending confirmation.
- Separate Confirm and Reject actions.
- Confirm calls POST /payments/{id}/confirm; reject calls POST /payments/{id}/reject.
- Disable duplicate clicks while request is in flight.
- Do not use a “yes” chat message as confirmation.
- Show exact backend/mock outcome; do not overstate it.

### E. Presentation
- Tell story: user pain → agent workflow → evidence → safe confirmation → explainability.
- Prepare backup recording/screenshots if live API is unstable.
- Prepare architecture diagram and state that all data/actions are simulated.

**Deliverables:** runnable frontend, typed API client matching API_CONTRACT.md, main demo flow, error states, presenter script, backup plan and tests.

**Definition of done:** demo works without developer tools; payment cannot be confirmed through ordinary chat; details visible before confirm; errors are understandable; UI never claims success before backend confirms it.

---

# Role 2 — AI Engineer / Agent Orchestrator

**Mission:** implement a genuine multi-step agent that uses mock API tools and explains evidence.

### A. Provider boundary
- Define provider-neutral LLM interface.
- Implement local/approved model only.
- Make provider/model configurable.
- Prevent bank data from reaching public LLM without explicit organiser permission.
- Add deterministic fallback for core intent/slot extraction if model unavailable.

### B. Intent and slots
Support at least search_transaction, prepare_repeat_payment, financial_forecast and explain_last_action.
Extract candidate slots: counterparty, amount, currency, period, account and purpose. Never silently fill missing financial fields.

### C. Conversation context
- Persist intent and collected slots across clarification turns.
- Track current workflow and pending question.
- Prevent unrelated messages from being mistaken for confirmation.
- Ask focused questions when incomplete/ambiguous.

### D. Tool calling
Use only backend-registered typed tools. Suggested internal names:
get_client_profile, list_accounts, get_account_balance, search_counterparties, search_documents, get_document, create_payment_draft, fill_payment_draft, get_document_status.
Agree schemas with Backend Engineer.
**LLM must not have confirm_payment, sign_document or submit_payment tools.**

### E. Multi-step workflows
1. Search → identify missing counterparty/period → call search → filter → present a specific result with source.
2. Repeat payment → find prior document → resolve counterparty/account → validate fields → create/fill draft → return for review.
3. Forecast → fetch balance and known operations → calculate from verified values → explain assumptions and data gaps.

A tool result must be passed into the next step. Do not answer with values not returned by tools or explicitly supplied by user.

### F. Explainability and errors
- Maintain workflow trace with tool names, safe inputs, outputs/source IDs and timestamps.
- Explain why clarification was required.
- Explain what failed and what was not completed on API 500/timeout.
- Explain empty search and offer narrower/alternative query.
- Separate facts, calculations, assumptions and unknowns.

**Deliverables:** orchestrator, intent/slot schemas, prompts, tool registry integration, three workflows, tests for multi-turn context/empty/ambiguity/failure, explanation payload.

**Definition of done:** real sequence of mock API tool calls; no invented data; asks for missing mandatory parameters; cannot trigger final confirmation/signing; explanation reconstructable from tool results/audit events.

---

# Role 3 — Backend / Mock API / Security / Audit Engineer

**Mission:** own backend as trusted policy boundary, integrate exact organiser mock API and gate payment submission.

### A. FastAPI foundation
- FastAPI app, Pydantic schemas, config and route structure.
- request_id correlation and common error envelope.
- session/workflow persistence and health endpoint.
- secrets only in environment config.

### B. Transcribe and implement organiser API
Before coding, transcribe exact endpoints from RAR DOCX specs into API_MOCK_MAPPING.md:
client profile; balances/accounts; counterparties; documents/search; create; fill; sign/send; statuses.
Record exact method, path, headers, auth, payload, response, enum values and errors.
Implement one adapter/client and normalized mappers. Use fixtures locally. Do not commit credentials or unnecessary fixture data.

### C. Domain validation
- Decimal for money.
- Positive amount and supported currency.
- Payer account belongs to active synthetic client.
- Beneficiary resolved from supplied counterparty data.
- Mandatory fields and document state transitions validated.
- Ambiguous/incomplete payment data rejected or clarified.

### D. Payment state machine
Internal states: draft → pending_confirmation → submitted_in_simulation; terminal alternatives rejected, expired, submission_failed, cancelled.
- Draft create/fill does not submit.
- Confirmation is separate endpoint.
- Confirmation matches reviewed fingerprint.
- Expired/modified drafts cannot use old confirmation.
- Rejection/silence do not submit.
- Duplicate confirmation cannot duplicate API submission.
- Only this service calls documented sign/send operation.
- Never fabricate electronic signature or OTP.

### E. Forecast
- Fetch balance and relevant documents.
- Determine direction/date/status only from documented fields.
- Calculate with Decimal.
- Return included source IDs and excluded records/reasons.
- State assumptions and data gaps.
- Never promise forecast is guaranteed.

### F. Audit and errors
- Structured event writer.
- Log tool calls/results, confirmation and submission outcomes.
- Redact account/tax IDs and secrets.
- Map API 500, timeout, empty result and validation failures to stable error codes.
- Retry only safe reads automatically.

**Deliverables:** FastAPI backend, exact mock API adapter/mapping, payment state machine and confirmation gate, forecast service, audit log, unit/integration tests.

**Definition of done:** routes match API_CONTRACT.md; adapter matches actual organiser docs; LLM cannot access sign/send; rejection/silence/expiry/stale fingerprint/replay cannot submit; all important actions auditable.

---

# Shared integration protocol
1. Freeze request/response schemas before parallel feature work.
2. Backend owner maintains API_CONTRACT.md; frontend and AI owners review changes.
3. Each owner works on own feature branch and opens PR.
4. No direct commits to main except agreed emergency coordination.
5. Every PR includes tests and manual test note.
6. Integrate continuously: get one end-to-end path working early, then expand.
7. Never merge code that claims success without verified mock API result.

Suggested branches:
- feat/frontend-chat-review
- feat/agent-orchestrator
- feat/backend-mock-adapter

First milestone: chat message → deterministic intent → one mock API read → source-backed result card.
