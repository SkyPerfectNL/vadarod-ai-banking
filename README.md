# VADAROD AI Banking Agent

**Status:** MVP architecture v0.1. **Basis:** official task brief and supplied presentation.
Build an end-to-end simulation of an AI agent for an individual entrepreneur: natural-language request → mock banking API calls over synthetic data → multi-step workflow → result/draft → explicit human confirmation for payment-changing action → explanation and audit.

## MVP scope from the brief
1. Natural-language chat; ask for missing parameters.
2. Multi-step API chain; pass one step's result to the next.
3. Search and explain a specific transaction with date, amount, purpose and source.
4. Prepare a payment draft; show details; wait for explicit confirmation; stop on rejection or silence.
5. Numeric financial forecast from balance and known history/upcoming outflows, with assumptions and data gaps.
6. Handle API errors, empty results, ambiguity and invalid inputs.
7. Explain data, actions and reasoning.

No real bank sandbox or real-money transfer is provided or required. Use only supplied synthetic data and mock API materials. The MVP excludes multi-banking, voice-only interaction, production bank integration, real customer data and full production auth/roles.

## Safety
- Never use real customer data.
- Per the team's organiser clarification, team-generated synthetic data may be sent to the team's chosen LLM provider. Never send real customer data, live account details, credentials, API tokens, signatures or OTPs.
- Never initiate a payment-changing action without a separate explicit user confirmation.
- Show full payment details before confirmation.
- Rejection or silence means no submission.
- Do not present missing or inferred information as fact.
- Never commit secrets, tokens, signatures or unnecessary fixture data.

## Documents
- ARCHITECTURE.md — components, trust boundaries and workflows.
- API_CONTRACT.md — frontend/backend contract.
- API_MOCK_MAPPING.md — organiser mock API transcription and adapter checklist.
- DATA_MODEL.md — normalized domain model.
- TASK_ASSIGNMENTS.md — detailed work for all three team members.
- SECURITY.md — security and confirmation rules.
- DEMO_SCENARIO.md — judge-facing script.
- ACCEPTANCE_CHECKLIST.md — acceptance and negative tests.

## Important source boundary
The official brief defines behaviour and judging criteria, but not exact HTTP paths, payloads, authentication or enum values. The RAR archive contains separate API documents for balances, clients, counterparties, documents, document creation/filling/signing and statuses. The archive inventory has been inspected, but the DOCX files inside it have not yet been extracted and read. Do not invent endpoint paths or fields. Complete API_MOCK_MAPPING.md from the exact documents before implementing the adapter.

## Suggested stack (team implementation choice, not organiser requirement)
React + TypeScript + Vite; Python + FastAPI + Pydantic; SQLite for local prototype state; provider-neutral agent orchestration; isolated mock API adapter; pytest and frontend flow tests.

## Team
1. Team Lead / Frontend / Speaker.
2. AI Engineer / Agent Orchestrator.
3. Backend / Mock API / Security / Audit.

This is v0.1. Decisions not explicitly specified by the brief are labelled as implementation choices or open questions.
