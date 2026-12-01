# Organiser Mock API mapping

Source: the DOCX specifications and synthetic fixtures in the supplied `Хакатон(1).rar`.
This file records the organiser contract. It does not contain credentials or copy the
full customer dataset into the repository.

## Common transport rules

- HTTPS, JSON UTF-8, JWT authentication.
- Every request requires `Authorization: Bearer <access_token>` and `X-Request-ID: <UUID>`.
- Document creation additionally requires `X-Idempotency-Key: <UUID>`.
- Payment amounts and balances are decimal strings, never binary floats.
- The API base URL and JWT are deployment configuration, not constants in source code.

## Endpoints

| Operation | Method and path | Request | Success |
|---|---|---|---|
| Client profile | `GET /api/v1/clients/{id}` | Path client ID | `200`, profile with `accounts: string[]` |
| Account balance | `GET /api/v1/accounts/{accountNumber}/balance` | Path IBAN | `200`, `accountNumber`, `clientId`, `currency`, `balance` |
| Counterparties | `GET /api/v1/clients/{id}/counterparties` | Optional `name`, `unp` | `200`, array of counterparty records |
| Documents | `GET /api/v1/clients/{id}/documents` | Optional `docType`, `statusId`, `dateFrom`, `dateTo`, `isFavorite`, `limit`, `offset` | `200`, array of documents |
| Create payment draft | `POST /api/v1/clients/{id}/documents` | `docType`, `serviceType`, `customerCreatorId` | `201`, `{ "id": number }` |
| Fill payment draft | `PATCH /api/v1/clients/{id}/documents/{documentId}` | `attributes: [{enumName, value}]`, optional `isFavorite` | `200`, canonical document |

## Payment draft fields

Create request:
```json
{
  "docType": "PAYDOCBY",
  "serviceType": "MOBILE_CLIENT",
  "customerCreatorId": 30700047
}
```

The `customerCreatorId` value is an example from the specification, not a universal
identity. It must come from the authenticated user/role mapping configured by the
application. It must not be inferred by the LLM.

The fill operation uses the following documented attribute keys where applicable:

- `PAYMENT_TYPE`
- `PAYMENT_PURPOSE`
- `PAYMENT_URGENCY`
- `CHARGES_TYPE`
- `COMMON_COLUMNS_DOC_DATE`
- `COMMON_COLUMNS_DOC_NUMBER`
- `COMMON_COLUMNS_CUSTOMER_ACCOUNT`
- `COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE`
- `COMMON_COLUMNS_CONTRAGENT`
- `COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER`
- `COMMON_COLUMNS_CONTRAGENT_ACCOUNT`
- `CONTRAGENT_BANK_NAME`
- `COMMON_COLUMNS_CONTRAGENT_BANK_BIC`
- `COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE`
- `COMMON_COLUMNS_AMOUNT`

The PATCH specification rejects duplicate `enumName` entries and changes to
system read-only attributes. Null or empty values clear an attribute.

## Error handling

The adapter maps upstream HTTP status/code to a sanitized internal error. It does
not forward raw upstream messages because those may echo bank/customer data.
Notable documented statuses include 400, 401, 403, 404, 409, 422, 500, 502 and
504 depending on the operation.

## Security boundary

The supplied sign/send specification describes OTP or detached electronic
signature material and a POST `/sign` operation. This integration deliberately
does not implement or expose that operation to the AI. Creating/filling a draft
is not equivalent to signing or sending it. A separate human-controlled workflow
and independent authorization review are required before any signing integration.
