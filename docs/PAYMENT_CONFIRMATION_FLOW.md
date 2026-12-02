# Payment draft confirmation flow

## State machine

1. The agent collects recipient, positive amount, supported currency, payer account suffix and purpose.
2. Before any bank write, it shows the user a review summary and waits for an explicit `да` or `нет`.
3. Backend independently verifies the persisted one-time approval state, the explicit affirmative message and the matching `payment_attempt_id` before allowing `CREATE_PAYMENT_DRAFT`. The `ToolExecutor` also denies payment creation unless Backend passes its internal authorization flag.
4. An affirmative answer creates and fills a bank draft through the Backend payment service. It does not sign or submit it.
5. If the bank confirms POST/PATCH but local SQLite persistence fails, Backend returns a retryable `PAYMENT_DRAFT_LOCAL_PERSIST_FAILED`. The session retains the same payment attempt id; retry replays the same bank idempotency key and can persist the already-created document.
6. If the bank result is ambiguous, the session retains an unresolved-operation lock. The user can say `повторить`; the next call reuses the same tool-call id and therefore the same idempotency key.
7. Saying `нет` while an operation is unresolved only declines an automatic retry. It does not cancel a request that may already have reached the bank. The attempt id and lock remain; a new payment is blocked until recovery with the same key or operator reconciliation.
8. A repeated `да` after approval does not create another draft. A new payment request cannot bypass an unresolved ambiguous write.

## Privacy and validation

- Banking conversations and clarification turns are handled by the deterministic local parser, not the public LLM provider.
- Ask only for the last four digits of the payer account. The banking adapter resolves them against accounts belonging to the authenticated client and rejects ambiguous matches.
- If a full IBAN is supplied anyway, the AI context stores only its last four digits. Full IBANs must not be included in agent responses, audit metadata or session context.
- Backend independently validates authenticated client ownership, payer account ownership, exact counterparty matching, amount, currency and purpose.
- Audit events store the tool-call id and safe lifecycle metadata, not raw user text or bank identifiers.
- The idempotency key is derived from the authenticated client, session and stable payment-attempt tool-call id.

## Status meanings

- `needs_clarification`: a required field is missing or invalid.
- `awaiting_confirmation` with `required_fields=["payment_confirmation"]`: explicit user approval is needed before draft creation.
- `awaiting_recovery_decision` with `required_fields=["payment_retry"]`: an earlier bank write is unresolved; `повторить` retries with the same idempotency key. `нет` does not unlock a new payment.
- `processing`: the Backend is preparing the draft.
- `draft_review_required` with payment draft data: a draft exists and must be reviewed in the protected interface; it is not signed or submitted.
- `failed` with a retryable ambiguous result: the attempt id remains stored and a new payment is blocked until recovery or reconciliation.

The confirmation is only permission to create a draft. It is not permission to sign, confirm or send a payment. Those operations remain disabled and require a separate protected flow. A successful draft preparation is a separate `draft_review_required` state, not another confirmation prompt.

## Test coverage

The tests cover field collection, masked account display, full-IBAN suffix reduction, explicit approval, backend rejection of forged tool calls, local-persistence recovery with the same idempotency key, non-cancellable ambiguous attempts, retry blocking, and distinct consent/recovery/draft-review statuses.
