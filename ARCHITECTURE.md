# Architecture v0.1

## 1. Goal
Implement the required end-to-end simulation:
natural-language request → intent/slot extraction → API workflow → evidence → result or draft → explicit confirmation when required → simulated action → explanation and audit.

## 2. Component view

    FRONTEND (React)
    Chat | Clarification | Transaction card | Forecast | Payment review | Activity
                           |
                     Internal JSON API
                           |
    FASTAPI BACKEND
    API routes
      |-- Session and Workflow Service
      |-- Agent Orchestrator
      |     |-- intent and slot extraction
      |     |-- allow-listed Tool Registry
      |     |-- explanation from verified results
      |-- Domain services
      |     |-- transaction search
      |     |-- payment draft and confirmation state
      |     |-- forecast calculation
      |-- Policy and validation
      |-- Audit event writer
      |-- Banking Mock API Adapter
                           |
               Organiser's fixed mock endpoints
                           |
                Synthetic fixtures / mock responses

Cross-cutting: config/secrets, request IDs, redaction, timeouts and typed errors.

## 3. Trust boundaries
1. Frontend is untrusted. It renders state and submits user intent. It never calls the organiser API directly.
2. LLM is untrusted. It may classify intent, extract slots, choose allow-listed read/draft tools and phrase explanations. It cannot access secrets, arbitrary URLs, SQL, filesystem or final confirmation/signing tools.
3. Backend is the policy enforcement point. It validates tool arguments, owns payment state, checks confirmation, invokes permitted mock actions and writes audit events.
4. Mock API adapter is the only organiser API client. It must implement exact paths and payloads from the archive, never guessed endpoints.
5. Synthetic bank data remains restricted for this event and must not be sent to a public LLM without explicit permission.

## 4. Search workflow
1. Frontend sends a message with session ID.
2. Backend loads context and classifies intent.
3. If counterparty or period is ambiguous, ask a clarification; do not guess.
4. Orchestrator calls typed search tools.
5. Adapter calls documented mock endpoint and maps response to normalized domain model.
6. Backend returns the selected operation, source, timestamp and explanation.
7. Audit writer records intent, tool call, result and correlation IDs.

## 5. Payment workflow
1. Search for referenced previous payment or counterparty.
2. Extract details from API-returned data, not model memory.
3. Validate required fields, amount, currency, payer account and beneficiary.
4. Create/fill a draft using documented mock API operations.
5. Persist draft snapshot and fingerprint of the fields shown to user.
6. Return pending confirmation and display full payment details.
7. Wait for a separate frontend confirmation request.
8. Backend re-loads draft, checks expiry and compares current fingerprint with reviewed fingerprint.
9. Only then call documented mock sign/send operation, if organiser API and rules permit it.
10. Record outcome. Rejected, expired, changed or unconfirmed drafts must not call sign/send.

The brief describes an API action after explicit “yes”, while the presentation says electronic signing belongs to the user. Reconcile this with the exact signing API and organiser clarification. Never fabricate a signature or OTP.

## 6. Forecast workflow
Fetch current balance and relevant history/upcoming documents. Include only operations whose date, status, direction and amount are supported by source data. Calculate using Decimal.

    projected_balance = current_balance + known_inflows - known_outflows

Return equation, input values, time range, excluded/unknown data and assumptions. If future outflows are unavailable, label the result as a projection from known records, not a guarantee.

## 7. Agent design
Provider-neutral interfaces:
- LLMProvider.generate(...)
- IntentClassifier.classify(...)
- SlotExtractor.extract(...)
- ToolRegistry.execute(name, validated_args)
- WorkflowService.advance(state, tool_result)

Typed orchestrator outputs: assistant_message, clarification_request, tool_call, draft_ready, explanation or error. All tool calls pass backend validation and policy checks.

## 8. Backend modules

    backend/app/
      main.py
      api/routes/ (chat, payments, accounts, health)
      schemas/
      domain/ (entities, enums, errors)
      application/ (chat, workflow, payment, forecast services)
      agent/ (orchestrator, prompts, providers, context)
      tools/ (registry, banking tools)
      banking/ (client, adapter, mappers, config)
      security/ (policy, validation, redaction)
      audit/ (events, writer)
      repositories/ (sessions, payments)

Frontend modules: app, chat, transaction, payment-review, forecast, activity, API client and typed models.

## 9. Persistence
Persist bounded session context, workflow state, payment draft snapshot/status, confirmation result/fingerprint and structured audit events. Do not persist secrets or unnecessary raw bank payloads. SQLite is sufficient for a local hackathon prototype.

## 10. Reliability
Use explicit connect/read timeouts. Retry only safe idempotent reads. Never blindly retry create/sign/send. Use organiser idempotency support if documented; otherwise enforce an internal one-time transition/replay guard. Correlate requests, workflows and API calls. Convert upstream errors to typed internal errors; never expose tokens or stack traces.

## 11. Decisions and open questions
Implementation choices: React/TypeScript, FastAPI, normalized domain models, local persistence, provider-neutral LLM adapter, backend-owned confirmation gate.
Must be confirmed: exact API paths, auth/token flow, headers, payloads, pagination/filter semantics, document attribute enums, status values, signing mechanism and what response proves successful submission.
