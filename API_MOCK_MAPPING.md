# Organiser Banking Mock API mapping

**Source:** the DOCX specifications in the supplied \`Хакатон.rar\` archive. The
mapping below records the four read operations implemented by the adapter.
All requests use HTTPS, JSON UTF-8 and JWT authentication.

## Common request headers

| Header | Required | Behaviour |
|---|---:|---|
| \`Authorization\` | Yes | \`Bearer <access_token>\` |
| \`X-Request-ID\` | Yes | A fresh UUID for each upstream request |

The read endpoints do not document \`X-Idempotency-Key\`; it is not sent by this
read-only adapter. No token, customer identity or API host is hard-coded.
The API base URL and JWT are supplied by \`BANKING_API_BASE_URL\` and
\`BANKING_API_TOKEN\`. An optional \`BANKING_API_TIMEOUT_SECONDS\` is bounded
to 1–30 seconds. The configured base URL must use HTTPS.

## Read endpoints implemented

| Operation | Method and exact path | Query | Successful response |
|---|---|---|---|
| Client profile | \`GET /api/v1/clients/{id}\` | None | \`200\`, object; client id is \`Id\`, account list is \`accounts: string[]\` |
| Account balance | \`GET /api/v1/accounts/{accountNumber}/balance\` | None | \`200\`, object with \`accountNumber\`, \`clientId\`, \`currency\` and decimal-string \`balance\` |
| Counterparties | \`GET /api/v1/clients/{id}/counterparties\` | Optional \`name\`, \`unp\` | \`200\`, array of counterparty objects |
| Documents | \`GET /api/v1/clients/{id}/documents\` | \`docType\`, \`statusId\`, \`dateFrom\`, \`dateTo\`, \`isFavorite\`, \`limit\`, \`offset\` | \`200\`, array of document objects; empty result is \`[]\` |

### Client profile

The documented profile includes \`Id\`, \`name\`, \`branch\`, \`unp\`, \`type\`,
\`lawAddress\`, \`contacts\` and \`accounts\`. The adapter verifies \`Id\` against
the session client. It exposes only \`client_id\`, \`name\`, \`bank_name\` and
\`accounts_count\`. UNP, address, contact details and full IBANs are not returned
to the agent.

### Account balance

The organiser response shape is:

\`\`\`json
{
  "accountNumber": "BY02BPSB30121962750139330010",
  "clientId": 2000000020,
  "currency": { "code": "933", "alphaCode": "BYN" },
  "balance": "15420.50"
}
\`\`\`

The account must be present in the profile of the active session client before
the balance request is made. The adapter verifies the returned account and
\`clientId\`, validates the ISO 4217 currency pair and decimal-string balance,
then returns a masked IBAN (first two characters and last four digits only).
The tool may select an owned account by its full IBAN or an unambiguous
four-digit suffix; the canonical IBAN remains inside the adapter.

Documented errors: 400 invalid IBAN; 401 missing/invalid/expired token; 403
foreign account or insufficient rights; 404 account not found; 502 invalid or
unavailable core banking response; 504 timeout.

### Counterparties

The exact path is \`GET /api/v1/clients/{id}/counterparties\`. The API uses
\`name\` for case-insensitive partial-name search and \`unp\` for exact UNP
filtering. The agent-facing tool uses the \`query\` argument, which the adapter
maps to the documented \`name\` query parameter.

Returned objects contain \`counterparty_id\`, \`name\`, \`unp\`, \`account\`,
\`bank\` and \`bic\`. The agent receives only the counterparty id, name, masked
UNP, masked account, bank name and BIC.

Documented errors: 400 malformed client id/query or missing request id; 401
unauthorized; 403 forbidden; 404 client not found; 500 service/database error.

### Documents

The exact path is \`GET /api/v1/clients/{id}/documents\`. Pagination defaults to
20/0 in the organiser API; the adapter explicitly requests up to 100 records
per page. The documented maximum \`limit\` is 100. Date parameters use
\`YYYY-MM-DD\`.

The response is an array. A document has \`id\`, \`docType\`, \`attributes\`,
\`status\`, \`customerCreatorId\`, \`postClientCreatorId\`, \`serviceType\` and
\`isFavorite\`. Payment attributes use EAV pairs \`enumName\` / \`value\`.
Amounts are decimal strings, currency is represented by ISO 4217 numeric code,
and status has an id/name plus optional descriptive/UI fields.

The adapter converts records into a reduced shape containing only document id,
document type, date, amount, currency, counterparty name, purpose and status
id/name. It never forwards the full EAV array, payer/beneficiary IBANs, UNPs,
creator ids, or arbitrary status descriptions and presentation attributes.
When an agent-side filter cannot be represented by the organiser endpoint
(e.g. a natural-language period), the adapter rejects it rather than silently
dropping it. Local filters scan bounded pages; a result set exceeding the
500-record safety cap is rejected and must be narrowed.

Documented errors: 400 malformed client id/date or missing request id; 401
unauthorized; 403 forbidden; 404 client not found; 500 service/ABS error.

## Error and timeout handling

- A connect/read timeout is mapped to safe \`BANKING_TIMEOUT\` (retryable).
- Other transport failures are mapped to safe \`BANKING_UNAVAILABLE\` (retryable).
- Upstream HTTP statuses map to stable internal error codes. The upstream
  message, path, timestamp, response body and headers are never returned.
- A non-JSON success response, malformed JSON, or wrong response shape becomes
  \`BANKING_INVALID_RESPONSE\`; it is never converted to an empty list.
- The adapter does not automatically retry any request. Read requests may be
  retried by a caller only under an explicit bounded policy.

## Write operations deliberately not exposed

The archive also documents \`POST /api/v1/clients/{id}/documents\` (create draft),
\`PATCH /api/v1/clients/{id}/documents/{documentId}\` (fill draft) and
\`POST /api/v1/clients/{id}/documents/{documentId}/sign\` (sign/send). They are
not implemented in the read-only adapter and are not in the Backend tool
allow-list. In particular, the AI cannot sign or submit a document. The
separate human-controlled confirmation flow remains disabled until its own
authorization and signature requirements are reviewed.

## Source files

- \`Клиенты/API Клиенты.docx\`
- \`Баланс/API Баланс.docx\`
- \`Контрагенты/API Контрагенты.docx\`
- \`Документы/API Документы.docx\`
- \`Создание документов/API Создание документа.docx\`
- \`Создание документов/API Заполнение документа.docx\`
- \`Создание документов/API Подписание и отправка.docx\`
- \`Создание документов/Статусы документов.docx\`
