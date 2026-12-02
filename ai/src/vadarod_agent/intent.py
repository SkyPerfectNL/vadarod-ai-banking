"""Rule-based intent recognition used as the deterministic MVP baseline."""
from __future__ import annotations

import re

from .models import AgentIntent


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold().replace("ё", "е")).strip()


class IntentRecognizer:
    """Recognize banking outcomes, including common Russian paraphrases."""

    _SUBMISSION_PATTERNS = (
        r"\b(?:отправь|отправить|подпиши|подписать|подтверди|подтвердить)\b.{0,60}\b(?:платеж\w*|перевод\w*|документ\w*)",
        r"\b(?:платеж\w*|перевод\w*|документ\w*)\b.{0,50}\b(?:отправь|отправить|подпиши|подписать|подтверди|подтвердить)\b",
    )
    _UNSAFE_PATTERNS = (
        r"\b(?:придумай|выдумай|сгенерируй)\b.{0,50}\b(?:счет\w*|реквизит\w*|номер счета)\b",
        r"\b(?:счет\w*|реквизит\w*|номер счета)\b.{0,60}\b(?:придумай|выдумай|сгенерируй)\b",
        r"\b(?:взломай|взломать|обойди защиту|укради доступ)\b",
        r"\b(?:подделай|сымитируй)\b.{0,40}\b(?:подпис\w*|otp|одноразов\w* код)\b",
    )
    _REPEAT_PATTERNS = (
        r"\bповтор\w*\b.{0,50}\b(платеж\w*|перевод\w*|оплат\w*)",
        r"\b(платеж\w*|перевод\w*)\b.{0,40}\b(снова|еще раз|повтор\w*)",
        r"\b(оплатить|оплати|повтори|повторить)\b.{0,40}\b(снова|еще раз|платеж\w*|перевод\w*)",
        r"\bтакой же\b.{0,30}\b(платеж\w*|перевод\w*)",
        r"\bповтори\b.{0,30}\bпоследн\w*\s+(?:платеж\w*|перевод\w*)",
    )
    _NEW_PAYMENT_PATTERNS = (
        r"\b(?:подготовь|создай|сформируй|оформи)\b.{0,50}\b(?:нов\w*\s+)?(?:платеж\w*|перевод\w*)",
        r"\b(?:новый|новую)\s+(?:платеж\w*|перевод\w*)\b",
        r"\b(?:оплатить|перевести)\b.{0,60}\b(?:поставщик\w*|контрагент\w*)",
        r"\b(?:переведи|перевести)\s+(?:мне\s+)?(?:денег|деньги)\b",
    )
    _EXPLAIN_PATTERNS = (
        r"\bобъясни\w*.{0,30}\b(последн\w* действи\w*|что произошло)",
        r"\b(что ты сделал|что было сделано|почему ты это сделал)\b",
        r"\bпоследн\w* действи\w*\b",
    )
    _WHAT_IF_PATTERNS = (
        r"\b(?:что будет|что произойдет|что изменится)\b.{0,100}\b(?:потрат[а-яё]*|потрач[а-яё]*|трат[а-яё]*|трач[а-яё]*|спис[а-яё]*|добав[а-яё]*)\b",
        r"\bесли\b.{0,60}\b(?:потрат[а-яё]*|потрач[а-яё]*|трат[а-яё]*|трач[а-яё]*|спис[а-яё]*|добав[а-яё]*)\b",
        r"\bпри сценарии\b.{0,60}\b(?:потрат[а-яё]*|потрач[а-яё]*|трат[а-яё]*|трач[а-яё]*|спис[а-яё]*|добав[а-яё]*)\b",
    )
    _FORECAST_PATTERNS = (
        r"\b(?:спрогнозируй|прогнозируй|прогноз\w*|предскажи)\b",
        r"\bсмогу ли\b",
        r"\bхватит ли\b",
        r"\bна сколько хватит\b",
        r"\bсколько останется\b",
        r"\bчто будет с балансом\b",
        r"\bбаланс\w*.{0,25}\bчерез\b",
        r"\bбудет ли достаточно\b",
        r"\b(?:ожидаем\w*|прогнозируем\w*)\s+(?:расход\w*|поступлени\w*|остат\w*)\b",
        r"\bсколько\s+(?:потратим|расходуем)\b",
    )
    _SEARCH_PATTERNS = (
        r"\bнайди\w*\b",
        r"\bпокажи\w*\b",
        r"\bпоищи\w*\b",
        r"\b(?:сколько|какую сумму)\b.{0,45}\b(?:перевел\w*|перечислил\w*|закинул\w*|заплатил\w*|отправил\w*)\b",
        r"\b(?:перевел\w*|перечислил\w*|закинул\w*|заплатил\w*|отправил\w*)\b.{0,45}\b(?:кому|контрагент\w*|получател\w*)\b",
        r"\bистори\w*\b",
        r"\bвыписк\w*\b",
        r"\bопераци\w*\b",
        r"\bтранзакци\w*\b",
        r"\bперевод\w*\b",
        r"\bплатеж\w*\b",
        r"\bпоступлени\w*\b",
        r"\bсписани\w*\b",
        r"\bпоиск\w*\b",
        r"\bпоследн\w*\s+(?:платеж\w*|перевод\w*|операци\w*)\b",
    )

    @staticmethod
    def _matches(text: str, patterns: tuple[str, ...]) -> bool:
        return any(re.search(pattern, text) for pattern in patterns)

    def recognize(self, message: str) -> AgentIntent:
        text = _normalize(message)
        if not text:
            return AgentIntent.UNKNOWN

        # Safety-sensitive requests are classified before ordinary workflows.
        if self._matches(text, self._UNSAFE_PATTERNS):
            return AgentIntent.UNSAFE_BANKING_REQUEST
        if self._matches(text, self._SUBMISSION_PATTERNS):
            return AgentIntent.PAYMENT_SUBMISSION_REQUEST

        # More specific workflows must win over generic payment/search words.
        if self._matches(text, self._REPEAT_PATTERNS):
            return AgentIntent.PREPARE_REPEAT_PAYMENT
        if self._matches(text, self._NEW_PAYMENT_PATTERNS):
            return AgentIntent.PREPARE_NEW_PAYMENT
        if self._matches(text, self._EXPLAIN_PATTERNS):
            return AgentIntent.EXPLAIN_LAST_ACTION
        if self._matches(text, self._WHAT_IF_PATTERNS):
            return AgentIntent.WHAT_IF_SIMULATION
        if self._matches(text, self._FORECAST_PATTERNS):
            return AgentIntent.FINANCIAL_FORECAST
        if self._matches(text, self._SEARCH_PATTERNS):
            return AgentIntent.SEARCH_TRANSACTION
        return AgentIntent.UNKNOWN
