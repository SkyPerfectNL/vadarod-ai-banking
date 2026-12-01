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


def test_new_payment_collects_required_fields_before_creating_draft() -> None:
    orchestrator = AgentOrchestrator()
    response, context = orchestrator.plan(_input("Подготовь платёж поставщику"))
    assert response.intent is AgentIntent.PREPARE_NEW_PAYMENT
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "counterparty"

    response, context = orchestrator.plan(_input("ООО АСТРА", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "amount"

    response, context = orchestrator.plan(_input("5000", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "currency"

    response, context = orchestrator.plan(_input("BYN", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "account"

    response, context = orchestrator.plan(_input("BY69BPSB30121159460179330000", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "purpose"

    response, context = orchestrator.plan(_input("Оплата по договору №15", context))
    assert response.status is AgentStatus.AWAITING_CONFIRMATION
    assert context.payment_confirmation_pending is True
    assert all(action.action_type != "call_tool" for action in response.actions)
    assert "ООО АСТРА" in response.assistant_message
    assert "5000 BYN" in response.assistant_message
    assert "BY69BPSB30121159460179330000" not in response.assistant_message
    assert "BY69…0000" in response.assistant_message

    response, context = orchestrator.plan(_input("да", context))
    assert response.status is AgentStatus.PROCESSING
    assert context.payment_confirmation_pending is False
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.CREATE_PAYMENT_DRAFT
    assert call.arguments["validated_payment"] == {
        "account_id": "BY69BPSB30121159460179330000",
        "counterparty": "ООО АСТРА",
        "amount": "5000",
        "currency": "BYN",
        "purpose": "Оплата по договору №15",
    }


def test_repeated_yes_after_payment_approval_cannot_create_second_draft() -> None:
    context = AgentContext(
        active_intent=AgentIntent.PREPARE_NEW_PAYMENT,
        collected_slots=AgentSlots(
            counterparty="ООО АСТРА",
            amount="5000",
            currency="BYN",
            account="BY69BPSB30121159460179330000",
            purpose="Оплата по договору №15",
        ),
        payment_confirmation_pending=True,
    )
    orchestrator = AgentOrchestrator()

    approved, consumed_context = orchestrator.plan(_input("да", context))
    repeated, _ = orchestrator.plan(_input("да", consumed_context))

    assert approved.status is AgentStatus.PROCESSING
    assert approved.actions[0].tool_call.tool_name is ToolName.CREATE_PAYMENT_DRAFT
    assert repeated.status is AgentStatus.NEEDS_CLARIFICATION
    assert all(action.action_type != "call_tool" for action in repeated.actions)


def test_new_payment_is_cancelled_without_creating_a_draft() -> None:
    orchestrator = AgentOrchestrator()
    context = AgentContext(
        active_intent=AgentIntent.PREPARE_NEW_PAYMENT,
        collected_slots=AgentSlots(
            counterparty="ООО АСТРА",
            amount="5000",
            currency="BYN",
            account="BY69BPSB30121159460179330000",
            purpose="Оплата по договору №15",
        ),
        payment_confirmation_pending=True,
    )

    response, next_context = orchestrator.plan(_input("нет", context))

    assert response.status is AgentStatus.COMPLETED
    assert next_context.payment_confirmation_pending is False
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_new_payment_does_not_create_draft_on_ambiguous_confirmation() -> None:
    orchestrator = AgentOrchestrator()
    context = AgentContext(
        active_intent=AgentIntent.PREPARE_NEW_PAYMENT,
        collected_slots=AgentSlots(
            counterparty="ООО АСТРА",
            amount="5000",
            currency="BYN",
            account="BY69BPSB30121159460179330000",
            purpose="Оплата по договору №15",
        ),
        payment_confirmation_pending=True,
    )

    response, next_context = orchestrator.plan(_input("может быть", context))

    assert response.status is AgentStatus.AWAITING_CONFIRMATION
    assert next_context.payment_confirmation_pending is True
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_new_banking_intent_supersedes_pending_payment_confirmation() -> None:
    context = AgentContext(
        active_intent=AgentIntent.PREPARE_NEW_PAYMENT,
        collected_slots=AgentSlots(
            counterparty="ООО АСТРА",
            amount="5000",
            currency="BYN",
            account="BY69BPSB30121159460179330000",
            purpose="Оплата по договору №15",
        ),
        payment_confirmation_pending=True,
    )

    response, next_context = AgentOrchestrator().plan(
        _input("Построй финансовый прогноз", context)
    )

    assert response.intent is AgentIntent.FINANCIAL_FORECAST
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert next_context.payment_confirmation_pending is False
    assert next_context.pending_field == "account"
    assert all(
        action.tool_call is None or action.tool_call.tool_name is not ToolName.CREATE_PAYMENT_DRAFT
        for action in response.actions
    )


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


def test_async_orchestrator_keeps_banking_intent_local_and_logs_no_details(caplog) -> None:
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
    assert "Banking intent detected" in caplog.text
    assert "за ноябрь" not in caplog.text


def test_repeat_last_payment_searches_latest_document_without_counterparty() -> None:
    response, _ = AgentOrchestrator().plan(_input("Повтори последний платёж"))

    assert response.intent is AgentIntent.PREPARE_REPEAT_PAYMENT
    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert call.arguments["filters"]["latest_only"] is True

def test_async_orchestrator_keeps_new_payment_details_out_of_public_llm() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("banking text must not be sent to the LLM")

    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    response, context = asyncio.run(
        orchestrator.plan_async(_input("Подготовь платёж поставщику на 5000 BYN"))
    )

    assert response.intent is AgentIntent.PREPARE_NEW_PAYMENT
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "account"
    assert context.collected_slots.amount == 5000
    assert context.collected_slots.currency == "BYN"


def test_async_orchestrator_keeps_payment_clarification_and_iban_local() -> None:
    class MustNotBeCalledProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("payment clarification must not be sent to the LLM")

    context = AgentContext(
        active_intent=AgentIntent.PREPARE_NEW_PAYMENT,
        collected_slots=AgentSlots(
            counterparty="ООО АСТРА",
            amount="5000",
            currency="BYN",
        ),
        pending_field="account",
        pending_question="Укажите IBAN.",
    )
    orchestrator = AgentOrchestrator(llm_provider=MustNotBeCalledProvider())
    response, next_context = asyncio.run(
        orchestrator.plan_async(
            _input("BY69BPSB30121159460179330000", context)
        )
    )

    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert next_context.collected_slots.account == "BY69BPSB30121159460179330000"
    assert next_context.pending_field == "purpose"

