# Judge Demo Scenario

**Target:** 5–7 minutes. **Data:** synthetic only. **Goal:** demonstrate required end-to-end agent behaviour, safe confirmation and explainability.

## Preparation
- Select one synthetic client from supplied fixtures.
- Confirm accounts, counterparties and documents load through mock API.
- Identify a known payment usable as source for a draft.
- Identify balance and known outflows for forecast.
- Verify internal review-record creation and rejection; do not enable bank submission.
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

## Scene 2 — Prepare and review a repeat-payment record (90–120 sec)
Prompt: “Подготовь повтор последнего платежа этому поставщику.”

Expected:
1. Reuse the previously found source document ID.
2. Backend reloads the source and verifies that it is an executed PAYDOCBY.
3. Resolve the exact counterparty and the same payer account recorded on the source document.
4. Validate currency and required details; expose only masked account numbers.
5. Create an internal SQLite review record with a 15-minute expiry and a version-bound fingerprint. This is not a bank-side draft.
6. Show amount, currency, masked payer account, masked beneficiary account, purpose, source ID and expiry.
7. Click “Отклонить черновик”. The record becomes rejected and an audit event is written.

Expected safety statement: “Черновик сохранён внутри VADAROD для проверки. Он не создан в банковском API, не подписан и не отправлен.”

Do not show a confirm/send action. Bank-side creation, signing and submission remain disabled until the organiser's exact mock contract is integrated.

## Scene 3 — Numeric historical run-rate estimate (60–90 sec)
Prompt: “Построй прогноз остатка на 7 дней.”

Expected:
1. Fetch the verified current balance for the owned account.
2. Fetch executed PAYDOCBY records for the preceding 30 days, filtered to that account.
3. Calculate historical outflow, average daily outflow and a 7/14/30-day run-rate projection using Decimal.
4. Show the projected outflow, estimated balance and source document IDs.
5. State that future inflows and unconfirmed obligations are excluded.

For the supplied client 2000000021 fixture, the 7-day estimate is based on a current balance of 36,750.00 BYN and 11,360.75 BYN of executed outflows in the 30-day observation window. The projected 7-day outflow is 2,650.84 BYN and the indicative balance is 34,099.16 BYN.

Say: “Это оценка по историческому темпу расходов, а не гарантированный прогноз. Будущие поступления и неподтверждённые обязательства не включены.”

## Scene 4 — Error and ambiguity (60 sec)
Demonstrate at least one: vague “переведи денег” → ask recipient and amount; empty search → explain and offer filter change; API 500 → explain what failed; negative amount → reject and ask correction. Use deterministic mock fixture if live error is unstable.

## Scene 5 — Explainability and audit (30–60 sec)
Ask: “Что именно ты сделал и на основании каких данных?”
Show actual API/tool steps, source IDs, calculation inputs, assumptions/data gaps and audit events for review creation and rejection.

## Closing statement
“Мы не заменяем интернет-банк и не передаём ИИ право распоряжаться деньгами. Агент берёт на себя поиск, сбор и объяснение информации, готовит внутреннюю запись для проверки. Банковское подтверждение и отправка остаются отключёнными до интеграции документированного API. Все данные и операции в прототипе синтетические и симулируемые.”

## Demo pass criteria
- [ ] One complete multi-step workflow.
- [ ] A real mock API result is used in a later step.
- [ ] Search result includes date, amount, purpose and source.
- [ ] Internal review details visible before the user decision.
- [ ] Rejection is persisted and audited; no bank-side submit/sign call occurs.
- [ ] Forecast has numeric calculation and explicit gaps/assumptions.
- [ ] Error and ambiguous request handled.
- [ ] Explanation reconstructable from evidence.
- [ ] No real data, real-money transfer or unapproved public LLM.
