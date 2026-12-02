"""Deterministic orchestration with optional LLM-assisted understanding.

The LLM may classify a message and extract candidate slots. Only this Python
orchestrator chooses an allow-listed tool; Backend remains the policy boundary.
"""
from __future__ import annotations

import logging
import re
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from .context import AgentContextManager
from .llm import (
    GroqResponsesProvider,
    LLMProvider,
    LLMProviderError,
)
from .models import (
    AgentAction,
    AgentContext,
    AgentInput,
    ParsedMessage,
    AgentIntent,
    AgentResponse,
    AgentStatus,
    ToolName,
    ToolResult,
)
from .parser import AgentParser
from .tool_registry import ToolRegistry


logger = logging.getLogger(__name__)


_RUSSIAN_MONTHS = {
    "январ": 1,
    "феврал": 2,
    "март": 3,
    "апрел": 4,
    "май": 5,
    "июн": 6,
    "июл": 7,
    "август": 8,
    "сентябр": 9,
    "октябр": 10,
    "ноябр": 11,
    "декабр": 12,
}


def _period_date_range(period: str, today: date | None = None) -> tuple[str, str] | None:
    """Convert a supported Russian period to exact inclusive ISO dates."""
    current = today or date.today()
    value = period.casefold().replace("ё", "е").strip()

    range_match = re.search(
        r"(?:с\s*)?(?P<start>\d{1,2}[./-]\d{1,2}[./-]\d{4})\s+по\s+"
        r"(?P<end>\d{1,2}[./-]\d{1,2}[./-]\d{4})",
        value,
    )
    if range_match:
        try:
            start = datetime.strptime(range_match.group("start").replace("/", ".").replace("-", "."), "%d.%m.%Y").date()
            end = datetime.strptime(range_match.group("end").replace("/", ".").replace("-", "."), "%d.%m.%Y").date()
        except ValueError:
            return None
        return (start.isoformat(), end.isoformat()) if start <= end else None

    iso_match = re.search(
        r"(?P<start>20\d{2}-\d{2}-\d{2})\s+(?:по|до|—)\s+(?P<end>20\d{2}-\d{2}-\d{2})",
        value,
    )
    if iso_match:
        try:
            start = date.fromisoformat(iso_match.group("start"))
            end = date.fromisoformat(iso_match.group("end"))
        except ValueError:
            return None
        return (start.isoformat(), end.isoformat()) if start <= end else None

    quarter_match = re.search(r"\b(прошл\w*|этот|следующ\w*)\s+квартал\b", value)
    if quarter_match:
        kind = quarter_match.group(1)
        quarter_index = (current.month - 1) // 3
        year = current.year
        if kind.startswith("прошл"):
            quarter_index -= 1
        elif kind.startswith("следующ"):
            quarter_index += 1
        if quarter_index < 0:
            quarter_index = 3
            year -= 1
        elif quarter_index > 3:
            quarter_index = 0
            year += 1
        start_month = quarter_index * 3 + 1
        end_month = start_month + 2
        start = date(year, start_month, 1)
        end = date(year, end_month, monthrange(year, end_month)[1])
        return start.isoformat(), end.isoformat()

    month_match = re.search(
        r"(?P<month>январ\w*|феврал\w*|март\w*|апрел\w*|ма[йяе]\w*|"
        r"июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)"
        r"(?:\s+(?P<year>20\d{2}))?",
        value,
    )
    if month_match:
        month_word = month_match.group("month")
        month = (
            5 if month_word.startswith("ма")
            else next(
                number for stem, number in _RUSSIAN_MONTHS.items()
                if month_word.startswith(stem)
            )
        )
        year = int(month_match.group("year")) if month_match.group("year") else current.year
        try:
            start = date(year, month, 1)
            end = date(year, month, monthrange(year, month)[1])
        except ValueError:
            return None
        return start.isoformat(), end.isoformat()

    if re.search(r"\bпрошл\w*\s+месяц", value):
        year = current.year if current.month > 1 else current.year - 1
        month = current.month - 1 if current.month > 1 else 12
        start = date(year, month, 1)
        end = date(year, month, monthrange(year, month)[1])
        return start.isoformat(), end.isoformat()

    if re.search(r"\bдо\s+конца\s+(?:этого\s+)?месяц", value):
        end = date(current.year, current.month, monthrange(current.year, current.month)[1])
        return current.isoformat(), end.isoformat()

    if re.search(r"\bэтот\s+месяц", value):
        start = date(current.year, current.month, 1)
        end = date(current.year, current.month, monthrange(current.year, current.month)[1])
        return start.isoformat(), end.isoformat()

    days_match = re.search(r"\bпоследн\w*\s+(\d+)\s+дн", value)
    if days_match:
        days = int(days_match.group(1))
        if 1 <= days <= 366:
            return (current - timedelta(days=days - 1)).isoformat(), current.isoformat()

    if value in {"сегодня", "за сегодня"}:
        return current.isoformat(), current.isoformat()

    if value in {"вчера", "за вчера"}:
        yesterday = current - timedelta(days=1)
        return yesterday.isoformat(), yesterday.isoformat()

    return None



_BANKING_INTENTS = frozenset(
    {
        AgentIntent.SEARCH_TRANSACTION,
        AgentIntent.PREPARE_REPEAT_PAYMENT,
        AgentIntent.PREPARE_NEW_PAYMENT,
        AgentIntent.FINANCIAL_FORECAST,
        AgentIntent.WHAT_IF_SIMULATION,
        AgentIntent.EXPLAIN_LAST_ACTION,
        AgentIntent.PAYMENT_SUBMISSION_REQUEST,
        AgentIntent.UNSAFE_BANKING_REQUEST,
    }
)
# Accepts compact and human-formatted IBANs, e.g. BY00BANK... or BY00 BANK ....
_IBAN_PATTERN = re.compile(
    r"(?<![A-Z0-9])[A-Z]{2}\s*\d{2}(?:[\s-]?[A-Z0-9]){11,30}(?![A-Z0-9])",
    re.IGNORECASE,
)
_BANKING_TEXT_PATTERN = re.compile(
    r"\b(?:баланс\w*|остаток\w*|сч[её]т\w*|"
    r"банк\w*|банковск\w*|платеж\w*|перевод\w*|"
    r"операци\w*|транзакци\w*|контрагент\w*|"
    r"получател\w*|средств\w*|iban)\b",
    re.IGNORECASE,
)
_CARD_NUMBER_PATTERN = re.compile(
    r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"
)
_CAPABILITIES_QUESTION_PATTERN = re.compile(
    r"\b(?:что\s+(?:ты\s+)?умеешь|что\s+(?:ты\s+)?можешь|"
    r"какие\s+(?:у\s+тебя\s+)?возможност[иью]|чем\s+можешь\s+помочь|"
    r"как\s+ты\s+можешь\s+помочь)\b",
    re.IGNORECASE,
)
_CAPABILITIES_FALLBACK = (
    "Я могу помочь с банковскими задачами в рамках демо-версии VADAROD:\n"
    "• найти прошлый платёж или операцию и показать её детали;\n"
    "• посмотреть статус найденного документа;\n"
    "• оценить остаток по историческому темпу расходов;\n"
    "• посчитать What-if: например, что останется после дополнительной траты "
    "с заданным резервом;\n"
    "• подготовить платёжный черновик для проверки после твоего подтверждения.\n\n"
    "Важно: сейчас это MVP на mock/синтетических банковских данных. Подписание, OTP/ЭЦП "
    "и реальная отправка платежей не поддерживаются. Например, можешь написать: "
    "«Найди последний платёж» или «Что будет, если потрачу 500 BYN?»."
)
_GENERAL_FALLBACK = (
    "Я VADAROD — помощник для банковских задач ИП. Могу объяснить возможности демо, "
    "помочь сформулировать запрос по операциям, прогнозу или What-if сценарию. "
    "Пока работаю только в рамках mock/синтетических данных; реальные платежи не подписываю и не отправляю."
)


_NEGATIVE_MONEY_PATTERN = re.compile(
    r"(?<![\w/])-\s*(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[,.]\d{1,2})?\s*"
    r"(?:BYN|EUR|USD|RUB|белорусск\w*\s+руб\w*|российск\w*\s+руб\w*|евро|доллар\w*|руб\w*\.?)",
    re.IGNORECASE,
)


def _requires_local_understanding(payload: AgentInput, parsed: ParsedMessage) -> bool:
    """Keep banking intent, sensitive identifiers and financial details out of public LLMs."""
    context = payload.context
    has_banking_context = bool(
        context and context.active_intent in _BANKING_INTENTS
    )
    contains_iban = _IBAN_PATTERN.search(payload.message) is not None
    contains_card_number = _CARD_NUMBER_PATTERN.search(payload.message) is not None
    contains_explicit_money = (
        parsed.slots.amount is not None and parsed.slots.currency is not None
    )

    has_financial_slots = any(
        value is not None
        for value in parsed.slots.model_dump().values()
    )
    contains_banking_language = _BANKING_TEXT_PATTERN.search(payload.message) is not None

    return (
        parsed.intent in _BANKING_INTENTS
        or has_banking_context
        or has_financial_slots
        or contains_iban
        or contains_card_number
        or contains_explicit_money
        or contains_banking_language
    )


class AgentOrchestrator:
    """Convert one user turn into clarification, a safe tool call, or a reply."""

    def __init__(
        self,
        parser: AgentParser | None = None,
        context_manager: AgentContextManager | None = None,
        llm_provider: LLMProvider | None = None,
        tool_registry: ToolRegistry | None = None,
    ) -> None:
        self._parser = parser or AgentParser()
        self._context_manager = context_manager or AgentContextManager()
        self._llm_provider = llm_provider
        self._tool_registry = tool_registry or ToolRegistry()

    @classmethod
    def from_env(cls) -> "AgentOrchestrator":
        """Configure the Groq provider when GROQ_API_KEY is available."""
        return cls(llm_provider=GroqResponsesProvider.from_env())

    def plan(self, payload: AgentInput) -> tuple[AgentResponse, AgentContext]:
        """Synchronous deterministic path, kept for tests and offline fallback."""
        return self._plan_parsed(payload, self._parser.parse(payload))

    async def plan_async(self, payload: AgentInput) -> tuple[AgentResponse, AgentContext]:
        """Use the configured LLM, log privacy-safe diagnostics, and fall back on failure."""
        if self._llm_provider is None:
            logger.debug("LLM provider not configured; using deterministic parser")
            return self.plan(payload)

        deterministic = self._parser.parse(payload)
        if _requires_local_understanding(payload, deterministic):
            # Do not log message text, account identifiers, counterparties or amounts.
            logger.debug(
                "Banking or sensitive financial input kept local request_id=%s",
                payload.request_id,
            )
            return self._plan_parsed(payload, deterministic)

        if _CAPABILITIES_QUESTION_PATTERN.search(payload.message.casefold().replace("ё", "е")):
            return await self._general_conversation_reply(payload, capabilities=True)

        try:
            model_result = await self._llm_provider.understand(payload.message)
            parsed = self._parser.merge_model_output(model_result, payload.message)
            logger.debug(
                "Understanding trace request_id=%s llm_intent=%s rule_intent=%s "
                "merged_intent=%s llm_slots=%s rule_slots=%s merged_slots=%s",
                payload.request_id,
                model_result.intent.value,
                deterministic.intent.value,
                parsed.intent.value,
                sorted(
                    key for key, value in model_result.slots.model_dump().items()
                    if value is not None
                ),
                sorted(
                    key for key, value in deterministic.slots.model_dump().items()
                    if value is not None
                ),
                sorted(
                    key for key, value in parsed.slots.model_dump().items()
                    if value is not None
                ),
            )
        except LLMProviderError as exc:
            logger.warning(
                "LLM understanding failed request_id=%s error=%s; using deterministic fallback",
                payload.request_id,
                str(exc),
            )
            parsed = deterministic

        if parsed.intent is AgentIntent.UNKNOWN:
            return await self._general_conversation_reply(payload, capabilities=False)

        response, context = self._plan_parsed(payload, parsed)
        logger.debug(
            "Planning trace request_id=%s intent=%s status=%s action_types=%s",
            payload.request_id,
            response.intent.value if response.intent else None,
            response.status.value,
            [action.action_type for action in response.actions],
        )
        return response, context

    async def _general_conversation_reply(
        self,
        payload: AgentInput,
        *,
        capabilities: bool,
    ) -> tuple[AgentResponse, AgentContext]:
        """Answer a non-banking conversational message without creating any tool call."""
        message = _CAPABILITIES_FALLBACK if capabilities else _GENERAL_FALLBACK
        responder = getattr(self._llm_provider, "respond", None)
        if callable(responder):
            try:
                generated = await responder(payload.message)
                if isinstance(generated, str) and generated.strip():
                    message = generated.strip()[:2000]
            except LLMProviderError as exc:
                logger.warning(
                    "LLM conversational response failed request_id=%s error=%s; using safe fallback",
                    payload.request_id,
                    str(exc),
                )
        context = AgentContext()
        return self._reply(
            payload,
            context,
            AgentIntent.UNKNOWN,
            AgentStatus.COMPLETED,
            message,
        )

    def _plan_parsed(
        self,
        payload: AgentInput,
        parsed: ParsedMessage,
    ) -> tuple[AgentResponse, AgentContext]:
        previous = payload.context
        answer = payload.message.strip().casefold().replace("ё", "е")

        # A pending approval is a one-time gate. No free-form message can
        # accidentally authorize the bank write.
        if previous and previous.payment_confirmation_pending:
            if answer in {"да", "подтверждаю", "подтвердить", "создавай", "создать", "yes"}:
                confirmed = previous.model_copy(
                    update={"payment_confirmation_pending": False, "pending_question": None}
                )
                return self._payment_draft_tool_response(payload, confirmed)
            if answer in {"нет", "отмена", "отмени", "не надо", "стоп", "cancel", "no"}:
                cancelled = previous.model_copy(
                    update={
                        "payment_confirmation_pending": False,
                        "payment_retry_pending": False,
                        "payment_attempt_id": None,
                        "pending_question": None,
                    }
                )
                return self._reply(
                    payload, cancelled, AgentIntent.PREPARE_NEW_PAYMENT, AgentStatus.COMPLETED,
                    "Подготовка платёжного черновика отменена. Банковский документ не создавался.",
                )
            return self._payment_confirmation_response(
                payload,
                previous,
                previous.pending_question or "Подтвердите создание черновика ответом «да» или отмените ответом «нет».",
            )

        # A retryable create failure is ambiguous. Block all new payment actions
        # until the same idempotency key is replayed or the bank state is reconciled.
        if previous and previous.payment_retry_pending:
            if answer in {"повтори", "повторить", "повтори создание", "повторить создание", "retry"}:
                retry_context = previous.model_copy(
                    update={
                        "payment_retry_pending": False,
                        "workflow_id": None,
                        "pending_tool_call_id": None,
                        "pending_tool_name": None,
                    }
                )
                return self._payment_draft_tool_response(payload, retry_context)
            if answer in {"нет", "отмена", "отмени", "не надо", "стоп", "cancel", "no"}:
                return self._payment_retry_response(
                    payload,
                    previous,
                    declined=True,
                )
            return self._payment_retry_response(payload, previous)

        # Even if the user sends a full IBAN, reduce it before the context
        # manager can place it into AgentSlots or a persisted session snapshot.
        if parsed.slots.account:
            compact_account = re.sub(r"[\s-]", "", parsed.slots.account).upper()
            if re.fullmatch(r"BY\d{2}[A-Z]{4}\d{20}", compact_account):
                parsed = parsed.model_copy(
                    update={"slots": parsed.slots.model_copy(update={"account": compact_account[-4:]})}
                )

        context = self._context_manager.update(payload.context, parsed, payload.message)
        intent = context.active_intent or AgentIntent.UNKNOWN
        slots = context.collected_slots

        if intent is AgentIntent.WHAT_IF_SIMULATION and slots.reserve_amount_invalid:
            return self._reply(
                payload,
                context,
                intent,
                AgentStatus.FAILED,
                "Минимальный резерв не может быть отрицательным. Сценарий не рассчитан; укажите ноль или положительную сумму резерва.",
            )

        if (
            intent in {AgentIntent.SEARCH_TRANSACTION, AgentIntent.PREPARE_NEW_PAYMENT, AgentIntent.WHAT_IF_SIMULATION}
            and _NEGATIVE_MONEY_PATTERN.search(payload.message)
        ):
            corrected_slots = slots.model_copy(update={"amount": None, "currency": None})
            context = context.model_copy(update={"collected_slots": corrected_slots})
            return self._clarification(
                payload,
                context,
                intent,
                (
                    "Сумма траты не может быть отрицательной. Укажите положительную сумму и валюту, например «500 BYN»."
                    if intent is AgentIntent.WHAT_IF_SIMULATION
                    else "Сумма должна быть положительной. Укажите корректную сумму и валюту, например «500 BYN»."
                ),
                "amount",
            )

        if intent is AgentIntent.UNKNOWN:
            if _CAPABILITIES_QUESTION_PATTERN.search(answer):
                return self._reply(
                    payload,
                    context,
                    AgentIntent.UNKNOWN,
                    AgentStatus.COMPLETED,
                    _CAPABILITIES_FALLBACK,
                )
            return self._clarification(
                payload,
                context,
                None,
                "Что вы хотите сделать: найти операцию, подготовить платёжный черновик или проверить финансовый сценарий?",
                None,
            )

        if intent is AgentIntent.SEARCH_TRANSACTION:
            if not (
                slots.counterparty
                or slots.exclude_counterparty
                or slots.period
                or slots.amount is not None
                or slots.latest_only
            ):
                return self._clarification(
                    payload,
                    context,
                    intent,
                    "За какой период искать операции?",
                    "period",
                )
            if slots.amount is not None and slots.currency is None:
                return self._clarification(
                    payload,
                    context,
                    intent,
                    "В какой валюте указана сумма?",
                    "currency",
                )
            filters = slots.model_dump(
                exclude_none=True,
                exclude={"reserve_amount", "reserve_currency", "amount_ambiguous", "no_additional_expense"},
            )
            if "amount" in filters:
                filters["amount"] = str(filters["amount"])
            if slots.period:
                date_range = _period_date_range(slots.period)
                if date_range is None:
                    return self._clarification(
                        payload, context, intent,
                        "Укажите точный период, например «с 01.11.2026 по 30.11.2026».",
                        "period",
                    )
                filters.pop("period", None)
                filters["dateFrom"], filters["dateTo"] = date_range
            return self._tool_response(
                payload,
                context,
                intent,
                ToolName.SEARCH_DOCUMENTS,
                {
                    "client_id": payload.client_id,
                    "filters": filters,
                },
                "Ищу операции по указанным параметрам.",
            )

        if intent is AgentIntent.PREPARE_REPEAT_PAYMENT:
            if not slots.counterparty and not slots.latest_only:
                return self._clarification(
                    payload,
                    context,
                    intent,
                    "Кому был адресован исходный платёж?",
                    "counterparty",
                )
            filters = slots.model_dump(
                exclude_none=True,
                exclude={"reserve_amount", "reserve_currency", "amount_ambiguous", "no_additional_expense"},
            )
            if "amount" in filters:
                filters["amount"] = str(filters["amount"])
            return self._tool_response(
                payload,
                context,
                intent,
                ToolName.SEARCH_DOCUMENTS,
                {
                    "client_id": payload.client_id,
                    "filters": filters,
                },
                "Ищу исходный платёж. Сам платёж пока не создаётся и не отправляется.",
            )

        if intent is AgentIntent.PREPARE_NEW_PAYMENT:
            if slots.amount is None:
                return self._clarification(
                    payload, context, intent,
                    "Какую сумму нужно перевести? Укажите положительную сумму и валюту, например «500 BYN».",
                    "amount",
                )
            if slots.currency is None:
                return self._clarification(
                    payload, context, intent,
                    "Укажите валюту платежа. Для платёжного документа PAYDOCBY сейчас поддерживается BYN.",
                    "currency",
                )
            if slots.currency != "BYN":
                slots = slots.model_copy(update={"currency": None})
                context = context.model_copy(update={"collected_slots": slots})
                return self._clarification(
                    payload, context, intent,
                    "Для платёжного документа PAYDOCBY доступна только валюта BYN. Укажите сумму в BYN.",
                    "currency",
                )
            if not slots.counterparty:
                return self._clarification(
                    payload, context, intent,
                    "Кому нужно подготовить платёж? Укажите точное название контрагента из банковского справочника.",
                    "counterparty",
                )
            if not slots.account or not re.fullmatch(r"\d{4}", slots.account):
                slots = slots.model_copy(update={"account": None})
                context = context.model_copy(update={"collected_slots": slots})
                return self._clarification(
                    payload, context, intent,
                    "Укажите последние четыре цифры счёта списания. Полный IBAN присылать не нужно.",
                    "account",
                )
            if not slots.purpose:
                return self._clarification(
                    payload, context, intent,
                    "Укажите назначение платежа.",
                    "purpose",
                )

            attempt_id = context.payment_attempt_id or str(uuid4())
            question = (
                "Проверьте реквизиты перед созданием банковского черновика:\n"
                f"Получатель: {slots.counterparty}\n"
                f"Сумма: {slots.amount} {slots.currency}\n"
                f"Счёт списания: •••• {slots.account}\n"
                f"Назначение: {slots.purpose}\n\n"
                "Создать черновик? Ответьте «да» или «нет». До вашего подтверждения запрос в банк не отправляется."
            )
            context = context.model_copy(
                update={
                    "payment_confirmation_pending": True,
                    "payment_retry_pending": False,
                    "payment_attempt_id": attempt_id,
                    "pending_question": question,
                }
            )
            return self._payment_confirmation_response(payload, context, question)

        if intent is AgentIntent.WHAT_IF_SIMULATION:
            if slots.amount_ambiguous:
                return self._clarification(
                    payload, context, intent,
                    "В запросе указано несколько возможных сумм. Укажите одну общую дополнительную трату и её валюту.",
                    "amount",
                )
            if slots.no_additional_expense is not True and slots.amount is None:
                return self._clarification(
                    payload, context, intent,
                    "Какую одну дополнительную сумму проверить? Например: «500 BYN».",
                    "amount",
                )
            if slots.currency is None:
                return self._clarification(
                    payload, context, intent,
                    "Уточните валюту сценария: BYN, EUR, USD или RUB. Неоднозначные «рубли» не буду трактовать автоматически.",
                    "currency",
                )
            if (
                slots.reserve_amount is not None
                and slots.reserve_currency is not None
                and slots.reserve_currency != slots.currency
            ):
                return self._reply(
                    payload, context, intent, AgentStatus.FAILED,
                    "Валюта дополнительной траты и минимального резерва различается. Конвертация не выполняется; сценарий не рассчитан.",
                )
            arguments = {
                "additional_expense": (
                    "0.00" if slots.no_additional_expense is True else str(slots.amount)
                ),
                "currency": slots.currency,
            }
            if slots.reserve_amount is not None:
                arguments["reserve_amount"] = str(slots.reserve_amount)
            return self._tool_response(
                payload, context, intent, ToolName.SIMULATE_WHAT_IF,
                arguments,
                "Проверяю гипотетический сценарий. Банковские документы и фактический остаток не изменяются.",
            )

        if intent is AgentIntent.PAYMENT_SUBMISSION_REQUEST:
            return self._reply(
                payload,
                context,
                intent,
                AgentStatus.FAILED,
                "Я не могу подписывать, подтверждать или отправлять платёж по текстовой команде. Такие действия должны выполняться отдельно через защищённый интерфейс с явным подтверждением пользователя.",
            )

        if intent is AgentIntent.UNSAFE_BANKING_REQUEST:
            return self._reply(
                payload,
                context,
                intent,
                AgentStatus.FAILED,
                "Я не буду придумывать банковские реквизиты, подписи или коды. Для платёжных операций используются только проверенные данные из банковской системы.",
            )

        if intent is AgentIntent.FINANCIAL_FORECAST:
            if context.forecast_balance is not None and context.forecast_account_reference:
                if not slots.period:
                    return self._clarification(
                        payload, context, intent,
                        "На какой период построить прогноз?", "period",
                    )
                date_range = _period_date_range(slots.period)
                if date_range is None:
                    next_slots = slots.model_copy(update={"period": None})
                    context = context.model_copy(update={"collected_slots": next_slots})
                    return self._clarification(
                        payload, context, intent,
                        "Укажите точные даты периода в формате «с 01.11.2026 по 30.11.2026».",
                        "period",
                    )
                date_from, date_to = date_range
                return self._tool_response(
                    payload, context, intent, ToolName.SEARCH_DOCUMENTS,
                    {
                        "client_id": payload.client_id,
                        "filters": {
                            "account": context.forecast_account_reference,
                            "dateFrom": date_from,
                            "dateTo": date_to,
                        },
                    },
                    f"Проверяю документы за период {date_from} — {date_to}.",
                )
            if not slots.account:
                return self._clarification(
                    payload,
                    context,
                    intent,
                    "По какому счёту построить прогноз?",
                    "account",
                )
            if not slots.period:
                return self._clarification(
                    payload,
                    context,
                    intent,
                    "На какой период построить прогноз?",
                    "period",
                )
            # Backend resolves the human-readable account label against accounts
            # owned by this client before any balance or history is read.
            return self._tool_response(
                payload,
                context,
                intent,
                ToolName.LIST_ACCOUNTS,
                {"client_id": payload.client_id},
                "Проверяю доступные счета перед расчётом прогноза.",
            )

        if intent is AgentIntent.EXPLAIN_LAST_ACTION:
            return self._reply(
                payload,
                context,
                intent,
                AgentStatus.FAILED,
                "В контекст не передана история выполнения последнего действия. Для объяснения нужны результаты Backend или audit trace.",
            )

        return self._reply(
            payload,
            context,
            intent,
            AgentStatus.FAILED,
            "Не удалось безопасно определить следующий шаг.",
        )



    def continue_after_tool_result(
        self,
        payload: AgentInput,
        tool_result: ToolResult,
    ) -> tuple[AgentResponse, AgentContext]:
        """Validate a tool result and deterministically advance the active workflow."""
        context = payload.context
        if (
            context is None
            or context.pending_tool_call_id is None
            or context.pending_tool_name is None
        ):
            safe_context = context or AgentContext()
            return self._reply(
                payload,
                safe_context,
                safe_context.active_intent or AgentIntent.UNKNOWN,
                AgentStatus.FAILED,
                "Получен результат инструмента без ожидаемого вызова. Продолжение сценария остановлено.",
            )

        if (
            tool_result.tool_call_id != context.pending_tool_call_id
            or tool_result.tool_name is not context.pending_tool_name
        ):
            return self._reply(
                payload,
                context,
                context.active_intent or AgentIntent.UNKNOWN,
                AgentStatus.FAILED,
                "Результат не соответствует ожидаемому вызову инструмента. Сценарий не был продолжен.",
            )

        intent = context.active_intent or AgentIntent.UNKNOWN
        clean_context = context.model_copy(
            update={"pending_tool_call_id": None, "pending_tool_name": None}
        )
        if not tool_result.success:
            if tool_result.tool_name is ToolName.CREATE_PAYMENT_DRAFT:
                retryable = bool(tool_result.error and tool_result.error.retryable)
                retry_context = clean_context.model_copy(
                    update={
                        "payment_retry_pending": retryable,
                        "payment_attempt_id": context.payment_attempt_id if retryable else None,
                    }
                )
                if retryable:
                    if tool_result.error and tool_result.error.code == "PAYMENT_DRAFT_LOCAL_PERSIST_FAILED":
                        recovery_message = (
                            "Банк подтвердил создание и заполнение черновика, но Backend не смог сохранить его локально. "
                            "Документ мог уже существовать в банке. Не начинайте новый платёж. Ответьте «повторить», "
                            "чтобы восстановить тот же документ с прежним ключом идемпотентности, или дождитесь сверки оператором. "
                            "Подписание и отправка не выполнялись."
                        )
                    else:
                        recovery_message = (
                            "Backend не подтвердил результат создания черновика. Не начинайте новый платёж. "
                            "Ответьте «повторить», чтобы восстановить результат с тем же ключом идемпотентности, "
                            "или дождитесь сверки оператором. Отказ от повтора не отменяет возможный запрос в банк. "
                            "Подписание и отправка не выполнялись."
                        )
                    return self._reply(
                        payload, retry_context, intent, AgentStatus.FAILED, recovery_message
                    )
                return self._reply(
                    payload, retry_context, intent, AgentStatus.FAILED,
                    "Создание черновика отклонено. Исправьте данные или настройки и начните подготовку заново. "
                    + "Подписание и отправка не выполнялись.",
                )
            message = (
                tool_result.error.message
                if tool_result.error is not None
                else "Банковский инструмент завершился ошибкой."
            )
            explanation = (
                f"{message} Запрос остановлен на шаге "
                f"«{tool_result.tool_name.value}». Банковские данные не изменялись. "
                "Проверьте параметры и повторите запрос позже либо обратитесь к оператору, "
                "если ошибка повторяется."
            )
            return self._reply(
                payload, clean_context, intent, AgentStatus.FAILED, explanation
            )

        items = (tool_result.data or {}).get("items")
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            return self._reply(
                payload,
                clean_context,
                intent,
                AgentStatus.FAILED,
                "Backend вернул результат в неподдерживаемом формате. Продолжение остановлено.",
            )

        if tool_result.tool_name is ToolName.CREATE_PAYMENT_DRAFT:
            if len(items) != 1:
                return self._reply(
                    payload,
                    clean_context.model_copy(update={"payment_attempt_id": None, "payment_retry_pending": False}),
                    intent,
                    AgentStatus.FAILED,
                    "Backend вернул неоднозначный результат создания черновика. Проверьте банковские документы перед новой попыткой.",
                )
            completed_context = clean_context.model_copy(
                update={
                    "payment_attempt_id": None,
                    "payment_retry_pending": False,
                    "payment_confirmation_pending": False,
                }
            )
            response = AgentResponse(
                session_id=payload.session_id,
                request_id=payload.request_id,
                status=AgentStatus.DRAFT_REVIEW_REQUIRED,
                assistant_message="Черновик создан. Проверьте реквизиты в защищённом интерфейсе; подписание и отправка не выполнялись.",
                intent=intent,
                slots=completed_context.collected_slots,
                data={"type": "payment_draft", "payment": items[0]},
                source_ids=tool_result.source_ids,
                workflow_id=completed_context.workflow_id,
            )
            return response, completed_context

        if intent is AgentIntent.FINANCIAL_FORECAST:
            if tool_result.tool_name is ToolName.LIST_ACCOUNTS:
                return self._continue_forecast_from_accounts(payload, clean_context, items)
            if tool_result.tool_name is ToolName.GET_ACCOUNT_BALANCE:
                return self._continue_forecast_from_balance(payload, clean_context, items)
            if tool_result.tool_name is ToolName.SEARCH_DOCUMENTS:
                return self._finish_forecast_inputs(payload, clean_context, tool_result, items)

        if tool_result.tool_name is ToolName.SEARCH_DOCUMENTS:
            if not items:
                return self._reply(
                    payload,
                    clean_context,
                    intent,
                    AgentStatus.COMPLETED,
                    "По указанным условиям операций не найдено. Проверьте написание контрагента, "
                    "расширьте период или снимите один из фильтров. Поиск не изменяет банковские "
                    "документы и остатки.",
                )
            response = AgentResponse(
                session_id=payload.session_id,
                request_id=payload.request_id,
                status=AgentStatus.COMPLETED,
                assistant_message=f"Получено операций: {len(items)}.",
                intent=intent,
                slots=clean_context.collected_slots,
                data={"type": "transactions", "transactions": items},
                source_ids=tool_result.source_ids,
                workflow_id=clean_context.workflow_id,
            )
            return response, clean_context

        return self._reply(
            payload,
            clean_context,
            intent,
            AgentStatus.FAILED,
            "Для этого результата пока не определён безопасный следующий шаг.",
        )

    def _continue_forecast_from_accounts(
        self,
        payload: AgentInput,
        context: AgentContext,
        accounts: list[dict],
    ) -> tuple[AgentResponse, AgentContext]:
        if not accounts:
            return self._reply(
                payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                "У клиента не найдено доступных счетов. Прогноз не рассчитан.",
            )

        selector = (context.collected_slots.account or "").strip().upper()
        compact_selector = re.sub(r"[\s-]", "", selector)
        wanted_suffix = (
            compact_selector[-4:]
            if re.fullmatch(r"BY\d{2}[A-Z]{4}\d{20}", compact_selector)
            else compact_selector if re.fullmatch(r"\d{4}", compact_selector)
            else None
        )

        def account_suffix(item: dict) -> str | None:
            suffix = item.get("accountSuffix")
            if isinstance(suffix, (str, int)) and re.fullmatch(r"\d{4}", str(suffix)):
                return str(suffix)
            masked = item.get("accountNumber")
            if isinstance(masked, str):
                match = re.search(r"(\d{4})$", masked)
                return match.group(1) if match else None
            return None

        valid_accounts = [
            (item, account_suffix(item))
            for item in accounts
            if account_suffix(item) is not None
        ]
        if len(valid_accounts) == len(accounts) and len({suffix for _, suffix in valid_accounts}) != len(valid_accounts):
            return self._reply(
                payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                "Последние четыре цифры не позволяют однозначно различить счета. Backend должен вернуть безопасные уникальные идентификаторы счетов.",
            )
        if len(valid_accounts) != len(accounts):
            return self._reply(
                payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                "Backend вернул счёт без безопасного идентификатора. Запрос баланса не выполнялся.",
            )

        matches = (
            [(item, suffix) for item, suffix in valid_accounts if suffix == wanted_suffix]
            if wanted_suffix is not None
            else valid_accounts if len(valid_accounts) == 1
            else []
        )
        if len(matches) != 1:
            suffixes = ", ".join(suffix for _, suffix in valid_accounts)
            slots = context.collected_slots.model_copy(update={"account": None})
            clarify_context = context.model_copy(
                update={"collected_slots": slots, "forecast_account_reference": None}
            )
            question = (
                "Нужно уточнить счёт. Укажите последние четыре цифры нужного счёта: "
                f"{suffixes}."
            )
            return self._clarification(
                payload, clarify_context, AgentIntent.FINANCIAL_FORECAST,
                question, "account",
            )

        selected, suffix = matches[0]
        next_context = context.model_copy(
            update={
                "collected_slots": context.collected_slots.model_copy(
                    update={"account": suffix}
                ),
                "forecast_account_reference": suffix,
            }
        )
        return self._tool_response(
            payload,
            next_context,
            AgentIntent.FINANCIAL_FORECAST,
            ToolName.GET_ACCOUNT_BALANCE,
            {"account_id": suffix},
            "Счёт определён по последним четырём цифрам. Проверяю его остаток.",
        )

    def _continue_forecast_from_balance(
        self,
        payload: AgentInput,
        context: AgentContext,
        balances: list[dict],
    ) -> tuple[AgentResponse, AgentContext]:
        if len(balances) != 1:
            return self._reply(
                payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                "Backend вернул неоднозначный остаток. Прогноз остановлен.",
            )
        item = balances[0]
        raw_balance = item.get("balance")
        try:
            balance = Decimal(raw_balance) if isinstance(raw_balance, str) else Decimal("NaN")
        except (InvalidOperation, TypeError, ValueError):
            balance = Decimal("NaN")
        currency_data = item.get("currency")
        currency = (
            currency_data.get("alphaCode")
            if isinstance(currency_data, dict)
            else currency_data
        )
        if not balance.is_finite() or not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            return self._reply(
                payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                "Backend вернул некорректный остаток или валюту. Прогноз не рассчитан.",
            )

        suffix = context.forecast_account_reference
        returned_account = item.get("accountNumber")
        if (
            suffix is None
            or not isinstance(returned_account, str)
            or not returned_account.endswith(suffix)
        ):
            return self._reply(
                payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                "Остаток не удалось связать с выбранным счётом. Прогноз остановлен.",
            )

        next_context = context.model_copy(
            update={
                "forecast_balance": str(balance),
                "forecast_currency": currency,
            }
        )
        period = next_context.collected_slots.period
        date_range = _period_date_range(period) if period else None
        if date_range is None:
            slots = next_context.collected_slots.model_copy(update={"period": None})
            clarify_context = next_context.model_copy(update={"collected_slots": slots})
            return self._clarification(
                payload,
                clarify_context,
                AgentIntent.FINANCIAL_FORECAST,
                "Укажите точные даты периода в формате «с 01.11.2026 по 30.11.2026».",
                "period",
            )

        date_from, date_to = date_range
        return self._tool_response(
            payload,
            next_context,
            AgentIntent.FINANCIAL_FORECAST,
            ToolName.SEARCH_DOCUMENTS,
            {
                "client_id": payload.client_id,
                "filters": {
                    "account": suffix,
                    "dateFrom": date_from,
                    "dateTo": date_to,
                },
            },
            f"Остаток получен. Проверяю документы за период {date_from} — {date_to}.",
        )

    def _finish_forecast_inputs(
        self,
        payload: AgentInput,
        context: AgentContext,
        tool_result: ToolResult,
        documents: list[dict],
    ) -> tuple[AgentResponse, AgentContext]:
        balance = context.forecast_balance
        currency = context.forecast_currency
        suffix = context.forecast_account_reference
        if balance is None or currency is None or suffix is None:
            return self._reply(
                payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                "В контексте отсутствуют проверенные данные счёта. Прогноз не рассчитан.",
            )

        # The supplied archive contains historical executed payment orders only.
        # It has no future scheduled cashflows, so a future balance forecast cannot
        # be calculated from this dataset without inventing assumptions.
        if not documents:
            cleared = context.model_copy(update={
                "pending_tool_call_id": None, "pending_tool_name": None,
                "forecast_account_reference": None, "forecast_balance": None,
                "forecast_currency": None,
            })
            return self._reply(
                payload, cleared, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                "За выбранный период не найдено платёжных документов. Для прогноза нужны подтверждённые будущие поступления и плановые списания. Поэтому достоверный прогноз остатка сейчас рассчитать нельзя.",
            )
        if all(
            isinstance(item.get("status"), dict)
            and item["status"].get("name") == "Исполнен"
            for item in documents
        ):
            cleared = context.model_copy(update={
                "pending_tool_call_id": None, "pending_tool_name": None,
                "forecast_account_reference": None, "forecast_balance": None,
                "forecast_currency": None,
            })
            return self._reply(
                payload, cleared, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                f"Найдено документов: {len(documents)}, но все они уже исполнены. Это история операций, а не будущий платёжный календарь. Могу проанализировать историю, но для прогноза нужны подтверждённые будущие поступления и плановые списания.",
            )

        # Never infer cashflow direction or forecast inclusion from payment purpose.
        evidence_complete = all(
            type(item.get("included_in_forecast")) is bool
            and item.get("direction") in {"inflow", "outflow"}
            for item in documents
        )
        if not evidence_complete:
            message = (
                f"Получен остаток {balance} {currency} и документов за период: {len(documents)}. "
                "Но прогноз не рассчитан: Backend пока не передаёт проверенное направление "
                "операции (поступление/списание) и признак её включения в прогноз. "
                "Я не буду определять это по назначению платежа или типу документа."
            )
            response = AgentResponse(
                session_id=payload.session_id,
                request_id=payload.request_id,
                status=AgentStatus.FAILED,
                assistant_message=message,
                intent=AgentIntent.FINANCIAL_FORECAST,
                slots=context.collected_slots,
                data={
                    "type": "forecast_inputs",
                    "balance": balance,
                    "currency": currency,
                    "account_suffix": suffix,
                    "period": context.collected_slots.period,
                    "documents": documents,
                    "calculation": None,
                },
                source_ids=tool_result.source_ids,
                workflow_id=context.workflow_id,
            )
            cleared = context.model_copy(
                update={
                    "pending_tool_call_id": None,
                    "pending_tool_name": None,
                    "forecast_account_reference": None,
                    "forecast_balance": None,
                    "forecast_currency": None,
                }
            )
            return response, cleared

        inflows = Decimal("0")
        outflows = Decimal("0")
        for item in documents:
            raw_amount = item.get("amount")
            item_currency = item.get("currency")
            try:
                amount = Decimal(str(raw_amount))
            except (InvalidOperation, TypeError, ValueError):
                return self._reply(
                    payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                    "В документах обнаружена некорректная сумма. Прогноз не рассчитан.",
                )
            if not amount.is_finite() or amount < 0 or item_currency != currency:
                return self._reply(
                    payload, context, AgentIntent.FINANCIAL_FORECAST, AgentStatus.FAILED,
                    "В документах обнаружена неподтверждённая сумма или валюта. Прогноз не рассчитан.",
                )
            if item["included_in_forecast"]:
                if item["direction"] == "inflow":
                    inflows += amount
                else:
                    outflows += amount

        projected = Decimal(balance) + inflows - outflows
        message = (
            f"Расчёт по подтверждённым данным: {balance} {currency} + "
            f"{inflows} поступлений − {outflows} списаний = {projected} {currency}. "
            "Это прогноз только по документам, которые Backend отметил для включения."
        )
        response = AgentResponse(
            session_id=payload.session_id,
            request_id=payload.request_id,
            status=AgentStatus.COMPLETED,
            assistant_message=message,
            intent=AgentIntent.FINANCIAL_FORECAST,
            slots=context.collected_slots,
            data={
                "type": "financial_forecast",
                "balance": balance,
                "known_inflows": str(inflows),
                "known_outflows": str(outflows),
                "projected_balance": str(projected),
                "currency": currency,
                "account_suffix": suffix,
                "period": context.collected_slots.period,
                "source_documents": documents,
            },
            source_ids=tool_result.source_ids,
            workflow_id=context.workflow_id,
        )
        cleared = context.model_copy(
            update={
                "pending_tool_call_id": None,
                "pending_tool_name": None,
                "forecast_account_reference": None,
                "forecast_balance": None,
                "forecast_currency": None,
            }
        )
        return response, cleared


    def _clarification(
        self,
        payload: AgentInput,
        context: AgentContext,
        intent: AgentIntent | None,
        question: str,
        field_name: str | None,
    ) -> tuple[AgentResponse, AgentContext]:
        if field_name is not None:
            context = self._context_manager.ask_for(context, field_name, question)
        response = AgentResponse(
            session_id=payload.session_id,
            request_id=payload.request_id,
            status=AgentStatus.NEEDS_CLARIFICATION,
            assistant_message=question,
            intent=intent,
            slots=context.collected_slots,
            required_fields=[field_name] if field_name else [],
            actions=[AgentAction(action_type="ask_clarification", question=question)],
            workflow_id=context.workflow_id,
        )
        return response, context

    def _tool_response(
        self,
        payload: AgentInput,
        context: AgentContext,
        intent: AgentIntent,
        tool_name: ToolName,
        arguments: dict,
        message: str,
        *,
        tool_call_id: str | None = None,
    ) -> tuple[AgentResponse, AgentContext]:
        tool_call = self._tool_registry.create_call(tool_name, intent, arguments)
        if tool_call_id is not None:
            tool_call = tool_call.model_copy(update={"tool_call_id": tool_call_id})
        context = context.model_copy(
            update={
                "pending_tool_call_id": tool_call.tool_call_id,
                "pending_tool_name": tool_call.tool_name,
            }
        )
        response = AgentResponse(
            session_id=payload.session_id,
            request_id=payload.request_id,
            status=AgentStatus.PROCESSING,
            assistant_message=message,
            intent=intent,
            slots=context.collected_slots,
            actions=[AgentAction(action_type="call_tool", tool_call=tool_call)],
            workflow_id=context.workflow_id,
        )
        return response, context

    def _payment_draft_tool_response(
        self,
        payload: AgentInput,
        context: AgentContext,
    ) -> tuple[AgentResponse, AgentContext]:
        attempt_id = context.payment_attempt_id
        slots = context.collected_slots
        if (
            not attempt_id
            or slots.amount is None
            or slots.currency != "BYN"
            or not slots.counterparty
            or not slots.account
            or not re.fullmatch(r"\d{4}", slots.account)
            or not slots.purpose
        ):
            return self._reply(
                payload, context, AgentIntent.PREPARE_NEW_PAYMENT, AgentStatus.FAILED,
                "Не удалось восстановить проверенные параметры платежа. Создание черновика остановлено; начните подготовку заново.",
            )
        payment = {
            "account_id": slots.account,
            "counterparty": slots.counterparty,
            "amount": str(slots.amount),
            "currency": slots.currency,
            "purpose": slots.purpose,
        }
        ready_context = context.model_copy(
            update={
                "payment_confirmation_pending": False,
                "payment_retry_pending": False,
                "pending_question": None,
            }
        )
        return self._tool_response(
            payload,
            ready_context,
            AgentIntent.PREPARE_NEW_PAYMENT,
            ToolName.CREATE_PAYMENT_DRAFT,
            {"client_id": payload.client_id, "validated_payment": payment},
            "Подготавливаю банковский черновик. Подписание и отправка не выполняются.",
            tool_call_id=attempt_id,
        )

    @staticmethod
    def _payment_confirmation_response(
        payload: AgentInput,
        context: AgentContext,
        question: str,
    ) -> tuple[AgentResponse, AgentContext]:
        response = AgentResponse(
            session_id=payload.session_id,
            request_id=payload.request_id,
            status=AgentStatus.AWAITING_CONFIRMATION,
            assistant_message=question,
            intent=AgentIntent.PREPARE_NEW_PAYMENT,
            slots=context.collected_slots,
            required_fields=["payment_confirmation"],
            actions=[AgentAction(action_type="ask_clarification", question=question)],
            workflow_id=context.workflow_id,
        )
        return response, context

    @staticmethod
    def _payment_retry_response(
        payload: AgentInput,
        context: AgentContext,
        *,
        declined: bool = False,
    ) -> tuple[AgentResponse, AgentContext]:
        prefix = (
            "Отказ от повтора принят, но это не отменяет возможный банковский запрос. "
            "Неопределённая операция остаётся заблокированной; новая оплата недоступна до восстановления "
            "по прежнему ключу или сверки оператором. "
            if declined else ""
        )
        question = (
            prefix
            + "Банк не подтвердил результат предыдущего запроса. Не начинайте новый платёж. "
            + "Чтобы восстановить тот же результат с прежним ключом идемпотентности, ответьте «повторить». "
            + "Отказ от повтора не отменяет уже возможное создание документа."
        )
        next_context = context.model_copy(update={"pending_question": question})
        response = AgentResponse(
            session_id=payload.session_id,
            request_id=payload.request_id,
            status=AgentStatus.AWAITING_RECOVERY_DECISION,
            assistant_message=question,
            intent=AgentIntent.PREPARE_NEW_PAYMENT,
            slots=context.collected_slots,
            required_fields=["payment_retry"],
            actions=[AgentAction(action_type="ask_clarification", question=question)],
            workflow_id=context.workflow_id,
        )
        return response, next_context

    @staticmethod
    def _reply(
        payload: AgentInput,
        context: AgentContext,
        intent: AgentIntent,
        status: AgentStatus,
        message: str,
    ) -> tuple[AgentResponse, AgentContext]:
        response = AgentResponse(
            session_id=payload.session_id,
            request_id=payload.request_id,
            status=status,
            assistant_message=message,
            intent=intent,
            slots=context.collected_slots,
            actions=[AgentAction(action_type="respond", message=message)],
            workflow_id=context.workflow_id,
        )
        return response, context
