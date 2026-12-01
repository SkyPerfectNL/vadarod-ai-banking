# Organiser Mock API Mapping

**Status: BLOCKED pending exact transcription of the archive's API DOCX files.**

The archive Хакатон.rar directory inventory contains:
- Баланс/API Баланс.docx
- Баланс/Балансы счетов.docx
- Клиенты/API Клиенты.docx
- Клиенты/Клиенты список.docx
- Контрагенты/API Контрагенты.docx
- Контрагенты/Контрагенты список.docx
- Документы/API Документы.docx
- Документы/Документы клиента 2000000020.docx
- Документы/Документы клиента 2000000021.docx
- Документы/Документы клиента 2000000022.docx
- Документы/Документы клиента 2000000030.docx
- Документы/Документы клиента 2000000031.docx
- Документы/Документы клиента 2000000032.docx
- Создание документов/API Создание документа.docx
- Создание документов/API Заполнение документа.docx
- Создание документов/API Подписание и отправка.docx
- Создание документов/Статусы документов.docx

The archive listing is readable, but the current environment has no RAR extraction executable. The exact contents of these DOCX files have not yet been verified. Do not infer endpoint paths, methods, headers, request fields, enum names or status values from filenames or earlier chat guesses.

## Required transcription table

| Domain | Source document | Method + exact path | Auth/headers | Request | Response | Errors |
|---|---|---|---|---|---|---|
| Client profile | Клиенты/API Клиенты.docx | TBD | TBD | TBD | TBD | TBD |
| Accounts/balance | Баланс/API Баланс.docx | TBD | TBD | TBD | TBD | TBD |
| Counterparties | Контрагенты/API Контрагенты.docx | TBD | TBD | TBD | TBD | TBD |
| Search documents | Документы/API Документы.docx | TBD | TBD | TBD | TBD | TBD |
| Create document | API Создание документа.docx | TBD | TBD | TBD | TBD | TBD |
| Fill document | API Заполнение документа.docx | TBD | TBD | TBD | TBD | TBD |
| Sign/send document | API Подписание и отправка.docx | TBD | TBD | TBD | TBD | TBD |
| Document statuses | Статусы документов.docx | N/A or TBD | N/A or TBD | N/A or TBD | TBD | TBD |

## Adapter requirements
One adapter owns base URL, auth/token handling, documented headers, request IDs, timeout/error mapping, exact schemas, pagination/filtering, response mapping and log redaction. The LLM never constructs raw URLs, headers or arbitrary bodies.

## Normalized internal tool names (not organiser endpoint names)
- get_client_profile(client_id)
- list_accounts(client_id)
- get_account_balance(account_id)
- search_counterparties(client_id, query)
- search_documents(client_id, filters)
- get_document(client_id, document_id)
- create_payment_draft(client_id, validated_payment)
- fill_payment_draft(client_id, document_id, attributes)
- get_document_status(client_id, document_id)

A final submit/sign tool must not be exposed to the LLM. Only backend confirmation workflow may invoke a documented permitted operation after explicit user approval.

## Fixtures
The archive inventory includes client IDs in document filenames: 2000000020, 2000000021, 2000000022, 2000000030, 2000000031, 2000000032. Confirm actual profile mappings and account ownership from source docs. Do not assume all IDs are active clients or infer relationships.

## Integration checklist
- [ ] Transcribe exact endpoint and HTTP method.
- [ ] Record auth and headers; obtain test credentials through approved organiser channel.
- [ ] Record request/response examples.
- [ ] Record enum values, attribute names and status transitions.
- [ ] Record errors and retry safety.
- [ ] Clarify OTP/signature/user-signature semantics with organisers.
- [ ] Implement adapter and deterministic tests from supplied mock responses.
- [ ] Verify create/fill does not submit or sign.
- [ ] Verify only explicit confirmation workflow can invoke submit/sign.
- [ ] Verify rejection, silence, expiry and changed draft never invoke it.

## Blocking clarification
The brief requires explicit confirmation before a payment-changing action; the presentation says electronic signature is the user's prerogative. The archive contains API Подписание и отправка.docx. Establish whether this is a simulation-only submit operation, requires user-provided OTP/signature, or is not intended for the prototype. Never fabricate signature data.
