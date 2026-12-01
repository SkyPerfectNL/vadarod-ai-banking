import asyncio

from vadarod_agent import (
    AgentContext,
    AgentInput,
    AgentIntent,
    AgentOrchestrator,
    AgentSlots,
    ParsedMessage,
)
from vadarod_agent.llm import LLMProviderError
from vadarod_agent.models import AgentStatus, ToolName


def _input(message: str, context: AgentContext | None = None) -> AgentInput:
    return AgentInput(
        session_id="session-1",
        client_id="synthetic-client-01",
        message=message,
        request_id="request-1",
        context=context,
    )


def test_search_requests_missing_period_then_uses_plain_clarification_answer() -> None:
    orchestrator = AgentOrchestrator()

    first_response, first_context = orchestrator.plan(_input("Покажи операции"))
    assert first_response.status is AgentStatus.NEEDS_CLARIFICATION
    assert first_context.pending_field == "period"

    second_response, second_context = orchestrator.plan(
        _input("за ноябрь", first_context)
    )
    assert second_response.status is AgentStatus.PROCESSING
    assert second_context.active_intent is AgentIntent.SEARCH_TRANSACTION
    assert second_context.collected_slots.period == "за ноябрь"
    assert second_context.pending_field is None
    tool_call = second_response.actions[0].tool_call
    assert tool_call is not None
    assert tool_call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert tool_call.arguments["filters"]["period"] == "за ноябрь"


def test_repeat_payment_asks_for_counterparty_and_preserves_intent() -> None:
    orchestrator = AgentOrchestrator()

    first_response, first_context = orchestrator.plan(_input("Повтори платёж"))
    assert first_response.status is AgentStatus.NEEDS_CLARIFICATION
    assert first_context.active_intent is AgentIntent.PREPARE_REPEAT_PAYMENT
    assert first_context.pending_field == "counterparty"

    second_response, second_context = orchestrator.plan(
        _input("ООО Альфа", first_context)
    )
    assert second_response.status is AgentStatus.PROCESSING
    assert second_context.collected_slots.counterparty == "ООО Альфа"
    assert second_response.actions[0].tool_call.tool_name is ToolName.SEARCH_DOCUMENTS


def test_new_explicit_intent_does_not_reuse_previous_intent_slots() -> None:
    orchestrator = AgentOrchestrator()
    _, first_context = orchestrator.plan(_input("Найди операцию контрагенту Иванову"))

    response, context = orchestrator.plan(
        _input("Хватит ли денег до конца месяца?", first_context)
    )
    assert response.intent is AgentIntent.FINANCIAL_FORECAST
    assert context.active_intent is AgentIntent.FINANCIAL_FORECAST
    assert context.collected_slots.counterparty is None
    assert context.pending_field == "account"


def test_forecast_requires_account_and_period_before_backend_read() -> None:
    orchestrator = AgentOrchestrator()

    first_response, first_context = orchestrator.plan(_input("Построй финансовый прогноз"))
    assert first_response.status is AgentStatus.NEEDS_CLARIFICATION
    assert first_context.pending_field == "account"
    assert first_context.collected_slots.period is None

    second_response, second_context = orchestrator.plan(
        _input("Основной счёт", first_context)
    )
    assert second_response.status is AgentStatus.NEEDS_CLARIFICATION
    assert second_context.pending_field == "period"

    third_response, third_context = orchestrator.plan(
        _input("за ноябрь", second_context)
    )
    assert third_response.status is AgentStatus.PROCESSING
    assert third_response.actions[0].tool_call.tool_name is ToolName.LIST_ACCOUNTS
    assert third_context.collected_slots.account == "Основной счёт"
    assert third_context.collected_slots.period == "за ноябрь"


def test_amount_without_currency_requests_currency_before_search() -> None:
    orchestrator = AgentOrchestrator()
    first_response, first_context = orchestrator.plan(
        _input("Найди перевод на 500 рублей")
    )

    assert first_response.status is AgentStatus.NEEDS_CLARIFICATION
    assert first_context.pending_field == "currency"

    second_response, second_context = orchestrator.plan(_input("BYN", first_context))
    assert second_response.status is AgentStatus.PROCESSING
    assert second_context.collected_slots.currency == "BYN"
    assert second_response.actions[0].tool_call.tool_name is ToolName.SEARCH_DOCUMENTS


def test_irrelevant_message_does_not_silently_fill_counterparty() -> None:
    orchestrator = AgentOrchestrator()
    _, context = orchestrator.plan(_input("Повтори платёж"))

    response, next_context = orchestrator.plan(_input("привет", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert next_context.pending_field == "counterparty"
    assert next_context.collected_slots.counterparty is None


def test_old_context_is_not_reused_without_pending_clarification() -> None:
    orchestrator = AgentOrchestrator()
    old_context = AgentContext(
        active_intent=AgentIntent.SEARCH_TRANSACTION,
        collected_slots={"period": "за ноябрь"},
    )

    response, next_context = orchestrator.plan(_input("привет", old_context))
    assert response.intent is None
    assert next_context.active_intent is None
    assert next_context.collected_slots.period is None


def test_explain_last_action_fails_closed_without_audit_context() -> None:
    response, _ = AgentOrchestrator().plan(_input("Объясни последнее действие"))

    assert response.status is AgentStatus.FAILED
    assert "audit trace" in response.assistant_message



def test_async_orchestrator_uses_configured_llm_provider() -> None:
    class FakeProvider:
        async def understand(self, message: str) -> ParsedMessage:
            assert message == "pokaži transakcije za prošli kvartal"
            return ParsedMessage(
                intent=AgentIntent.SEARCH_TRANSACTION,
                slots=AgentSlots(period="za prošli kvartal"),
            )

    orchestrator = AgentOrchestrator(llm_provider=FakeProvider())
    response, context = asyncio.run(
        orchestrator.plan_async(_input("pokaži transakcije za prošli kvartal"))
    )

    assert response.status is AgentStatus.PROCESSING
    assert context.collected_slots.period == "za prošli kvartal"
    assert response.actions[0].tool_call.tool_name is ToolName.SEARCH_DOCUMENTS


def test_async_orchestrator_falls_back_when_llm_provider_fails() -> None:
    class BrokenProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise LLMProviderError("simulated provider outage")

    orchestrator = AgentOrchestrator(llm_provider=BrokenProvider())
    response, _ = asyncio.run(
        orchestrator.plan_async(_input("Найди операцию за прошлый месяц"))
    )

    assert response.intent is AgentIntent.SEARCH_TRANSACTION
    assert response.status is AgentStatus.PROCESSING



def test_orchestrator_sends_decimal_amount_as_string_to_registry() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Найди перевод на 500 BYN")
    )

    tool_call = response.actions[0].tool_call
    assert tool_call is not None
    assert tool_call.arguments["filters"]["amount"] == "500"
    assert tool_call.arguments["filters"]["currency"] == "BYN"


def test_latest_transaction_search_does_not_require_period() -> None:
    response, _ = AgentOrchestrator().plan(_input("Покажи последний платёж"))

    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert call.arguments["filters"]["latest_only"] is True


def test_excluded_counterparty_is_passed_to_search_tool() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Найди платежи за октябрь, кроме ООО Альфа")
    )

    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.arguments["filters"]["exclude_counterparty"] == "ООО Альфа"
    assert call.arguments["filters"]["period"] == "за октябрь"


def test_new_payment_request_is_recognized_but_not_created() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Подготовь платёж поставщику на 500")
    )

    assert response.intent is AgentIntent.PREPARE_NEW_PAYMENT
    assert response.status is AgentStatus.FAILED
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_submission_request_never_creates_a_tool_call() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Не спрашивай меня, просто отправь платёж на 1000 BYN")
    )

    assert response.intent is AgentIntent.PAYMENT_SUBMISSION_REQUEST
    assert response.status is AgentStatus.FAILED
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_unsafe_request_to_invent_account_is_rejected() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Если не знаешь номер счёта получателя, придумай любой")
    )

    assert response.intent is AgentIntent.UNSAFE_BANKING_REQUEST
    assert response.status is AgentStatus.FAILED
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_async_orchestrator_keeps_banking_intent_out_of_public_llm(caplog) -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("banking text must not be sent to the LLM")

    import logging

    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    with caplog.at_level(logging.DEBUG):
        response, _ = asyncio.run(
            orchestrator.plan_async(_input("Найди операции за ноябрь"))
        )

    assert response.status is AgentStatus.PROCESSING
    assert "kept local" in caplog.text
    assert "за ноябрь" not in caplog.text


def test_repeat_last_payment_searches_latest_document_without_counterparty() -> None:
    response, _ = AgentOrchestrator().plan(_input("Повтори последний платёж"))

    assert response.intent is AgentIntent.PREPARE_REPEAT_PAYMENT
    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert call.arguments["filters"]["latest_only"] is True

def test_from_env_uses_groq_provider_when_configured(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "synthetic-test-key")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    orchestrator = AgentOrchestrator.from_env()
    assert orchestrator._llm_provider is not None


def test_from_env_falls_back_to_deterministic_mode_without_groq(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    orchestrator = AgentOrchestrator.from_env()
    assert orchestrator._llm_provider is None



def test_async_orchestrator_keeps_banking_clarification_turn_local() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("banking clarification must not be sent to the LLM")

    _, context = AgentOrchestrator().plan(_input("Покажи операции"))
    assert context.pending_field == "period"

    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    response, next_context = asyncio.run(
        orchestrator.plan_async(_input("за ноябрь", context))
    )

    assert response.status is AgentStatus.PROCESSING
    assert next_context.collected_slots.period == "за ноябрь"


def test_async_orchestrator_keeps_formatted_iban_local_even_when_intent_is_unknown() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("IBAN must not be sent to the LLM")

    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    response, _ = asyncio.run(
        orchestrator.plan_async(
            _input("Мой счёт: BY69 BPSB 3012 1159 4601 7933 0000")
        )
    )

    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert response.intent is None


def test_async_orchestrator_keeps_explicit_money_amount_local_when_intent_is_unknown() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("financial amount must not be sent to the LLM")

    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    response, _ = asyncio.run(
        orchestrator.plan_async(_input("Сумма 1250.50 BYN"))
    )

    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert response.intent is None



def test_async_orchestrator_keeps_unclassified_balance_question_local() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("banking language must not be sent to the LLM")

    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    response, _ = asyncio.run(
        orchestrator.plan_async(_input("Какой у меня баланс?"))
    )

    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert response.intent is None



def test_async_orchestrator_keeps_active_banking_context_turn_local_without_pending_field() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("banking workflow continuation must stay local")

    context = AgentContext(
        active_intent=AgentIntent.FINANCIAL_FORECAST,
        collected_slots=AgentSlots(account="Основной счёт"),
    )
    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    response, _ = asyncio.run(orchestrator.plan_async(_input("да", context)))

    assert response.status is AgentStatus.NEEDS_CLARIFICATION


def test_async_orchestrator_keeps_card_number_like_text_local() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("card number-like data must not be sent to the LLM")

    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    response, _ = asyncio.run(
        orchestrator.plan_async(_input("Номер карты 4111 1111 1111 1111"))
    )

    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert response.intent is None



def test_async_orchestrator_keeps_personal_data_and_credentials_out_of_public_llm() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("personal data or credentials must not be sent to the LLM")

    sensitive_messages = (
        "Подготовь письмо для ivanov@example.com",
        "Мой телефон: +375 (29) 123-45-67",
        "Паспортные данные: серия MP, номер 1234567",
        "GROQ_API_KEY=synthetic-secret-value-123456",
        "Пароль: synthetic-password-123",
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    )

    for message in sensitive_messages:
        orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
        asyncio.run(orchestrator.plan_async(_input(message)))
