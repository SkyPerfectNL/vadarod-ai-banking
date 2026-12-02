# Payment draft confirmation flow

## State machine

1. The agent collects recipient, positive amount, supported currency, payer account suffix and purpose.
2. Before any bank write, it shows the user a review summary and waits for an explicit `да` or `нет`.
3. An affirmative answer creates and fills a bank draft through the Backend payment service. It does not sign or submit it.
4. If the result is ambiguous because of a retryable backend/API failure, the session stores the payment attempt identifier. The user can say `повторить`; the next call reuses the same tool-call id and therefore the same idempotency key.
5. A repeated `да` after approval does not create another draft. A new payment request cannot bypass an unresolved ambiguous write.

## Privacy and validation

- Banking conversations and clarification turns are handled by the deterministic local parser, not the public LLM provider.
- Ask only for the last four digits of the payer account. The banking adapter resolves them against accounts belonging to the authenticated client and rejects ambiguous matches.
- If a full IBAN is supplied anyway, the AI context stores only its last four digits. Full IBANs must not be included in agent responses, audit metadata or session context.
- Backend independently validates authenticated client ownership, payer account ownership, exact counterparty matching, amount, currency and purpose.
- Audit events store the tool-call id and safe lifecycle metadata, not raw user text or bank identifiers.
- The idempotency key is derived from the authenticated client, session and stable payment-attempt tool-call id.

## Status meanings

- `needs_clarification`: a required field is missing or invalid.
- `awaiting_confirmation` with `required_fields=["payment_confirmation"]`: user approval is needed before draft creation.
- `processing`: the Backend is preparing the draft.
- `awaiting_confirmation` with payment draft data: a draft exists and must be reviewed in the protected interface; it is not signed or submitted.
- `failed` with a retryable ambiguous result: say `повторить` to retry with the same idempotency key, or `нет` to cancel recovery.

The confirmation is only permission to create a draft. It is not permission to sign, confirm or send a payment. Those operations remain disabled and require a separate protected flow.

## Test coverage

The AI tests cover field collection, masked account display, full-IBAN suffix reduction, explicit approval, cancellation, ambiguous answers, one-time approval, retry blocking and same-idempotency-key recovery after a retryable failure.
