from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.core.errors import BackendError
from app.core.identity import get_authenticated_client_id, require_resource_owner
from app.core.request_id import get_request_id
from app.storage.sqlite import StoreNotFound


router = APIRouter()

_INTENT_LABELS = {
    "search_transaction": "Поиск платёжных документов",
    "prepare_repeat_payment": "Подготовка предложения повторного платежа",
    "prepare_new_payment": "Подготовка нового платежа",
    "financial_forecast": "Финансовый прогноз",
    "explain_last_action": "Объяснение последнего действия",
    "payment_submission_request": "Запрос на отправку платежа",
    "unsafe_banking_request": "Небезопасный банковский запрос",
}
_STATUS_LABELS = {
    "completed": "Завершено",
    "failed": "Не выполнено",
    "needs_clarification": "Остановлено для уточнения",
    "processing": "Не завершено",
    "cancelled": "Отменено",
}
_TOOL_LABELS = {
    "get_client_profile": "Получение профиля клиента",
    "list_accounts": "Получение списка счетов",
    "get_account_balance": "Проверка остатка по счёту",
    "search_counterparties": "Поиск контрагента",
    "search_documents": "Поиск платёжных документов",
    "get_document": "Получение документа",
    "get_document_status": "Проверка статуса документа",
    "create_payment_draft": "Создание банковского черновика",
    "fill_payment_draft": "Заполнение банковского черновика",
}
_SAFE_SLOT_LABELS = {
    "counterparty": "Контрагент",
    "amount": "Сумма",
    "currency": "Валюта",
    "period": "Период",
    "purpose": "Назначение",
    "latest_only": "Только последняя операция",
}
_ERROR_LABELS = {
    "BANKING_API_NOT_CONFIGURED": "Банковский API не настроен",
    "BANKING_TIMEOUT": "Истекло время ожидания банковского API",
    "BANKING_UNAVAILABLE": "Банковский API временно недоступен",
    "BANKING_INVALID_RESPONSE": "Получен некорректный ответ банковского API",
    "CLIENT_SCOPE_MISMATCH": "Запрос вышел за пределы данных текущего клиента",
    "INVALID_TOOL_ARGUMENTS": "Параметры инструмента не прошли проверку",
    "TOOL_NOT_ALLOWED": "Инструмент не разрешён политикой Backend",
}


def _safe_slots(slots: Any) -> list[dict[str, str]]:
    if not isinstance(slots, dict):
        return []
    visible: list[dict[str, str]] = []
    for key, label in _SAFE_SLOT_LABELS.items():
        value = slots.get(key)
        if value is None:
            continue
        if isinstance(value, bool):
            display = "Да" if value else "Нет"
        else:
            display = str(value).strip()
        if not display:
            continue
        visible.append({"label": label, "value": display[:240]})
    return visible


def _tool_steps(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prefer explicit call result events, with legacy TOOL_EXECUTED fallback."""
    explicit_results = [
        event for event in events
        if event["event_type"] in {"TOOL_CALL_SUCCEEDED", "TOOL_CALL_FAILED"}
    ]
    legacy_results = [
        event for event in events if event["event_type"] == "TOOL_EXECUTED"
    ]
    selected = explicit_results or legacy_results
    selected.sort(key=lambda event: (
        int(event.get("metadata", {}).get("step", 0)),
        event.get("timestamp", ""),
    ))

    steps: list[dict[str, Any]] = []
    for event in selected:
        metadata = event.get("metadata") or {}
        tool_name = str(metadata.get("tool_name") or "unknown")
        source_count = metadata.get("source_count", 0)
        if not isinstance(source_count, int) or source_count < 0:
            source_count = 0
        error_code = metadata.get("error_code")
        outcome = "failed" if event["event_type"] in {"TOOL_CALL_FAILED"} or event.get("outcome") == "failed" else "success"
        step_number = metadata.get("step")
        label = _TOOL_LABELS.get(tool_name, "Вызов банковского инструмента")
        if outcome == "failed":
            error_label = _ERROR_LABELS.get(str(error_code), "Инструмент завершился ошибкой")
            result_text = error_label
        elif source_count:
            result_text = f"Получено источников: {source_count}"
        else:
            result_text = "Инструмент выполнен"
        steps.append({
            "step": step_number if isinstance(step_number, int) else len(steps) + 1,
            "tool": tool_name,
            "label": label,
            "status": outcome,
            "result": result_text,
            "source_count": source_count,
            "error_code": error_code if isinstance(error_code, str) else None,
        })
    return steps


def _latest_user_event(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next(
        (event for event in events if event["event_type"] == "USER_MESSAGE_RECEIVED"),
        None,
    )


def _latest_response(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    latest_user = _latest_user_event(events)
    if latest_user is None:
        return None
    request_id = latest_user.get("request_id")
    return next(
        (
            event for event in events
            if event["event_type"] == "AGENT_RESPONSE_CREATED"
            and event.get("request_id") == request_id
        ),
        None,
    )


def _what_if_explanation(event: dict[str, Any]) -> dict[str, Any]:
    metadata = event.get("metadata") or {}
    currency = str(metadata.get("currency") or "BYN")
    amount = str(metadata.get("additional_expense") or "—")
    before = str(metadata.get("balance_before") or "—")
    after = str(metadata.get("balance_after_scenario") or "—")
    reserve = metadata.get("reserve_amount")
    reserve_status = str(metadata.get("reserve_status") or "not_configured")
    source = str(metadata.get("data_source") or "источник не указан")
    source_count = 0

    parameters = [
        {"label": "Дополнительная трата", "value": f"{amount} {currency}"},
        {"label": "Остаток до сценария", "value": f"{before} {currency}"},
        {"label": "Остаток после сценария", "value": f"{after} {currency}"},
    ]
    if reserve is not None:
        parameters.append({"label": "Минимальный резерв", "value": f"{reserve} {currency}"})

    reserve_explanation = {
        "below_reserve": "После траты остаток ниже заданного резерва.",
        "at_or_above_reserve": "После траты остаток не ниже заданного резерва.",
        "not_configured": "Минимальный резерв для сценария не задавался.",
    }.get(reserve_status, "Порог резерва не определён.")

    summary = (
        f"Выполнена гипотетическая оценка дополнительной траты {amount} {currency}: "
        f"остаток изменился с {before} {currency} до {after} {currency}. "
        f"{reserve_explanation}"
    )
    safety_note = (
        "Это сценарный расчёт, а не платёж. Банковские документы и реальный остаток не изменялись. "
        f"Источник исходного остатка: {source}."
        if metadata.get("banking_state_changed") is False
        else "Сценарное событие не подтвердило отсутствие изменений банковского состояния; требуется проверка аудита."
    )
    return {
        "assistant_message": f"{summary} {safety_note}",
        "data": {
            "type": "action_explanation",
            "available": True,
            "summary": summary,
            "intent": "what_if_simulation",
            "intent_label": "Моделирование What-if сценария",
            "status": "completed",
            "status_label": "Завершено",
            "steps": [{
                "step": 1,
                "tool": "simulate_additional_expense",
                "label": "Расчёт гипотетической траты",
                "status": "success",
                "result": f"Остаток после сценария: {after} {currency}",
                "source_count": source_count,
                "error_code": None,
            }],
            "parameters": parameters,
            "sources": [],
            "source_count": source_count,
            "workflow_id": None,
            "request_id": event.get("request_id"),
            "safety_note": safety_note,
            "data_source": source,
        },
        "request_id": event.get("request_id"),
    }


@router.get("/api/v1/activity/explain")
def explain_last_action(
    request: Request,
    session_id: str = Query(min_length=1, max_length=128),
):
    """Explain the latest completed agent request using only its session audit trace."""
    client_id = get_authenticated_client_id(request)
    store = request.app.state.store
    try:
        session = store.get_session(session_id)
    except StoreNotFound as exc:
        raise BackendError(
            status_code=404,
            code="RESOURCE_NOT_FOUND",
            message="Запрошенный ресурс не найден.",
        ) from exc
    require_resource_owner(session["client_id"], client_id)

    events = store.list_audit_events(
        session_id=session_id,
        client_id=client_id,
        limit=300,
    )
    response_event = _latest_response(events)
    latest_user = _latest_user_event(events)
    what_if_event = next(
        (event for event in events if event["event_type"] == "WHAT_IF_SCENARIO_CALCULATED"),
        None,
    )
    if (
        what_if_event is not None
        and (latest_user is None or what_if_event.get("timestamp", "") > latest_user.get("timestamp", ""))
        and (response_event is None or what_if_event.get("timestamp", "") > response_event.get("timestamp", ""))
    ):
        return _what_if_explanation(what_if_event)

    if response_event is None:
        message = "В этой сессии пока нет завершённого действия, которое можно объяснить."
        return {
            "assistant_message": message,
            "data": {
                "type": "action_explanation",
                "available": False,
                "summary": message,
                "steps": [],
                "sources": [],
                "parameters": [],
            },
            "request_id": get_request_id(request),
        }

    request_id = response_event.get("request_id")
    request_events = [
        event for event in events
        if event.get("request_id") == request_id
    ]
    metadata = response_event.get("metadata") or {}
    intent = str(metadata.get("intent") or "unknown")
    response_status = str(metadata.get("status") or "unknown")
    workflow_id = response_event.get("workflow_id")

    workflow = None
    if isinstance(workflow_id, str) and workflow_id:
        try:
            workflow = store.get_workflow(workflow_id)
        except StoreNotFound:
            workflow = None
        if workflow is not None and workflow.session_id != session_id:
            raise BackendError(
                status_code=404,
                code="RESOURCE_NOT_FOUND",
                message="Запрошенный ресурс не найден.",
            )

    tool_steps = _tool_steps(request_events)
    source_ids: list[str] = []
    if workflow is not None:
        source_ids.extend(
            value for value in workflow.result_refs
            if isinstance(value, str) and value and len(value) <= 64
        )
    for event in request_events:
        if event["event_type"] == "TRANSACTION_FOUND":
            resource_id = event.get("resource_id")
            if isinstance(resource_id, str) and resource_id and len(resource_id) <= 64:
                source_ids.append(resource_id)
    source_ids = list(dict.fromkeys(source_ids))

    parameters = _safe_slots(workflow.collected_slots if workflow is not None else {})
    status_label = _STATUS_LABELS.get(response_status, "Статус не определён")
    intent_label = _INTENT_LABELS.get(intent, "Банковский сценарий")
    if tool_steps:
        step_summary = "; ".join(
            f"{step['step']}. {step['label'].lower()}: {step['result']}"
            for step in tool_steps
        )
    else:
        step_summary = "Банковские инструменты не вызывались."

    if response_status == "completed":
        summary = f"Сценарий «{intent_label}» завершён. {step_summary}"
    elif response_status == "needs_clarification":
        summary = (
            f"Сценарий «{intent_label}» остановлен для уточнения. "
            "Банковская операция не была продолжена до получения недостающих данных."
        )
    elif response_status == "failed":
        summary = f"Сценарий «{intent_label}» не выполнен. {step_summary}"
    else:
        summary = f"Последний сценарий «{intent_label}»: {status_label.lower()}. {step_summary}"

    if source_ids:
        source_summary = f"Использованы источники: {len(source_ids)} документ(а): " + ", ".join(source_ids[:10]) + "."
    else:
        source_summary = "Идентификаторы исходных документов в аудите не зафиксированы."

    if intent in {"search_transaction", "financial_forecast"}:
        safety_note = "В рамках этого действия выполнялось чтение данных. Банковские записи не изменялись."
    elif intent == "prepare_repeat_payment":
        draft_created = any(
            step["tool"] in {"create_payment_draft", "fill_payment_draft"}
            for step in tool_steps
        )
        safety_note = (
            "Банковский черновик подготовлен для проверки. Подписание и отправка платежа не выполнялись."
            if draft_created
            else "Было подготовлено только предложение на основе найденного документа. Банковский черновик не создавался, подписание и отправка не выполнялись."
        )
    elif intent == "prepare_new_payment":
        draft_created = any(
            step["tool"] in {"create_payment_draft", "fill_payment_draft"}
            for step in tool_steps
        )
        safety_note = (
            "Банковский черновик подготовлен для проверки. Подписание и отправка платежа не выполнялись."
            if draft_created
            else "Создание банковского черновика не подтверждено. Платёж не подписывался и не отправлялся."
        )
    else:
        safety_note = "Состояние банковских документов по этой записи аудита не менялось подтверждённым действием."

    full_summary = f"{summary} {source_summary} {safety_note}"
    return {
        "assistant_message": full_summary,
        "data": {
            "type": "action_explanation",
            "available": True,
            "summary": summary,
            "intent": intent,
            "intent_label": intent_label,
            "status": response_status,
            "status_label": status_label,
            "steps": tool_steps,
            "parameters": parameters,
            "sources": source_ids[:20],
            "source_count": len(source_ids),
            "workflow_id": workflow_id,
            "request_id": request_id,
            "safety_note": safety_note,
        },
        "request_id": get_request_id(request),
    }
