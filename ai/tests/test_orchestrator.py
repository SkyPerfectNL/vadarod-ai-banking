from vadarod_agent import AgentContext, AgentInput, AgentIntent, AgentOrchestrator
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

    first_response, first_context = orchestrator.plan(_input("Повтори последний платёж"))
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

    first_response, first_context = orchestrator.plan(_input("Прогноз на последний месяц"))
    assert first_response.status is AgentStatus.NEEDS_CLARIFICATION
    assert first_context.pending_field == "account"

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
    _, context = orchestrator.plan(_input("Повтори последний платёж"))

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
