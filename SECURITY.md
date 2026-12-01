# Security and Safety Rules

The official brief states that violations of regulatory restrictions can lead to disqualification or a significant score reduction.

## Data restrictions
- Use only synthetic profiles, documents, counterparties and balances supplied for the event.
- Never use real names, tax IDs, account numbers, transactions or customer records.
- Per the team's organiser clarification, team-generated synthetic hackathon data may be sent to the LLM provider selected by the team. This does not permit real customer data, live account details, credentials, API tokens, signatures or OTPs to be sent to a model.
- Keep fixtures local unless organisers explicitly permit committing them. Do not push archive contents or customer fixtures to a public repository.
- Private repository status does not justify committing credentials or unnecessary banking data.

## LLM boundary
The model is not a trusted policy engine.

It may classify intent, extract candidate slots, choose allow-listed read/draft tools, ask clarification, summarize verified tool results and explain calculations.

It must not receive JWTs, API keys, signatures or private credentials; call arbitrary URLs/raw HTTP; execute SQL/access filesystem; decide to sign/submit; invoke confirmation/signing endpoint; or invent missing data.

Validate all model-produced arguments with typed schemas and domain rules.

## Human confirmation gate
1. Create/fill draft only.
2. Show amount, currency, payer account, beneficiary name/account details as required, and payment purpose.
3. State clearly that the draft has not been submitted.
4. Require a separate explicit UI action.
5. Bind confirmation to exact draft version/fingerprint displayed.
6. Re-check draft and expiry on backend.
7. Invoke documented mock submit/sign only if organiser rules permit.
8. Record confirmation and outcome.

The following must never submit a payment: model says user agreed; silence; timeout; ambiguous “ок” outside a pending review; rejection; stale confirmation; modified details; duplicate/replayed request.

If draft changes after review, invalidate prior confirmation and display updated details again.

## Signing
The presentation says electronic signing is the user's prerogative. The brief's simulation flow also describes API activity after explicit confirmation. Reconcile with exact API Подписание и отправка.docx and organiser clarification. Never fabricate OTP, signature, signer ID or cryptographic proof. Do not label a document signed/executed unless mock API returns the documented state.

## API and application security
- Store credentials in environment variables or approved secret storage.
- Never commit .env, JWTs, API keys, OTPs, signing material or tokens.
- Use explicit connect/read timeouts.
- Retry only safe idempotent reads automatically.
- Never blindly retry create/sign/submit.
- Use idempotency keys if supported; otherwise enforce one-time internal state transition and replay guard.
- Validate payer account ownership against active synthetic client.
- Validate positive amount, supported currency, required fields and counterparty resolution.
- Return safe errors; never expose stack traces or auth headers.
- Redact account numbers and tax identifiers in logs.

## Audit logging
Each structured event should contain event ID, timestamp, request ID, session/workflow ID, event type, actor, resource ID, outcome, safe metadata and upstream request ID where available.

Required event types:
USER_MESSAGE_RECEIVED, INTENT_DETECTED, CLARIFICATION_REQUESTED, TOOL_CALL_STARTED, TOOL_CALL_SUCCEEDED, TOOL_CALL_FAILED, TRANSACTION_FOUND, FORECAST_CALCULATED, PAYMENT_DRAFT_CREATED, PAYMENT_REVIEW_SHOWN, PAYMENT_CONFIRMATION_RECEIVED, PAYMENT_REJECTED, PAYMENT_EXPIRED, PAYMENT_SUBMISSION_STARTED, PAYMENT_SUBMISSION_SUCCEEDED, PAYMENT_SUBMISSION_FAILED.

Never log secrets, full account numbers, signatures or raw authorization headers.

## Demo safety
Use synthetic profiles only. Make simulation visible. Never claim real money moved. Safe wording: “Черновик подготовлен; после вашего подтверждения mock API вернул результат симуляции.” Adapt the final clause to the exact API response.
