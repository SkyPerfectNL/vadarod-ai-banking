"""Rule-based intent recognition used as the deterministic MVP baseline."""
from __future__ import annotations

import re

from .models import AgentIntent


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold().replace("ё", "е")).strip()


class IntentRecognizer:
    """Recognize required intents without sending message data to an LLM."""

    _REPEAT_PATTERNS = (
        r"\bповтор\w*\b.{0,50}\b(платеж\w*|перевод\w*|оплат\w*)",
        r"\b(платеж\w*|перевод\w*)\b.{0,40}\b(снова|еще раз|повтор\w*)",
        r"\b(оплатить|оплати|повтори|повторить)\b.{0,40}\b(снова|еще раз|платеж\w*|перевод\w*)",
        r"\bтакой же\b.{0,30}\b(платеж\w*|перевод\w*)",
    )
    _EXPLAIN_PATTERNS = (
        r"\bобъясни\w*.{0,30}\b(последн\w* действи\w*|что произошло)",
        r"\b(что ты сделал|что было сделано|почему ты это сделал)\b",
        r"\bпоследн\w* действи\w*\b",
    )
    _FORECAST_PATTERNS = (
        r"\bпрогноз\w*\b",
        r"\bхватит ли\b",
        r"\bна сколько хватит\b",
        r"\bсколько останется\b",
        r"\bчто будет с балансом\b",
        r"\bбаланс\w*.{0,25}\bчерез\b",
        r"\bбудет ли достаточно\b",
    )
    _SEARCH_PATTERNS = (
        r"\bнайди\w*\b",
        r"\bпокажи\w*\b",
        r"\bистори\w*\b",
        r"\bвыписк\w*\b",
        r"\bопераци\w*\b",
        r"\bтранзакци\w*\b",
        r"\bперевод\w*\b",
        r"\bпоступлени\w*\b",
        r"\bсписани\w*\b",
        r"\bпоиск\w*\b",
    )

    @staticmethod
    def _matches(text: str, patterns: tuple[str, ...]) -> bool:
        return any(re.search(pattern, text) for pattern in patterns)

    def recognize(self, message: str) -> AgentIntent:
        text = _normalize(message)
        if not text:
            return AgentIntent.UNKNOWN

        # More specific workflows must win over generic payment/search words.
        if self._matches(text, self._REPEAT_PATTERNS):
            return AgentIntent.PREPARE_REPEAT_PAYMENT
        if self._matches(text, self._EXPLAIN_PATTERNS):
            return AgentIntent.EXPLAIN_LAST_ACTION
        if self._matches(text, self._FORECAST_PATTERNS):
            return AgentIntent.FINANCIAL_FORECAST
        if self._matches(text, self._SEARCH_PATTERNS):
            return AgentIntent.SEARCH_TRANSACTION
        return AgentIntent.UNKNOWN
