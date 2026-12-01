# Domain Data Model v0.1

These are normalized internal models. Map the organiser's actual JSON payloads into them; do not assume the mock API uses these field names.

## Money
- amount: Decimal internally; decimal string at JSON boundaries, e.g. "480.00".
- currency: string validated against supplied fixture values / ISO code.
- Never use float for money.

## ClientProfile
- client_id: synthetic identifier from supplied fixtures.
- display_name: synthetic display name.
- tax_id: synthetic only; avoid showing unless needed.
- accounts: loaded through mock API.

## Account
- account_id: internal stable ID.
- account_number: sensitive; never expose in full.
- currency: from fixture.
- balance / available_balance: only if API provides it.
- source: API operation label.
- fetched_at: retrieval timestamp.

## Counterparty
- counterparty_id, name, optional synthetic tax_id, bank_code and account_number.
- Keep account/tax identifiers masked in UI/logs unless full details are required for the pre-confirmation review.

## TransactionDocument
- document_id, date, optional amount, currency, optional direction (inflow/outflow/unknown), optional counterparty, purpose, source status, source label and fetched_at.
- Preserve unknown source statuses; map only verified values.

## PaymentDraft
- payment_id, source_document_id, client_id, payer_account_id, counterparty_id, amount, purpose, internal status, review_fingerprint, created_at, expires_at, optional confirmed_at and submitted_at, optional source document ID.
- Internal states: draft, pending_confirmation, rejected, expired, submitted_in_simulation, submission_failed, cancelled.
- Do not present internal states as organiser API statuses.

## ForecastResult
- current_balance, known_inflows, known_outflows, projected_balance.
- period_start, period_end.
- included_document_ids, excluded_document_ids with reasons.
- assumptions, data_gaps and calculated_at.

## Session and workflow
Session stores synthetic client context, bounded messages, current workflow ID and pending clarification slots. Workflow stores intent, collected slots, executed tool references, current step, result references and terminal status. Avoid storing entire raw bank payloads in the chat transcript.
