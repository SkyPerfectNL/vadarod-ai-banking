"""Multi-turn conversation context handling.

The host Backend owns persistence and supplies the previous context on each turn.
This module only merges a validated context snapshot with the current user message.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .models import AgentContext, AgentIntent, AgentSlots, ParsedMessage


_CONTROL_ANSWERS = {
    "да", "нет", "ок", "окей", "хорошо", "отмена", "отмени", "стоп",
    "привет", "здравствуйте", "не знаю", "не помню", "не хочу", "не надо",
    "назад", "отбой", "cancel", "stop", "no", "yes",
}
_AMOUNT_ANSWER = re.compile(r"^\+?(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[,.]\d{1,2})?$")
_IBAN_BY_PATTERN = re.compile(r"^BY\d{2}[A-Z]{4}\d{20}$", re.IGNORECASE)
_CURRENCY_ANSWERS = {
    "byn": "BYN",
    "белорусский рубль": "BYN",
    "белорусские рубли": "BYN",
    "eur": "EUR",
    "евро": "EUR",
    "usd": "USD",
    "доллар": "USD",
    "доллары": "USD",
}
_MONTHS = (
    "январ[ьяе]", "феврал[ьяе]", "март[ае]", "апрел[ьяе]", "ма[йяе]",
    "июн[ьяе]", "июл[ьяе]", "август[ае]", "сентябр[ьяе]", "октябр[ьяе]",
    "ноябр[ьяе]", "декабр[ьяе]",
)
_PERIOD_ANSWER = re.compile(
    r"^(?:за\s+|в\s+|на\s+)?(?:"
    + "|".join(_MONTHS)
    + r")(?:\s+20\d{2})?$|"
    r"^(?:этот|прошл\w*|предыдущ\w*|следующ\w*)\s+(?:месяц|год|недел\w*)$|"
    r"^последн\w*\s+\d+\s+(?:дн\w*|недел\w*|месяц\w*)$|"
    r"^до\s+конца\s+(?:этого\s+)?месяц\w*$|"
    r"^с\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s+по\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}$",
    re.IGNORECASE,
)


class AgentContextManager:
    """Merge explicit slot values across clarification turns without guessing."""

    def update(
        self,
        previous: AgentContext | None,
        parsed: ParsedMessage,
        message: str,
    ) -> AgentContext:
        if previous is None:
            return self._fresh(parsed)

        # A newly recognized intent starts a new request. Never carry parameters
        # from a different workflow into it, even when the intent happens to match.
        if parsed.intent is not AgentIntent.UNKNOWN:
            return self._fresh(parsed)

        # Context is only continued while a specific clarification is outstanding.
        # Old intent/slots must not leak into unrelated later messages.
        if previous.pending_field is None:
            return self._fresh(parsed)

        merged_values = previous.collected_slots.model_dump()
        for field_name, value in parsed.slots.model_dump().items():
            if value is not None:
                merged_values[field_name] = value

        pending_field = previous.pending_field
        if merged_values.get(pending_field) is None:
            answer = self._clarification_answer(pending_field, message)
            if answer is not None:
                merged_values[pending_field] = answer

        merged_slots = AgentSlots.model_validate(merged_values)
        resolved = getattr(merged_slots, pending_field) is not None

        return AgentContext(
            active_intent=previous.active_intent,
            collected_slots=merged_slots,
            pending_question=None if resolved else previous.pending_question,
            pending_field=None if resolved else pending_field,
            workflow_id=previous.workflow_id,
        )

    @staticmethod
    def _fresh(parsed: ParsedMessage) -> AgentContext:
        return AgentContext(
            active_intent=None if parsed.intent is AgentIntent.UNKNOWN else parsed.intent,
            collected_slots=parsed.slots,
        )

    @staticmethod
    def ask_for(
        context: AgentContext,
        field_name: str,
        question: str,
    ) -> AgentContext:
        return context.model_copy(
            update={"pending_field": field_name, "pending_question": question}
        )

    @staticmethod
    def _clarification_answer(field_name: str, message: str):
        answer = message.strip()
        normalized = answer.casefold().replace("ё", "е")
        if (
            not answer
            or len(answer) > 240
            or normalized in _CONTROL_ANSWERS
            or len(answer) < 2
        ):
            return None

        if field_name == "currency":
            return _CURRENCY_ANSWERS.get(normalized)

        if field_name == "amount":
            compact = answer.replace(" ", "").replace("\u00a0", "")
            if not _AMOUNT_ANSWER.fullmatch(answer):
                return None
            try:
                amount = Decimal(compact.replace(",", "."))
            except InvalidOperation:
                return None
            return amount if amount.is_finite() and amount > 0 else None

        if field_name == "amount":
            compact = answer.replace(" ", "").replace("\u00a0", "")
            if not _AMOUNT_ANSWER.fullmatch(answer):
                return None
            try:
                amount = Decimal(compact.replace(",", "."))
            except InvalidOperation:
                return None
            return amount if amount.is_finite() and amount > 0 else None

        if field_name == "period":
            return answer if _PERIOD_ANSWER.fullmatch(normalized) else None

        if field_name == "account":
            normalized_account = answer.replace(" ", "")
            if _IBAN_BY_PATTERN.fullmatch(normalized_account):
                return normalized_account.upper()
            if re.fullmatch(r"(?:основн\w*|текущ\w*|зарплатн\w*|сберегательн\w*)\s+сч[её]т", answer, re.IGNORECASE):
                return answer
            return None

        if field_name == "counterparty":
            # The caller explicitly asked who the counterparty was. Accept a
            # concise name, but reject sentence-like commands and control answers.
            if len(answer) <= 160 and not re.search(r"[.!?\n]", answer):
                return answer
            return None

        if field_name == "purpose":
            if len(answer) <= 240 and not re.search(r"[.!?\n]", answer):
                return answer
            return None

        # Amount clarification must carry a parsed positive amount and currency;
        # bare numbers are not assigned here.
        return None
