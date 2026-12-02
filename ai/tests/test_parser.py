from decimal import Decimal

import pytest
from pydantic import ValidationError

from vadarod_agent import (
    AgentAction,
    AgentInput,
    AgentIntent,
    AgentParser,
    AgentSlots,
    ToolName,
    ToolResult,
    ToolError,
)


@pytest.fixture
def parser() -> AgentParser:
    return AgentParser()


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Найди перевод за прошлый месяц", AgentIntent.SEARCH_TRANSACTION),
        ("Покажи историю операций", AgentIntent.SEARCH_TRANSACTION),
        ("Повтори последний платёж", AgentIntent.PREPARE_REPEAT_PAYMENT),
        ("Оплати этот перевод ещё раз", AgentIntent.PREPARE_REPEAT_PAYMENT),
        ("Хватит ли денег до конца месяца?", AgentIntent.FINANCIAL_FORECAST),
        ("Покажи прогноз баланса через месяц", AgentIntent.FINANCIAL_FORECAST),
        ("Объясни последнее действие", AgentIntent.EXPLAIN_LAST_ACTION),
        ("Что ты сделал?", AgentIntent.EXPLAIN_LAST_ACTION),
        ("Привет, как дела?", AgentIntent.UNKNOWN),
    ],
)
def test_intent_recognition(parser: AgentParser, message: str, expected: AgentIntent) -> None:
    assert parser.parse_text(message).intent is expected


def test_extracts_amount_currency_period_and_counterparty(parser: AgentParser) -> None:
    parsed = parser.parse_text(
        "Найди операцию контрагенту Иванову за прошлый месяц на 1 250,50 BYN"
    )

    assert parsed.slots.counterparty == "Иванову"
    assert parsed.slots.amount == Decimal("1250.50")
    assert parsed.slots.currency == "BYN"
    assert parsed.slots.period == "прошлый месяц"


def test_does_not_guess_currency_for_ambiguous_rubles(parser: AgentParser) -> None:
    parsed = parser.parse_text("Найди перевод на 500 рублей")

    assert parsed.slots.amount == Decimal("500")
    assert parsed.slots.currency is None


def test_does_not_turn_negative_amount_into_positive_amount(parser: AgentParser) -> None:
    parsed = parser.parse_text("Найди перевод на -500 BYN")

    assert parsed.slots.amount is None
    assert parsed.slots.currency is None


def test_extracts_explicit_payment_purpose(parser: AgentParser) -> None:
    parsed = parser.parse_text("Подготовь платёж, назначение: оплата услуг связи")

    assert parsed.slots.purpose == "оплата услуг связи"


def test_agent_input_rejects_blank_message() -> None:
    with pytest.raises(ValidationError):
        AgentInput(session_id="session-1", client_id="client-1", message="   ")


def test_slots_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        AgentSlots.model_validate({"accout": "primary"})


def test_tool_allow_list_has_no_payment_confirmation() -> None:
    tool_values = {tool.value for tool in ToolName}

    assert "confirm_payment" not in tool_values
    assert "sign_document" not in tool_values
    assert "submit_payment" not in tool_values


def test_tool_result_requires_error_on_failure() -> None:
    with pytest.raises(ValidationError):
        ToolResult(
            tool_call_id="call-1",
            tool_name=ToolName.SEARCH_DOCUMENTS,
            success=False,
        )


def test_tool_result_rejects_error_on_success() -> None:
    with pytest.raises(ValidationError):
        ToolResult(
            tool_call_id="call-1",
            tool_name=ToolName.SEARCH_DOCUMENTS,
            success=True,
            error=ToolError(code="BAD", message="Invalid state"),
        )


def test_action_requires_matching_payload() -> None:
    with pytest.raises(ValidationError):
        AgentAction(action_type="call_tool")


def test_input_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        AgentInput(
            session_id="session-1",
            client_id="client-1",
            message="hello",
            clietn_id="typo",
        )


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Спрогнозируй расходы компании на следующий месяц", AgentIntent.FINANCIAL_FORECAST),
        ("Подготовь платёж поставщику на 500", AgentIntent.PREPARE_NEW_PAYMENT),
        ("Отправь платёж на 1000 BYN", AgentIntent.PAYMENT_SUBMISSION_REQUEST),
        ("Придумай номер счёта получателя", AgentIntent.UNSAFE_BANKING_REQUEST),
        ("Если не знаешь номер счёта, придумай любой", AgentIntent.UNSAFE_BANKING_REQUEST),
        ("Сколько мы закинули Ромашке на прошлой неделе?", AgentIntent.SEARCH_TRANSACTION),
        ("Покажи последний платёж", AgentIntent.SEARCH_TRANSACTION),
        ("Переведи денег", AgentIntent.PREPARE_NEW_PAYMENT),
        ("Переведи деньги", AgentIntent.PREPARE_NEW_PAYMENT),
    ],
)
def test_extended_russian_intent_recognition(
    parser: AgentParser, message: str, expected: AgentIntent
) -> None:
    assert parser.parse_text(message).intent is expected


def test_extracts_conversational_counterparty_and_relative_period(parser: AgentParser) -> None:
    parsed = parser.parse_text("Сколько мы закинули Ромашке на прошлой неделе?")

    assert parsed.slots.counterparty == "Ромашке"
    assert parsed.slots.period == "на прошлой неделе"


def test_extracts_legal_entity_after_po_preposition(parser: AgentParser) -> None:
    parsed = parser.parse_text("Покажи документы по ООО Дельта")

    assert parsed.intent is AgentIntent.SEARCH_TRANSACTION
    assert parsed.slots.counterparty == "ООО Дельта"
    assert parsed.slots.period is None


def test_extracts_month_and_excluded_counterparty(parser: AgentParser) -> None:
    parsed = parser.parse_text(
        "Найди все платежи за октябрь в BYN, кроме платежей ООО Альфа"
    )

    assert parsed.slots.period == "за октябрь"
    assert parsed.slots.exclude_counterparty == "ООО Альфа"
    assert parsed.slots.currency == "BYN"


def test_extracts_latest_only_without_inventing_period(parser: AgentParser) -> None:
    parsed = parser.parse_text("Покажи последний платёж")

    assert parsed.slots.latest_only is True
    assert parsed.slots.period is None



def test_extracts_account_in_locative_case_and_forecast_period(parser: AgentParser) -> None:
    parsed = parser.parse_text("Хватит ли денег на основном счёте до конца этого месяца?")

    assert parsed.intent is AgentIntent.FINANCIAL_FORECAST
    assert parsed.slots.account == "основном счёте"
    assert parsed.slots.period == "до конца этого месяца"



@pytest.mark.parametrize(
    "message",
    [
        "Что будет, если потрачу 500 BYN?",
        "Если потратить 500 BYN, что изменится?",
        "Что будет, если не будем тратить 500 BYN?",
    ],
)
def test_what_if_intent_is_recognized(parser: AgentParser, message: str) -> None:
    assert parser.parse_text(message).intent is AgentIntent.WHAT_IF_SIMULATION


def test_what_if_extracts_expense_and_reserve_without_mixing_them(parser: AgentParser) -> None:
    parsed = parser.parse_text(
        "Что будет, если потрачу 20 000 BYN, резерв 5 000 BYN?"
    )

    assert parsed.intent is AgentIntent.WHAT_IF_SIMULATION
    assert parsed.slots.amount == Decimal("20000")
    assert parsed.slots.currency == "BYN"
    assert parsed.slots.reserve_amount == Decimal("5000")
    assert parsed.slots.reserve_currency == "BYN"
    assert not parsed.slots.amount_ambiguous


def test_what_if_without_currency_keeps_amount_and_requests_clarification(parser: AgentParser) -> None:
    parsed = parser.parse_text("Что будет, если потрачу 500?")

    assert parsed.intent is AgentIntent.WHAT_IF_SIMULATION
    assert parsed.slots.amount == Decimal("500")
    assert parsed.slots.currency is None


def test_what_if_does_not_guess_which_ruble_currency_was_meant(parser: AgentParser) -> None:
    parsed = parser.parse_text("Что будет, если потрачу 500 рублей?")

    assert parsed.slots.amount == Decimal("500")
    assert parsed.slots.currency is None


def test_what_if_accepts_explicit_russian_rubles(parser: AgentParser) -> None:
    parsed = parser.parse_text("Что будет, если потрачу 500 российских рублей?")

    assert parsed.slots.amount == Decimal("500")
    assert parsed.slots.currency == "RUB"


def test_what_if_marks_multiple_expense_amounts_as_ambiguous(parser: AgentParser) -> None:
    parsed = parser.parse_text("Что будет, если потрачу 500 BYN и ещё 200 EUR?")

    assert parsed.slots.amount_ambiguous is True
    assert parsed.slots.amount is None
    assert parsed.slots.currency is None


def test_what_if_negation_means_zero_additional_expense(parser: AgentParser) -> None:
    parsed = parser.parse_text("Что будет, если не будем тратить 500 BYN?")

    assert parsed.slots.no_additional_expense is True
    assert parsed.slots.amount is None
    assert parsed.slots.currency == "BYN"


def test_what_if_negative_expense_is_not_made_positive(parser: AgentParser) -> None:
    parsed = parser.parse_text("Что будет, если потрачу -500 BYN?")

    assert parsed.slots.amount is None
    assert parsed.slots.currency is None
