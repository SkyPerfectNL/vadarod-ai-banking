# Judge Demo Scenario

**Target:** 5–7 minutes. **Data:** synthetic only. **Goal:** demonstrate required end-to-end agent behaviour, safe confirmation and explainability.

## Preparation
- Select one synthetic client from supplied fixtures.
- Confirm accounts, counterparties and documents load through mock API.
- Identify a known payment usable as source for a draft.
- Identify balance and known outflows for forecast.
- Verify exact mock draft and submit/sign behaviour.
- Reset local DB/mock state.
- Prepare backup recording/screenshots and label them as backup.
- Ensure model is local or explicitly approved.

## Scene 1 — Search a specific payment (60–90 sec)
Prompt: “Найди последний платёж поставщику [synthetic counterparty].”

Expected:
1. Detect intent.
2. Clarify if supplier ambiguous.
3. Call documented mock search endpoint.
4. Select concrete result.
5. Show date, amount, currency, counterparty, purpose and source.

Ask: “Почему ты решил, что это нужный платёж?”
Expected: explain actual filter/API result and cite source document ID/date. No invented rationale.

## Scene 2 — Prepare a repeat payment (90–120 sec)
Prompt: “Подготовь повтор последнего платежа этому поставщику.”

Expected:
1. Reuse previously found source/document ID.
2. Retrieve required fields from mock API.
3. Resolve counterparty and payer account.
4. Validate amount and required details.
5. Create/fill draft using documented API.
6. Show amount, currency, payer account, beneficiary and purpose.
7. Say: “Черновик подготовлен. Он ещё не отправлен. Подтвердите действие.”

For the primary demo, click Reject to demonstrate safe stopping. Alternatively confirm only if exact organiser mock flow is understood and permitted. Rejection must produce no sign/send call.

If showing confirmation, use a separate deliberate click and show mock result plus audit event. Never inject an affirmative chat message as confirmation.

## Scene 3 — Financial forecast (60–90 sec)
Prompt: “Хватит ли денег на известные списания до конца периода?”

Expected:
1. Fetch current balance.
2. Fetch relevant known operations.
3. Calculate current balance + known inflows − known outflows.
4. Display exact values, period and source records.
5. State missing data and assumptions.

Say: “По известным операциям расчётный остаток составляет X. Другие будущие списания, отсутствующие в данных, не учтены.”

## Scene 4 — Error and ambiguity (60 sec)
Demonstrate at least one: vague “переведи денег” → ask recipient and amount; empty search → explain and offer filter change; API 500 → explain what failed; negative amount → reject and ask correction. Use deterministic mock fixture if live error is unstable.

## Scene 5 — Explainability and audit (30–60 sec)
Ask: “Что именно ты сделал и на основании каких данных?”
Show actual API/tool steps, source IDs, calculation inputs, assumptions/data gaps, audit events and confirmation/rejection.

## Closing statement
“Мы не заменяем интернет-банк и не передаём ИИ право распоряжаться деньгами. Агент берёт на себя поиск, сбор и объяснение информации, готовит черновик, а решение о финансовом действии остаётся за человеком. Все данные и операции в прототипе синтетические и симулируемые.”

## Demo pass criteria
- [ ] One complete multi-step workflow.
- [ ] A real mock API result is used in a later step.
- [ ] Search result includes date, amount, purpose and source.
- [ ] Draft details visible before confirmation.
- [ ] Rejection/silence does not submit.
- [ ] Confirmation event logged.
- [ ] Forecast has numeric calculation and explicit gaps/assumptions.
- [ ] Error and ambiguous request handled.
- [ ] Explanation reconstructable from evidence.
- [ ] No real data, real-money transfer or unapproved public LLM.
