# Payment draft confirmation flow

## Purpose

Creating a payment draft is a write operation against the organiser's Banking Mock API. The AI must not create that document merely because it has collected enough fields. The user must first review the proposed payment and explicitly approve draft creation.

This confirmation does **not** sign or submit a payment. Signing and submission remain unavailable.

## State machine

```mermaid
stateDiagram-v2
    [*] --> CollectingFields
    CollectingFields --> CollectingFields: Missing or invalid field
    CollectingFields --> AwaitingConfirmation: Required fields collected
    AwaitingConfirmation --> AwaitingConfirmation: Ambiguous answer
    AwaitingConfirmation --> Cancelled: Explicit "no"
    AwaitingConfirmation --> CreatingDraft: Explicit "yes"
    AwaitingConfirmation --> CollectingFields: New banking intent
    CreatingDraft --> DraftCreated: Backend create + fill succeeds
    CreatingDraft --> Failed: Backend rejects or API unavailable
    DraftCreated --> [*]
    Cancelled --> [*]
    Failed --> [*]
```

## Chat API contract

When all required fields are present, the AI response must be:

- `status: "awaiting_confirmation"`
- `required_fields: ["payment_confirmation"]`
- no `call_tool` action
- a review message containing recipient, amount/currency, purpose, and only a masked payer account

The Backend stores the confirmation state in the session context. The client must continue the same session and send the user's next message as a normal chat message.

Expected next-turn behavior:

| User answer | Result |
| --- | --- |
| `да`, `подтверждаю`, `создавай` | One `create_payment_draft` tool call |
| `нет`, `отмена`, `не надо` | Cancel; no banking tool call |
| Any ambiguous answer | Remain in `awaiting_confirmation`; no tool call |
| A clearly new banking intent | Abandon the pending confirmation and start the new intent |

The affirmative decision is consumed exactly once. A repeated "да" after approval must not create another draft.

## Security and privacy rules

1. Never create a draft before explicit confirmation.
2. Never display a full IBAN in the confirmation message.
3. Do not send banking text, account identifiers, or confirmation turns to a public LLM provider.
4. Confirmation state is server-owned session context. Do not accept it from a client-supplied context field.
5. The Backend independently validates client ownership, payer account ownership, and exact counterparty resolution.
6. Draft creation uses an idempotency key. A successful result remains a draft.
7. No AI or chat action may sign, confirm, or submit the payment.

## Frontend behavior

The frontend should render `awaiting_confirmation` as a review state, not as a completed payment. It should preserve the current session and offer clear "Да, создать черновик" and "Нет, отменить" actions that send ordinary chat messages. The frontend must not call a signing/submission endpoint.

## Test coverage

The AI tests cover: no tool call before confirmation, explicit approval, cancellation, ambiguous answers, masked payer account, a new intent superseding a pending confirmation, and prevention of duplicate draft creation after an approval.
