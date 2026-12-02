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
from vadarod_agent.models import AgentResponse, AgentStatus, ToolCall, ToolError, ToolName, ToolResult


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
    assert tool_call.arguments["filters"]["dateFrom"] == "2026-11-01"
    assert tool_call.arguments["filters"]["dateTo"] == "2026-11-30"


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
            assert message == "transakcije"
            return ParsedMessage(
                intent=AgentIntent.SEARCH_TRANSACTION,
                slots=AgentSlots(period="за прошлый квартал"),
            )

    orchestrator = AgentOrchestrator(llm_provider=FakeProvider())
    response, context = asyncio.run(
        orchestrator.plan_async(_input("transakcije"))
    )

    assert response.status is AgentStatus.PROCESSING
    assert context.collected_slots.period == "за прошлый квартал"
    assert response.actions[0].tool_call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert response.actions[0].tool_call.arguments["filters"]["dateFrom"] == "2026-07-01"
    assert response.actions[0].tool_call.arguments["filters"]["dateTo"] == "2026-09-30"


def test_previous_quarter_is_normalized_to_exact_dates() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Покажи операции за прошлый квартал")
    )

    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert call.arguments["filters"]["dateFrom"] == "2026-07-01"
    assert call.arguments["filters"]["dateTo"] == "2026-09-30"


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


def test_document_search_by_legal_entity_does_not_require_period() -> None:
    response, context = AgentOrchestrator().plan(
        _input("Покажи документы по ООО Дельта")
    )

    assert response.status is AgentStatus.PROCESSING
    assert context.collected_slots.counterparty == "ООО Дельта"
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert call.arguments["filters"] == {"counterparty": "ООО Дельта"}


def test_excluded_counterparty_is_passed_to_search_tool() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Найди платежи за октябрь, кроме ООО Альфа")
    )

    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.arguments["filters"]["exclude_counterparty"] == "ООО Альфа"
    assert call.arguments["filters"]["dateFrom"] == "2026-10-01"
    assert call.arguments["filters"]["dateTo"] == "2026-10-31"


def test_new_payment_request_asks_for_missing_amount_without_creating_payment() -> None:
    response, context = AgentOrchestrator().plan(
        _input("Подготовь платёж поставщику на 500")
    )

    assert response.intent is AgentIntent.PREPARE_NEW_PAYMENT
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "amount"
    assert "валюту" in response.assistant_message
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_incomplete_transfer_collects_required_fields_and_waits_for_confirmation() -> None:
    orchestrator = AgentOrchestrator()

    response, context = orchestrator.plan(_input("Переведи денег"))
    assert response.intent is AgentIntent.PREPARE_NEW_PAYMENT
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "amount"

    response, context = orchestrator.plan(_input("500 BYN", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "counterparty"
    assert context.collected_slots.amount is not None
    assert context.collected_slots.currency == "BYN"

    response, context = orchestrator.plan(_input("ООО Дельта", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "account"
    assert context.collected_slots.counterparty == "ООО Дельта"

    response, context = orchestrator.plan(_input("1234", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "purpose"

    response, context = orchestrator.plan(_input("Оплата поставки", context))
    assert response.status is AgentStatus.AWAITING_CONFIRMATION
    assert context.payment_confirmation_pending is True
    assert context.pending_field is None
    assert all(action.action_type != "call_tool" for action in response.actions)


def _payment_confirmation_context() -> tuple[AgentOrchestrator, AgentResponse, AgentContext]:
    orchestrator = AgentOrchestrator()
    response, context = orchestrator.plan(_input("Подготовь платёж"))
    assert response.intent is AgentIntent.PREPARE_NEW_PAYMENT
    assert context.pending_field == "amount"

    response, context = orchestrator.plan(_input("500 BYN", context))
    assert context.pending_field == "counterparty"
    response, context = orchestrator.plan(_input("ООО АСТРА", context))
    assert context.pending_field == "account"
    response, context = orchestrator.plan(_input("1234", context))
    assert context.collected_slots.account == "1234"
    assert context.pending_field == "purpose"
    response, context = orchestrator.plan(_input("Оплата по договору №15", context))
    assert response.status is AgentStatus.AWAITING_CONFIRMATION
    return orchestrator, response, context


def test_new_payment_review_requires_explicit_yes_or_no_before_bank_write():
    _, response, context = _payment_confirmation_context()
    assert response.required_fields == ["payment_confirmation"]
    assert "ООО АСТРА" in response.assistant_message
    assert "500 BYN" in response.assistant_message
    assert "•••• 1234" in response.assistant_message
    assert context.payment_confirmation_pending is True
    assert context.payment_attempt_id
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_new_payment_creates_draft_only_after_yes_and_approval_is_one_time():
    orchestrator, _, context = _payment_confirmation_context()
    response, approved = orchestrator.plan(_input("да", context))
    call = response.actions[0].tool_call
    assert response.status is AgentStatus.PROCESSING
    assert call is not None and call.tool_name is ToolName.CREATE_PAYMENT_DRAFT
    assert call.tool_call_id == context.payment_attempt_id
    assert call.arguments["validated_payment"] == {
        "account_id": "1234",
        "counterparty": "ООО АСТРА",
        "amount": "500",
        "currency": "BYN",
        "purpose": "Оплата по договору №15",
    }
    assert approved.payment_confirmation_pending is False

    repeated, _ = orchestrator.plan(_input("да", approved))
    assert all(action.action_type != "call_tool" for action in repeated.actions)


def test_new_payment_can_cancel_or_wait_on_ambiguous_confirmation():
    orchestrator, _, context = _payment_confirmation_context()
    ambiguous, still_pending = orchestrator.plan(_input("может быть", context))
    assert ambiguous.status is AgentStatus.AWAITING_CONFIRMATION
    assert still_pending.payment_confirmation_pending is True
    assert all(action.action_type != "call_tool" for action in ambiguous.actions)
    cancelled, cleared = orchestrator.plan(_input("нет", still_pending))
    assert cancelled.status is AgentStatus.COMPLETED
    assert cleared.payment_attempt_id is None
    assert all(action.action_type != "call_tool" for action in cancelled.actions)


def test_full_iban_is_reduced_to_last_four_digits_before_context_storage():
    orchestrator = AgentOrchestrator()
    _, context = orchestrator.plan(_input("Подготовь платёж"))
    _, context = orchestrator.plan(_input("500 BYN", context))
    _, context = orchestrator.plan(_input("ООО АСТРА", context))
    full_iban = "BY69BPSB30121159460179330000"
    response, context = orchestrator.plan(_input(full_iban, context))
    assert context.collected_slots.account == "0000"
    assert full_iban not in str(context.model_dump())
    assert full_iban not in response.assistant_message



def test_new_payment_rejects_non_byn_currency_before_confirmation():
    orchestrator = AgentOrchestrator()
    _, context = orchestrator.plan(_input("Подготовь платёж"))
    response, context = orchestrator.plan(_input("500 EUR", context))

    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "currency"
    assert context.collected_slots.currency is None
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_created_draft_result_is_reviewable_but_not_submitted():
    orchestrator, _, context = _payment_confirmation_context()
    response, pending = orchestrator.plan(_input("да", context))
    call = response.actions[0].tool_call
    result = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        success=True,
        data={"items": [{
            "id": "draft_123",
            "payment_status": "draft",
            "amount": "500.00",
            "currency": "BYN",
            "submitted": False,
        }]},
        source_ids=["draft_123"],
    )

    final, cleared = orchestrator.continue_after_tool_result(_input("да", pending), result)

    assert final.status is AgentStatus.DRAFT_REVIEW_REQUIRED
    assert final.data["type"] == "payment_draft"
    assert final.data["payment"]["id"] == "draft_123"
    assert final.data["payment"]["submitted"] is False
    assert "подписание и отправка не выполнялись" in final.assistant_message.casefold()
    assert cleared.payment_attempt_id is None
    assert cleared.payment_confirmation_pending is False


def test_non_retryable_payment_failure_does_not_offer_recovery():
    orchestrator, _, context = _payment_confirmation_context()
    response, pending = orchestrator.plan(_input("да", context))
    call = response.actions[0].tool_call
    failure = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        success=False,
        error=ToolError(
            code="INVALID_AMOUNT",
            message="Сумма недопустима.",
            retryable=False,
        ),
    )

    failed, cleared = orchestrator.continue_after_tool_result(_input("да", pending), failure)

    assert failed.status is AgentStatus.FAILED
    assert cleared.payment_retry_pending is False
    assert cleared.payment_attempt_id is None
    assert "повторить" not in failed.assistant_message.casefold()


def test_retry_after_ambiguous_create_failure_reuses_same_tool_call_id():
    orchestrator, _, context = _payment_confirmation_context()
    response, pending = orchestrator.plan(_input("да", context))
    call = response.actions[0].tool_call
    failure = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        success=False,
        error=ToolError(code="BANKING_TIMEOUT", message="Timed out", retryable=True),
    )
    failed, retry_context = orchestrator.continue_after_tool_result(_input("да", pending), failure)
    assert failed.status is AgentStatus.FAILED
    assert retry_context.payment_retry_pending is True
    assert retry_context.payment_attempt_id == context.payment_attempt_id

    retry_response, retry_pending = orchestrator.plan(_input("повторить", retry_context))
    retry_call = retry_response.actions[0].tool_call
    assert retry_response.status is AgentStatus.PROCESSING
    assert retry_call is not None and retry_call.tool_call_id == call.tool_call_id
    assert retry_pending.pending_tool_call_id == call.tool_call_id


def test_retry_pending_cannot_be_bypassed_by_a_new_payment_intent():
    orchestrator, _, context = _payment_confirmation_context()
    response, pending = orchestrator.plan(_input("да", context))
    call = response.actions[0].tool_call
    failure = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        success=False,
        error=ToolError(code="BANKING_TIMEOUT", message="Timed out", retryable=True),
    )
    _, retry_context = orchestrator.continue_after_tool_result(_input("да", pending), failure)
    blocked, _ = orchestrator.plan(_input("Подготовь новый платёж", retry_context))
    assert blocked.status is AgentStatus.AWAITING_RECOVERY_DECISION
    assert blocked.required_fields == ["payment_retry"]
    assert all(action.action_type != "call_tool" for action in blocked.actions)



def test_local_persistence_failure_keeps_attempt_recoverable():
    orchestrator, _, context = _payment_confirmation_context()
    response, pending = orchestrator.plan(_input("да", context))
    call = response.actions[0].tool_call
    failure = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.CREATE_PAYMENT_DRAFT,
        success=False,
        error=ToolError(
            code="PAYMENT_DRAFT_LOCAL_PERSIST_FAILED",
            message="Локальное сохранение не удалось.",
            retryable=True,
        ),
    )

    failed, retry_context = orchestrator.continue_after_tool_result(
        _input("да", pending), failure
    )

    assert failed.status is AgentStatus.FAILED
    assert retry_context.payment_retry_pending is True
    assert retry_context.payment_attempt_id == context.payment_attempt_id
    assert "локально" in failed.assistant_message.casefold()

    declined, still_locked = orchestrator.plan(_input("нет", retry_context))
    assert declined.status is AgentStatus.AWAITING_RECOVERY_DECISION
    assert still_locked.payment_retry_pending is True
    assert still_locked.payment_attempt_id == context.payment_attempt_id
    assert "не отменяет" in declined.assistant_message.casefold()

    blocked, blocked_context = orchestrator.plan(
        _input("Подготовь новый платёж", still_locked)
    )
    assert blocked.status is AgentStatus.AWAITING_RECOVERY_DECISION
    assert blocked_context.payment_retry_pending is True
    assert blocked_context.payment_attempt_id == context.payment_attempt_id
    assert all(action.action_type != "call_tool" for action in blocked.actions)

def test_negative_payment_amount_requests_correction_before_search() -> None:
    orchestrator = AgentOrchestrator()

    response, context = orchestrator.plan(_input("Найди платёж на -500 BYN"))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "amount"
    assert "должна быть положительной" in response.assistant_message
    assert all(action.action_type != "call_tool" for action in response.actions)

    response, context = orchestrator.plan(_input("600 BYN", context))
    assert response.status is AgentStatus.PROCESSING
    assert context.pending_field is None
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert call.arguments["filters"]["amount"] == "600"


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



def _forecast_ready_for_accounts():
    orchestrator = AgentOrchestrator()
    response, context = orchestrator.plan(_input("Построй финансовый прогноз"))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION

    response, context = orchestrator.plan(_input("1234", context))
    assert response.status is AgentStatus.NEEDS_CLARIFICATION

    response, context = orchestrator.plan(
        _input("с 01.11.2026 по 30.11.2026", context)
    )
    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.LIST_ACCOUNTS
    return orchestrator, response, context, call


def test_forecast_continuation_rejects_stale_or_mismatched_tool_result() -> None:
    orchestrator, response, context, call = _forecast_ready_for_accounts()
    wrong_result = ToolResult(
        tool_call_id="not-the-pending-call",
        tool_name=ToolName.LIST_ACCOUNTS,
        success=True,
        data={"items": [{"accountSuffix": "1234", "accountNumber": "BY**...1234"}]},
    )

    continued, unchanged = orchestrator.continue_after_tool_result(
        _input("Построй финансовый прогноз", context), wrong_result
    )

    assert continued.status is AgentStatus.FAILED
    assert "не соответствует ожидаемому вызову" in continued.assistant_message
    assert unchanged.pending_tool_call_id == call.tool_call_id


def test_forecast_continuation_selects_account_by_suffix_and_requests_balance() -> None:
    orchestrator, response, context, call = _forecast_ready_for_accounts()
    account_result = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.LIST_ACCOUNTS,
        success=True,
        data={
            "items": [
                {"accountNumber": "BY**...1234", "accountSuffix": "1234", "clientId": 2000000020},
                {"accountNumber": "BY**...9876", "accountSuffix": "9876", "clientId": 2000000020},
            ]
        },
    )

    continued, next_context = orchestrator.continue_after_tool_result(
        _input("Построй финансовый прогноз", context), account_result
    )

    next_call = continued.actions[0].tool_call
    assert continued.status is AgentStatus.PROCESSING
    assert next_call is not None
    assert next_call.tool_name is ToolName.GET_ACCOUNT_BALANCE
    assert next_call.arguments == {"account_id": "1234"}
    assert next_context.forecast_account_reference == "1234"
    assert next_context.pending_tool_call_id == next_call.tool_call_id


def test_forecast_continuation_asks_for_suffix_when_account_label_is_ambiguous() -> None:
    orchestrator = AgentOrchestrator()
    response, context = orchestrator.plan(
        _input("Построй прогноз по основному счёту за ноябрь 2026")
    )
    call = response.actions[0].tool_call
    assert call is not None and call.tool_name is ToolName.LIST_ACCOUNTS

    result = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.LIST_ACCOUNTS,
        success=True,
        data={
            "items": [
                {"accountNumber": "BY**...1234", "accountSuffix": "1234"},
                {"accountNumber": "BY**...9876", "accountSuffix": "9876"},
            ]
        },
    )
    clarification, next_context = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", context), result
    )

    assert clarification.status is AgentStatus.NEEDS_CLARIFICATION
    assert next_context.pending_field == "account"
    assert next_context.collected_slots.account is None
    assert "1234" in clarification.assistant_message
    assert "9876" in clarification.assistant_message


def test_forecast_continuation_uses_balance_then_searches_exact_period() -> None:
    orchestrator, response, context, accounts_call = _forecast_ready_for_accounts()
    accounts_result = ToolResult(
        tool_call_id=accounts_call.tool_call_id,
        tool_name=ToolName.LIST_ACCOUNTS,
        success=True,
        data={"items": [{"accountNumber": "BY**...1234", "accountSuffix": "1234"}]},
    )
    balance_call_response, balance_context = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", context), accounts_result
    )
    balance_call = balance_call_response.actions[0].tool_call
    assert balance_call is not None

    balance_result = ToolResult(
        tool_call_id=balance_call.tool_call_id,
        tool_name=ToolName.GET_ACCOUNT_BALANCE,
        success=True,
        data={
            "items": [{
                "accountNumber": "BY**...1234",
                "clientId": 2000000020,
                "currency": {"code": "933", "alphaCode": "BYN"},
                "balance": "1250.00",
            }]
        },
    )
    documents_response, documents_context = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", balance_context), balance_result
    )

    documents_call = documents_response.actions[0].tool_call
    assert documents_response.status is AgentStatus.PROCESSING
    assert documents_call is not None
    assert documents_call.tool_name is ToolName.SEARCH_DOCUMENTS
    assert documents_call.arguments["filters"] == {
        "account": "1234",
        "dateFrom": "2026-11-01",
        "dateTo": "2026-11-30",
    }
    assert documents_context.forecast_balance == "1250.00"
    assert documents_context.forecast_currency == "BYN"


def test_forecast_does_not_infer_direction_from_document_purpose() -> None:
    orchestrator, _, context, accounts_call = _forecast_ready_for_accounts()
    accounts_result = ToolResult(
        tool_call_id=accounts_call.tool_call_id,
        tool_name=ToolName.LIST_ACCOUNTS,
        success=True,
        data={"items": [{"accountNumber": "BY**...1234", "accountSuffix": "1234"}]},
    )
    balance_response, balance_context = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", context), accounts_result
    )
    balance_call = balance_response.actions[0].tool_call
    balance_result = ToolResult(
        tool_call_id=balance_call.tool_call_id,
        tool_name=ToolName.GET_ACCOUNT_BALANCE,
        success=True,
        data={"items": [{
            "accountNumber": "BY**...1234",
            "currency": {"code": "933", "alphaCode": "BYN"},
            "balance": "1250.00",
        }]},
    )
    docs_response, docs_context = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", balance_context), balance_result
    )
    docs_call = docs_response.actions[0].tool_call
    docs_result = ToolResult(
        tool_call_id=docs_call.tool_call_id,
        tool_name=ToolName.SEARCH_DOCUMENTS,
        success=True,
        data={"items": [{
            "id": "doc-1",
            "date": "2026-11-12",
            "amount": "250.00",
            "currency": "BYN",
            "purpose": "Оплата поставки",
            "status": {"id": 3, "name": "Проведён"},
        }]},
        source_ids=["doc-1"],
    )

    final, cleared = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", docs_context), docs_result
    )

    assert final.status is AgentStatus.FAILED
    assert final.data["calculation"] is None
    assert "направление операции" in final.assistant_message
    assert final.source_ids == ["doc-1"]
    assert cleared.forecast_balance is None


def test_forecast_calculates_only_when_backend_marks_direction_and_inclusion() -> None:
    orchestrator, _, context, accounts_call = _forecast_ready_for_accounts()
    accounts_result = ToolResult(
        tool_call_id=accounts_call.tool_call_id,
        tool_name=ToolName.LIST_ACCOUNTS,
        success=True,
        data={"items": [{"accountNumber": "BY**...1234", "accountSuffix": "1234"}]},
    )
    balance_response, balance_context = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", context), accounts_result
    )
    balance_call = balance_response.actions[0].tool_call
    balance_result = ToolResult(
        tool_call_id=balance_call.tool_call_id,
        tool_name=ToolName.GET_ACCOUNT_BALANCE,
        success=True,
        data={"items": [{
            "accountNumber": "BY**...1234",
            "currency": {"code": "933", "alphaCode": "BYN"},
            "balance": "1250.00",
        }]},
    )
    docs_response, docs_context = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", balance_context), balance_result
    )
    docs_call = docs_response.actions[0].tool_call
    docs_result = ToolResult(
        tool_call_id=docs_call.tool_call_id,
        tool_name=ToolName.SEARCH_DOCUMENTS,
        success=True,
        data={"items": [
            {"id": "in-1", "amount": "300.00", "currency": "BYN", "direction": "inflow", "included_in_forecast": True},
            {"id": "out-1", "amount": "150.00", "currency": "BYN", "direction": "outflow", "included_in_forecast": True},
            {"id": "skip-1", "amount": "50.00", "currency": "BYN", "direction": "outflow", "included_in_forecast": False},
        ]},
        source_ids=["in-1", "out-1"],
    )

    final, _ = orchestrator.continue_after_tool_result(
        _input("Построй прогноз", docs_context), docs_result
    )

    assert final.status is AgentStatus.COMPLETED
    assert final.data["known_inflows"] == "300.00"
    assert final.data["known_outflows"] == "150.00"
    assert final.data["projected_balance"] == "1400.00"


def test_empty_document_search_explains_how_to_refine_filters() -> None:
    response, context = AgentOrchestrator().plan(_input("Покажи последний платёж"))
    call = response.actions[0].tool_call
    assert call is not None

    empty_result = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.SEARCH_DOCUMENTS,
        success=True,
        data={"items": []},
        source_ids=[],
    )
    final, cleared = AgentOrchestrator().continue_after_tool_result(
        _input("Покажи последний платёж", context), empty_result
    )

    assert final.status is AgentStatus.COMPLETED
    assert "не найдено" in final.assistant_message
    assert "расширьте период" in final.assistant_message
    assert "не изменяет" in final.assistant_message
    assert cleared.pending_tool_call_id is None


def test_api_error_explanation_states_failure_and_no_side_effects() -> None:
    orchestrator, _, context, call = _forecast_ready_for_accounts()
    result = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.LIST_ACCOUNTS,
        success=False,
        error=ToolError(
            code="BANKING_API_500",
            message="Банковский сервис временно недоступен.",
            retryable=True,
        ),
    )

    failed, next_context = orchestrator.continue_after_tool_result(
        _input("Построй финансовый прогноз", context), result
    )

    assert failed.status is AgentStatus.FAILED
    assert "временно недоступен" in failed.assistant_message
    assert "остановлен на шаге" in failed.assistant_message
    assert "не изменялись" in failed.assistant_message
    assert "повторите запрос позже" in failed.assistant_message
    assert next_context.pending_tool_call_id is None


def test_tool_result_error_ends_workflow_without_retrying_side_effects() -> None:
    orchestrator, response, context, call = _forecast_ready_for_accounts()
    result = ToolResult(
        tool_call_id=call.tool_call_id,
        tool_name=ToolName.LIST_ACCOUNTS,
        success=False,
        error=ToolError(code="BANKING_TIMEOUT", message="Банковский сервис не ответил.", retryable=True),
    )

    failed, next_context = orchestrator.continue_after_tool_result(
        _input("Построй финансовый прогноз", context), result
    )

    assert failed.status is AgentStatus.FAILED
    assert "не ответил" in failed.assistant_message
    assert next_context.pending_tool_call_id is None



def test_what_if_creates_validated_backend_tool_call_with_reserve() -> None:
    response, context = AgentOrchestrator().plan(
        _input("Что будет, если потрачу 20 000 BYN, резерв 5 000 BYN?")
    )

    assert response.intent is AgentIntent.WHAT_IF_SIMULATION
    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SIMULATE_WHAT_IF
    assert call.arguments == {
        "additional_expense": "20000",
        "currency": "BYN",
        "reserve_amount": "5000",
    }
    assert context.pending_tool_name is ToolName.SIMULATE_WHAT_IF


def test_what_if_collects_currency_in_follow_up_turn() -> None:
    orchestrator = AgentOrchestrator()
    first, context = orchestrator.plan(_input("Что будет, если потрачу 500?"))

    assert first.status is AgentStatus.NEEDS_CLARIFICATION
    assert first.intent is AgentIntent.WHAT_IF_SIMULATION
    assert context.pending_field == "currency"
    assert context.collected_slots.amount == 500

    second, next_context = orchestrator.plan(_input("BYN", context))
    call = second.actions[0].tool_call
    assert second.status is AgentStatus.PROCESSING
    assert call is not None
    assert call.tool_name is ToolName.SIMULATE_WHAT_IF
    assert call.arguments["additional_expense"] == "500"
    assert call.arguments["currency"] == "BYN"
    assert next_context.pending_field is None


def test_what_if_asks_for_one_amount_when_multiple_amounts_are_present() -> None:
    orchestrator = AgentOrchestrator()
    first, context = orchestrator.plan(
        _input("Что будет, если потрачу 500 BYN и ещё 200 EUR?")
    )

    assert first.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "amount"
    assert all(action.action_type != "call_tool" for action in first.actions)

    second, _ = orchestrator.plan(_input("600 BYN", context))
    call = second.actions[0].tool_call
    assert second.status is AgentStatus.PROCESSING
    assert call is not None
    assert call.arguments["additional_expense"] == "600"
    assert call.arguments["currency"] == "BYN"


def test_what_if_rejects_mismatched_reserve_currency() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Что будет, если потрачу 500 BYN, резерв 100 EUR?")
    )

    assert response.status is AgentStatus.FAILED
    assert "Конвертация не выполняется" in response.assistant_message
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_what_if_negated_expense_requests_zero_scenario() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Что будет, если не будем тратить 500 BYN?")
    )

    assert response.intent is AgentIntent.WHAT_IF_SIMULATION
    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SIMULATE_WHAT_IF
    assert call.arguments["additional_expense"] == "0.00"
    assert call.arguments["currency"] == "BYN"


def test_what_if_negative_expense_requires_correction_and_never_calls_tool() -> None:
    response, context = AgentOrchestrator().plan(
        _input("Что будет, если потрачу -500 BYN?")
    )

    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert context.pending_field == "amount"
    assert "не может быть отрицательной" in response.assistant_message
    assert all(action.action_type != "call_tool" for action in response.actions)

def test_affordability_question_is_classified_as_forecast_not_what_if() -> None:
    response, context = AgentOrchestrator().plan(
        _input("Хватит ли денег на расходы до конца месяца?")
    )

    assert response.intent is AgentIntent.FINANCIAL_FORECAST
    assert context.active_intent is AgentIntent.FINANCIAL_FORECAST
    assert response.status is AgentStatus.NEEDS_CLARIFICATION
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_explicit_counterfactual_expense_is_classified_as_what_if() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Что будет, если я потрачу 500 BYN?")
    )

    assert response.intent is AgentIntent.WHAT_IF_SIMULATION
    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SIMULATE_WHAT_IF
    assert call.arguments["additional_expense"] == "500"
    assert call.arguments["currency"] == "BYN"


def test_negated_future_expense_is_not_treated_as_positive_what_if() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Что будет, если я не буду тратить 500 BYN?")
    )

    assert response.intent is AgentIntent.WHAT_IF_SIMULATION
    assert response.status is AgentStatus.PROCESSING
    call = response.actions[0].tool_call
    assert call is not None
    assert call.tool_name is ToolName.SIMULATE_WHAT_IF
    assert call.arguments["additional_expense"] == "0.00"
    assert call.arguments["currency"] == "BYN"


def test_negative_what_if_reserve_fails_without_calling_backend() -> None:
    response, _ = AgentOrchestrator().plan(
        _input("Что будет, если я потрачу 500 BYN и оставлю резерв -100 BYN?")
    )

    assert response.intent is AgentIntent.WHAT_IF_SIMULATION
    assert response.status is AgentStatus.FAILED
    assert "резерв не может быть отрицательным" in response.assistant_message.casefold()
    assert all(action.action_type != "call_tool" for action in response.actions)

def test_capabilities_question_gets_a_useful_answer_without_a_fixed_clarification():
    response, context = AgentOrchestrator().plan(_input("Что ты умеешь?"))

    assert response.status is AgentStatus.COMPLETED
    assert "найти прошлый платёж" in response.assistant_message
    assert "What-if" in response.assistant_message
    assert "реальную отправку платежей не поддерживаются" in response.assistant_message
    assert all(action.action_type != "call_tool" for action in response.actions)
    assert context.active_intent is None


def test_async_capabilities_question_uses_conversational_response_without_intent_call():
    class ConversationalProvider:
        async def understand(self, message: str) -> ParsedMessage:
            raise AssertionError("capabilities question should not need intent classification")

        async def respond(self, message: str) -> str:
            assert message == "Что ты умеешь?"
            return "Могу найти операцию, проверить историю и посчитать What-if сценарий."

    orchestrator = AgentOrchestrator(llm_provider=ConversationalProvider())
    response, _ = asyncio.run(orchestrator.plan_async(_input("Что ты умеешь?")))

    assert response.status is AgentStatus.COMPLETED
    assert response.assistant_message.startswith("Могу найти операцию")
    assert all(action.action_type != "call_tool" for action in response.actions)


def test_async_unknown_non_banking_message_uses_natural_response_after_classification():
    class ConversationalProvider:
        async def understand(self, message: str) -> ParsedMessage:
            return ParsedMessage(intent=AgentIntent.UNKNOWN, slots=AgentSlots())

        async def respond(self, message: str) -> str:
            return f"Естественный ответ на: {message}"

    orchestrator = AgentOrchestrator(llm_provider=ConversationalProvider())
    response, _ = asyncio.run(orchestrator.plan_async(_input("Расскажи о себе")))

    assert response.status is AgentStatus.COMPLETED
    assert response.assistant_message == "Естественный ответ на: Расскажи о себе"
    assert all(action.action_type != "call_tool" for action in response.actions)
