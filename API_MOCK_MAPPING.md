# Organiser Banking Mock API mapping

**Source:** the organiser specifications transcribed from the supplied
`Хакатон.rar` archive and the endpoint/response examples shared with Backend.
The adapter implements the documented read operations and the two
non-terminal draft operations (create and fill). Signing/submission remains
disabled behind the human-confirmation boundary.
All requests use HTTPS, JSON UTF-8 and JWT authentication.

## Common request headers

| Header | Required | Behaviour |
|---|---:|---|
| `Authorization` | Yes | `Bearer <access_token>` |
| `X-Request-ID` | Yes | A fresh UUID for each upstream request |

The read endpoints do not document `X-Idempotency-Key`; it is not sent by this
read-only adapter. No token, customer identity or API host is hard-coded.
The API base URL and JWT are supplied by `BANKING_API_BASE_URL` and
`BANKING_API_TOKEN`. An optional `BANKING_API_TIMEOUT_SECONDS` is bounded
to 1–30 seconds. The configured base URL must use HTTPS.

## Read endpoints implemented

| Operation | Method and exact path | Query | Successful response |
|---|---|---|---|
| Client profile | `GET /api/v1/clients/{id}` | None | `200`, object; client id is `Id`, account list is `accounts: string[]` |
| Account balance | `GET /api/v1/accounts/{accountNumber}/balance` | None | `200`, object with `accountNumber`, `clientId`, `currency` and decimal-string `balance` |
| Counterparties | `GET /api/v1/clients/{id}/counterparties` | Optional `name`, `unp` | `200`, array of counterparty objects |
| Documents | `GET /api/v1/clients/{id}/documents` | `docType`, `statusId`, `dateFrom`, `dateTo`, `isFavorite`, `limit`, `offset` | `200`, array of document objects; empty result is `[]` |

### Client profile

The documented profile includes `Id`, `name`, `branch`, `unp`, `type`,
`lawAddress`, `contacts` and `accounts`. The adapter verifies `Id` against
the session client. It exposes only `client_id`, `name`, `bank_name` and
`accounts_count`. UNP, address, contact details and full IBANs are not returned
to the agent.

### Account balance

The organiser response shape is:

```json
{
  "accountNumber": "BY02BPSB30121962750139330010",
  "clientId": 2000000020,
  "currency": { "code": "933", "alphaCode": "BYN" },
  "balance": "15420.50"
}
```

The account must be present in the profile of the active session client before
the balance request is made. The adapter verifies the returned account and
`clientId`, validates the ISO 4217 currency pair and decimal-string balance,
then returns a masked IBAN (first two characters and last four digits only).
The tool may select an owned account by its full IBAN or an unambiguous
four-digit suffix; the canonical IBAN remains inside the adapter.

Documented errors: 400 invalid IBAN; 401 missing/invalid/expired token; 403
foreign account or insufficient rights; 404 account not found; 502 invalid or
unavailable core banking response; 504 timeout.

### Counterparties

The exact path is `GET /api/v1/clients/{id}/counterparties`. The API uses
`name` for case-insensitive partial-name search and `unp` for exact UNP
filtering. The agent-facing tool uses the `query` argument, which the adapter
maps to the documented `name` query parameter.

Returned objects contain `counterparty_id`, `name`, `unp`, `account`,
`bank` and `bic`. The agent receives only the counterparty id, name, masked
UNP, masked account, bank name and BIC.

Documented errors: 400 malformed client id/query or missing request id; 401
unauthorized; 403 forbidden; 404 client not found; 500 service/database error.

### Documents

The exact path is `GET /api/v1/clients/{id}/documents`. Pagination defaults to
20/0 in the organiser API; the adapter explicitly requests up to 100 records
per page. The documented maximum `limit` is 100. Date parameters use
`YYYY-MM-DD`.

The response is an array. A document has `id`, `docType`, `attributes`,
`status`, `customerCreatorId`, `postClientCreatorId`, `serviceType` and
`isFavorite`. Payment attributes use EAV pairs `enumName` / `value`.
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

- A connect/read timeout is mapped to safe `BANKING_TIMEOUT` (retryable).
- Other transport failures are mapped to safe `BANKING_UNAVAILABLE` (retryable).
- Upstream HTTP statuses map to stable internal error codes. The upstream
  message, path, timestamp, response body and headers are never returned.
- A non-JSON success response, malformed JSON, or wrong response shape becomes
  `BANKING_INVALID_RESPONSE`; it is never converted to an empty list.
- The adapter does not automatically retry any request. Read requests may be
  retried by a caller only under an explicit bounded policy.

## Draft write operations implemented by the Backend adapter

These methods are backend capabilities only. They are **not registered as AI
tools** and are not exposed as direct frontend-to-bank calls. The archive-backed
demo adapter remains read-only.

### Create document draft

| Item | Contract |
|---|---|
| Method/path | `POST /api/v1/clients/{id}/documents` |
| Required headers | `Authorization: Bearer <JWT>`, `X-Request-ID: <UUID>`, `X-Idempotency-Key: <UUID>`, `Content-Type: application/json; charset=utf-8` |
| Request | `docType`, `serviceType`, `customerCreatorId` |
| Supported values | `docType=PAYDOCBY`; `serviceType=MOBILE_CLIENT` or `INTERNET_CLIENT`; positive int64 creator id |
| Success | `201 Created`, body `{"id": 20095192}`; `Location` is read and reduced to the expected relative document path |
| Errors | 400 invalid JSON/header/type; 401 unauthorized; 403 creator has no rights; 404 client/creator not found; 409 same idempotency key with different request; 500 service error |

The caller must supply a valid UUID idempotency key and a trusted creator id.
The adapter checks that the target client exists before creating a document.
It does not retry POST after a timeout; callers must reconcile using the same
idempotency key instead of inventing a new one.

### Fill/update document draft

| Item | Contract |
|---|---|
| Method/path | `PATCH /api/v1/clients/{id}/documents/{documentId}` |
| Required headers | `Authorization: Bearer <JWT>`, `X-Request-ID: <UUID>`, `Content-Type: application/json; charset=utf-8` |
| Request | `attributes` array; optional `isFavorite` boolean |
| Attribute shape | `{"enumName":"PAYMENT_PURPOSE","value":"..." }`; value may be string or null |
| Clear value | `null` or empty string clears an attribute |
| Success | `200 OK`, canonical document response reduced to safe fields |
| Errors | 400 invalid JSON/duplicate enumName/read-only attribute; 401 unauthorized; 403 no edit permission; 404 client/document mismatch; 409 final/locked status; 422 invalid business value; 500 internal error |

Only these mutable EAV keys are accepted: `PAYMENT_TYPE`,
`PAYMENT_URGENCY`, `CHARGES_TYPE`, `COMMON_COLUMNS_DOC_DATE`,
`COMMON_COLUMNS_DOC_NUMBER`, `COMMON_COLUMNS_CUSTOMER_ACCOUNT`,
`COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE`, `COMMON_COLUMNS_AMOUNT`,
`PAYMENT_PURPOSE`, `COMMON_COLUMNS_CONTRAGENT`,
`COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER`,
`COMMON_COLUMNS_CONTRAGENT_ACCOUNT`, `CONTRAGENT_BANK_NAME`,
`COMMON_COLUMNS_CONTRAGENT_BANK_BIC` and
`COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE`. System/reference/date-received
fields are not writable. Duplicate `enumName` entries are rejected. The payer
IBAN must belong to the requested client; beneficiary and payer account values
are not returned from the write method. Amounts are positive decimal strings
with exactly two fractional digits. The upstream service remains authoritative
for final business validation and document state transitions.

### Backend payment preparation workflow

The organiser's POST/PATCH adapter methods are orchestrated by
`backend/app/banking/payment_service.py`. The service is callable only through
the Backend tool executor with a trusted client identity, a persisted session,
and a validated `validated_payment` object containing exactly
`account_id`, `counterparty`, `amount`, `currency` and `purpose`.

The workflow is:

1. Validate the amount with `Decimal`, require a positive value with at most
   two fractional digits, validate the supported currency and mandatory text.
2. Resolve the payer IBAN against the authenticated client's profile. A full
   IBAN or a unique four-digit account suffix may identify the account.
3. Resolve one exact counterparty name from the authenticated client's
   counterparty directory; require a numeric nine-digit UNP, beneficiary IBAN,
   bank name and BIC. Ambiguous or incomplete matches fail closed.
4. Create a `PAYDOCBY` document using POST and a UUID idempotency key derived
   from the stable Backend tool-call identifier.
5. Fill the mutable EAV fields using PATCH. No signing or submission call is
   made.
6. Persist the normalized review details in SQLite, then move the local
   payment state to `pending_confirmation` and calculate a version-bound
   SHA-256 review fingerprint with a bounded expiry.

Required server configuration (never accepted from chat input or an LLM):

- `BANKING_CUSTOMER_CREATOR_ID` — positive int64 creator identity supplied by
  the organiser.
- `BANKING_SERVICE_TYPE` — `MOBILE_CLIENT` or `INTERNET_CLIENT`.
- `BANKING_PAYMENT_TYPE`, `BANKING_PAYMENT_URGENCY`,
  `BANKING_CHARGES_TYPE` — organiser-issued numeric enum codes.
- `BANKING_COUNTERPARTY_BANK_COUNTRY_CODE` — organiser-issued three-digit
  country code.
- `BANKING_PAYMENT_DRAFT_TTL_MINUTES` — optional, default 15, range 1–60.

The private resolver returns full IBAN/UNP data only to the Backend service.
Those values appear only in the organiser POST/PATCH payloads and are not
returned to the agent, persisted locally, or written to audit metadata. SQLite
stores the payer masked value in both legacy payer-account columns. The
counterparty account is also masked. A draft returned to the caller includes
the id, amount, currency, beneficiary name, masked account values, purpose,
review fingerprint and expiry; it has `submitted=false`.

A timeout or failure after POST may mean that a remote document was created.
The Backend does not retry POST automatically. It records a sanitized
`PAYMENT_DRAFT_UPSTREAM_FAILED` audit event and preserves the same
idempotency key for a retry of the same stable tool call; operator reconciliation
is required for ambiguous outcomes. If PATCH fails after POST, the document is
not shown as ready for human review.

The review state is `pending_confirmation`, surfaced to clients as
`awaiting_confirmation`. This is not bank signing or payment submission. The
confirm route remains disabled until the organiser's signer/OTP contract and
human-controlled signing process are separately approved. The archive-backed
demo adapter refuses this write workflow.

### Sign and submit — intentionally not callable

The archive documents
`POST /api/v1/clients/{id}/documents/{documentId}/sign`. Its required
headers are `Authorization`, `X-Request-ID`, `X-Idempotency-Key` and
`Content-Type`. The request includes `signerId`, `signType`
(`GOS_ECP` or `OTP_SMS`), user-supplied Base64 `signature`, and
`certificateSerial` where required for certificate signing. The example also
contains `postClientSignerId`.

The endpoint may cryptographically verify authority and pass the document to
the bank's core system. It therefore remains **unimplemented, absent from the
adapter protocol and absent from the AI tool allow-list**. The Backend does not
fabricate signatures, OTPs, certificate serials or signer identity. The
existing `POST /api/v1/payments/{payment_id}/confirm` remains disabled until
a separate human-controlled confirmation/signature design is approved.

## Document status values supplied in the archive

The source lists the display states `Черновик`, `Принят банком`,
`Исполнен` and `Отклонен`. Endpoint examples additionally show IDs
17010 (`Готов к подписанию`), 17015 (`Ожидает вторую подпись`),
17020 (`Принят банком`) and 17041 (`Исполнен`). These are recorded as
example values only; no undocumented ID-to-state mapping is invented. The
upstream status is preserved as the authoritative current state.

## Response-shape compatibility

The specification describes array responses for documents/counterparties and
a single profile response. The examples in the archive text also wrap these as
`{"documents":[...]}`, `{"counterparties":[...]}` and
`{"clients":[...]}`. The adapter accepts either documented array/object form
and, for a wrapped client list, selects only the requested client ID. An
unexpected or malformed structure still fails closed.



## Source files

- `Клиенты/API Клиенты.docx`
- `Баланс/API Баланс.docx`
- `Контрагенты/API Контрагенты.docx`
- `Документы/API Документы.docx`
- `Создание документов/API Создание документа.docx`
- `Создание документов/API Заполнение документа.docx`
- `Создание документов/API Подписание и отправка.docx`
- `Создание документов/Статусы документов.docx`
