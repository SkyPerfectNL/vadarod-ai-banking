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

        # Banking conversations may contain account numbers, counterparties,
        # balances, amounts and payment purposes. The hackathon brief prohibits
        # sending bank-provided data to public LLM services without permission.
        # Keep the entire banking workflow, including clarification turns, local.
        banking_intents = {
            AgentIntent.SEARCH_TRANSACTION,
            AgentIntent.PREPARE_REPEAT_PAYMENT,
            AgentIntent.PREPARE_NEW_PAYMENT,
            AgentIntent.FINANCIAL_FORECAST,
            AgentIntent.EXPLAIN_LAST_ACTION,
            AgentIntent.PAYMENT_SUBMISSION_REQUEST,
            AgentIntent.UNSAFE_BANKING_REQUEST,
        }
        active_intent = payload.context.active_intent if payload.context else None
        has_pending_banking_clarification = bool(
            payload.context
            and (payload.context.pending_field or payload.context.payment_confirmation_pending)
            and active_intent in banking_intents
        )
        contains_iban = bool(
            re.search(r"\bBY\d{2}[A-Z]{4}\d{20}\b", payload.message, re.IGNORECASE)
        )
        if (
            deterministic.intent in banking_intents
            or has_pending_banking_clarification
            or contains_iban
        ):
            logger.debug(
                "Banking intent detected request_id=%s; using local understanding",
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
        confirmed_payment = False
        if (
            payload.context
            and payload.context.payment_confirmation_pending
            and parsed.intent is not AgentIntent.UNKNOWN
        ):
            # A clearly new request supersedes the pending draft confirmation.
            # Never let an old "yes" gate hijack a different banking intent.
            payload = payload.model_copy(
                update={
                    "context": payload.context.model_copy(
                        update={"payment_confirmation_pending": False, "pending_question": None}
                    )
                }
            )

        if payload.context and payload.context.payment_confirmation_pending:
            answer = payload.message.strip().casefold().replace("ё", "е")
            if answer in {"да", "подтверждаю", "подтвердить", "создавай", "создать", "yes"}:
                confirmed_payment = True
                parsed = ParsedMessage(
                    intent=AgentIntent.PREPARE_NEW_PAYMENT,
                    slots=payload.context.collected_slots,
                )
            elif answer in {"нет", "отмена", "отмени", "не надо", "стоп", "cancel", "no"}:
                context = payload.context.model_copy(
                    update={"payment_confirmation_pending": False, "pending_field": None, "pending_question": None}
                )
                return self._reply(
                    payload, context, AgentIntent.PREPARE_NEW_PAYMENT, AgentStatus.COMPLETED,
                    "Подготовка платёжного черновика отменена. Никакие данные в банк не отправлялись.",
                )
            else:
                question = (
                    "Для создания черновика ответьте «да». Чтобы отменить подготовку, "
                    "ответьте «нет». Пока вы не подтвердите, банковский документ не создаётся."
                )
                context = payload.context.model_copy(update={"pending_question": question})
                return self._confirmation_response(payload, context, question)

        context = self._context_manager.update(payload.context, parsed, payload.message)
        if confirmed_payment:
            context = context.model_copy(update={"payment_confirmation_pending": True})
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
            required = (
                ("counterparty", slots.counterparty, "Кому нужно подготовить платёж? Укажите контрагента из банковского справочника."),
                ("amount", slots.amount, "Какую сумму нужно указать в платёжном черновике?"),
                ("currency", slots.currency, "В какой валюте платёж? Для PAYDOCBY сейчас поддерживается BYN."),
                ("account", slots.account, "С какого расчётного счёта списать деньги? Укажите IBAN."),
                ("purpose", slots.purpose, "Укажите назначение платежа."),
            )
            for field_name, value, question in required:
                if value is None:
                    return self._clarification(payload, context, intent, question, field_name)
            if slots.currency != "BYN":
                return self._clarification(
                    payload, context, intent,
                    "Для документа PAYDOCBY доступна только валюта BYN. Укажите BYN или отмените подготовку.",
                    "currency",
                )
            if not context.payment_confirmation_pending:
                account_display = (
                    f"{slots.account[:4]}…{slots.account[-4:]}"
                    if len(slots.account) > 10 else "••••"
                )
                question = (
                    "Проверьте реквизиты перед созданием черновика:\\n"
                    f"Получатель: {slots.counterparty}\\n"
                    f"Сумма: {slots.amount} {slots.currency}\\n"
                    f"Счёт списания: {account_display}\\n"
                    f"Назначение: {slots.purpose}\\n\\n"
                    "Создать черновик? Ответьте «да» или «нет». "
                    "До подтверждения банковский документ не создаётся."
                )
                context = context.model_copy(
                    update={"payment_confirmation_pending": True, "pending_question": question}
                )
                return self._confirmation_response(payload, context, question)

            payment = {
                "account_id": slots.account,
                "counterparty": slots.counterparty,
                "amount": str(slots.amount),
                "currency": slots.currency,
                "purpose": slots.purpose,
            }
            return self._tool_response(
                payload, context, intent, ToolName.CREATE_PAYMENT_DRAFT,
                {"client_id": payload.client_id, "validated_payment": payment},
                "Проверяю реквизиты и подготавливаю платёжный черновик. Отправка не выполняется.",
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

    def _confirmation_response(
        self,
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
