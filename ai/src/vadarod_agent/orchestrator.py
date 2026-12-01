"""Deterministic orchestration with optional LLM-assisted understanding.

The LLM may classify a message and extract candidate slots. Only this Python
orchestrator chooses an allow-listed tool; Backend remains the policy boundary.
"""
from __future__ import annotations

import logging
import re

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
)
from .parser import AgentParser
from .tool_registry import ToolRegistry


logger = logging.getLogger(__name__)


_BANKING_INTENTS = frozenset(
    {
        AgentIntent.SEARCH_TRANSACTION,
        AgentIntent.PREPARE_REPEAT_PAYMENT,
        AgentIntent.PREPARE_NEW_PAYMENT,
        AgentIntent.FINANCIAL_FORECAST,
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
_EMAIL_PATTERN = re.compile(
    r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w.-])",
    re.IGNORECASE,
)
_PHONE_PATTERN = re.compile(
    r"(?<!\w)(?:"
    r"\+\s?\d{1,3}[ .()-]?(?:\d[ .()-]?){7,13}\d"
    r"|\(?\d{2,4}\)?[ .-]\d{2,4}[ .-]\d{2,4}"
    r")(?!\w)"
)
_PERSONAL_DATA_LABEL_PATTERN = re.compile(
    r"\b(?:фио|паспорт\w*|личн\w*\s+данн\w*|дата\s+рожд\w*|"
    r"адрес\w*|телефон\w*|e-mail|email|электронн\w+\s+почт\w*)\b",
    re.IGNORECASE,
)
_SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"\b[\w.-]*(?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|"
    r"password|парол[ья]|секретн\w*\s+ключ)\b\s*(?::|=)?\s*"
    r"['\"]?[A-Za-z0-9_./+=:-]{6,}",
    re.IGNORECASE,
)
_KNOWN_SECRET_TOKEN_PATTERN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9_-]{16,}|"
    r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{16,}|AKIA[A-Z0-9]{16}|"
    r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"
)


def _contains_sensitive_user_data(message: str) -> bool:
    """Conservatively keep common personal data and credentials out of public LLMs."""
    return any(
        pattern.search(message) is not None
        for pattern in (
            _EMAIL_PATTERN,
            _PHONE_PATTERN,
            _PERSONAL_DATA_LABEL_PATTERN,
            _SECRET_ASSIGNMENT_PATTERN,
            _KNOWN_SECRET_TOKEN_PATTERN,
        )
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
    contains_sensitive_data = _contains_sensitive_user_data(payload.message)

    return (
        parsed.intent in _BANKING_INTENTS
        or has_banking_context
        or has_financial_slots
        or contains_iban
        or contains_card_number
        or contains_explicit_money
        or contains_banking_language
        or contains_sensitive_data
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
                "Banking or sensitive input kept local request_id=%s",
                payload.request_id,
            )
            return self._plan_parsed(payload, deterministic)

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

        response, context = self._plan_parsed(payload, parsed)
        logger.debug(
            "Planning trace request_id=%s intent=%s status=%s action_types=%s",
            payload.request_id,
            response.intent.value if response.intent else None,
            response.status.value,
            [action.action_type for action in response.actions],
        )
        return response, context

    def _plan_parsed(
        self,
        payload: AgentInput,
        parsed: ParsedMessage,
    ) -> tuple[AgentResponse, AgentContext]:
        context = self._context_manager.update(payload.context, parsed, payload.message)
        intent = context.active_intent or AgentIntent.UNKNOWN
        slots = context.collected_slots

        if intent is AgentIntent.UNKNOWN:
            return self._clarification(
                payload,
                context,
                None,
                "Что вы хотите сделать: найти операцию, подготовить повторный платёж или построить прогноз?",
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
            filters = slots.model_dump(exclude_none=True)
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
            filters = slots.model_dump(exclude_none=True)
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
            return self._reply(
                payload,
                context,
                intent,
                AgentStatus.FAILED,
                "Я распознал запрос на новый платёж, но создание новых платёжных черновиков ещё не подключено. Могу помочь найти предыдущую операцию или подготовить повтор существующего платежа.",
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
    ) -> tuple[AgentResponse, AgentContext]:
        tool_call = self._tool_registry.create_call(tool_name, intent, arguments)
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
