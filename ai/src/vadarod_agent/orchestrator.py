"""Deterministic first-stage agent orchestration.

This layer plans one safe internal tool call. It does not execute tools and does
not know organiser API paths or payloads; those belong to Backend adapters.
"""
from __future__ import annotations

from .context import AgentContextManager
from .models import (
    AgentAction,
    AgentContext,
    AgentInput,
    AgentIntent,
    AgentResponse,
    AgentStatus,
    ToolCall,
    ToolName,
)
from .parser import AgentParser


class AgentOrchestrator:
    """Convert one user turn into clarification, a tool call, or a safe reply."""

    def __init__(
        self,
        parser: AgentParser | None = None,
        context_manager: AgentContextManager | None = None,
    ) -> None:
        self._parser = parser or AgentParser()
        self._context_manager = context_manager or AgentContextManager()

    def plan(self, payload: AgentInput) -> tuple[AgentResponse, AgentContext]:
        """Return the response and context snapshot for the host Backend to persist.

        The emitted tool names are internal normalized names, not organiser API
        endpoints. Backend must validate arguments and enforce authorization.
        """
        parsed = self._parser.parse(payload)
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
            if not (slots.counterparty or slots.period or slots.amount is not None):
                return self._clarification(
                    payload,
                    context,
                    intent,
                    "За какой период или у какого получателя искать операции?",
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
            return self._tool_response(
                payload,
                context,
                intent,
                ToolName.SEARCH_DOCUMENTS,
                {
                    "client_id": payload.client_id,
                    "filters": slots.model_dump(exclude_none=True),
                },
                "Ищу операции по указанным параметрам.",
            )

        if intent is AgentIntent.PREPARE_REPEAT_PAYMENT:
            if not slots.counterparty:
                return self._clarification(
                    payload,
                    context,
                    intent,
                    "Кому был адресован исходный платёж?",
                    "counterparty",
                )
            return self._tool_response(
                payload,
                context,
                intent,
                ToolName.SEARCH_DOCUMENTS,
                {
                    "client_id": payload.client_id,
                    "filters": slots.model_dump(exclude_none=True),
                },
                "Ищу исходный платёж. Сам платёж пока не создаётся и не отправляется.",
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

    @staticmethod
    def _tool_response(
        payload: AgentInput,
        context: AgentContext,
        intent: AgentIntent,
        tool_name: ToolName,
        arguments: dict,
        message: str,
    ) -> tuple[AgentResponse, AgentContext]:
        tool_call = ToolCall(tool_name=tool_name, arguments=arguments)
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
