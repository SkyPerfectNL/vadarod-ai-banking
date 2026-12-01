# Integration blockers

## Confirmed from official task brief
- No bank API test environment is provided.
- Teams receive fixed mock API endpoint specifications and mock responses.
- Required MVP: chat intake/clarification, multi-step chain, transaction search, payment draft with explicit confirmation, forecast, error/ambiguity handling and explainability.
- Data must be synthetic. Bank-provided data, even synthetic, must not be sent to public LLM services without explicit permission.
- Real transfers and production bank integration are out of scope.
- Any payment submission without explicit confirmation causes zero for the security/confirmation criterion.

## Still blocked
The supplied RAR archive contains detailed DOCX API specs. Its file listing was inspected, but the RAR5-compressed DOCX contents could not be extracted in this runtime. No organiser endpoint path, method, request/response field, auth header, enum or error code is guessed in this repository.

## Required from team
1. Upload the archive as ZIP or upload these DOCX files individually: API Баланс, API Клиенты, API Контрагенты, API Документы, API Создание документа, API Заполнение документа, API Подписание и отправка, Статусы документов.
2. Backend owner transcribes every endpoint exactly into API_MOCK_MAPPING.md.
3. AI owner identifies the response fields required for tool outputs and context.
4. Team lead confirms UI fields required for transaction details and payment review.
5. Clarify with organisers whether sign/send is a simulation call and whether it requires user-supplied OTP/signature. Never fabricate signing material.

## Scaffold status
FastAPI health/chat placeholder, rejection route and fail-closed confirmation route exist. React/Vite shell can call the chat route. Banking adapter is only a typed interface. No live mock API call, LLM provider or payment submission is wired.
