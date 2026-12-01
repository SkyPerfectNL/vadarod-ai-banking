"""Conservative extraction of candidate financial slots from Russian text."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .models import AgentSlots


_AMOUNT_PATTERN = re.compile(
    r"(?<![\w/-])"
    r"(?P<amount>\d{1,3}(?:[ \u00a0]\d{3})+(?:[,.]\d{1,2})?|\d+(?:[,.]\d{1,2})?)"
    r"\s*"
    r"(?P<currency>BYN|EUR|USD|€|\$|белорусск\w*\s+руб\w*|евро|доллар\w*|руб\w*\.?)"
    r"(?!\w)",
    re.IGNORECASE,
)

_CURRENCY_ALIASES = {
    "byn": "BYN",
    "eur": "EUR",
    "€": "EUR",
    "евро": "EUR",
    "usd": "USD",
    "$": "USD",
}
_PERIOD_PATTERNS = (
    r"с\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s+по\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}",
    r"последн\w*\s+\d+\s+дн\w*",
    r"последн\w*\s+месяц\w*",
    r"прошл\w*\s+месяц\w*",
    r"этот\s+месяц",
    r"прошл\w*\s+недел\w*",
    r"эту\s+недел\w*",
    r"последн\w*\s+год\w*",
    r"сегодня",
    r"вчера",
    r"через\s+\d+\s+дн\w*",
    r"через\s+месяц",
    r"за\s+год",
)
_COUNTERPARTY_PATTERN = re.compile(
    r"\b(?:контрагенту?|получателю|получатель|кому|от|из|для|в\s+пользу)\s+"
    r"(?P<name>.+?)"
    r"(?=\s+\b(?:за|на|с|по|в размере|суммой|период|от)\b|[,;.!?]|$)",
    re.IGNORECASE,
)
_ACCOUNT_PATTERN = re.compile(
    r"\b(?:основн\w*|текущ\w*|зарплатн\w*|сберегательн\w*)\s+сч[её]т\b"
    r"|\bсч[её]т\s+(?:в\s+)?(?:BYN|EUR|USD|евро|долларах)\b",
    re.IGNORECASE,
)
_PURPOSE_PATTERN = re.compile(
    r"\bназначени\w*(?:\s+платежа)?\s*[:：]?\s*(?P<purpose>[^,.;!?]+)",
    re.IGNORECASE,
)


class SlotExtractor:
    """Extract only values explicitly present in text; never infer defaults."""

    def extract(self, message: str) -> AgentSlots:
        amount: Decimal | None = None
        currency: str | None = None

        amount_match = _AMOUNT_PATTERN.search(message)
        if amount_match:
            raw_amount = amount_match.group("amount").replace(" ", "").replace("\u00a0", "")
            try:
                amount = Decimal(raw_amount.replace(",", "."))
            except InvalidOperation:
                amount = None

            raw_currency = amount_match.group("currency").casefold()
            currency = _CURRENCY_ALIASES.get(raw_currency)
            if currency is None and raw_currency.startswith("белорусск"):
                currency = "BYN"
            # Generic "рубли" is intentionally not mapped: BYN and RUB differ.

        period = self._extract_first(message, _PERIOD_PATTERNS)
        counterparty_match = _COUNTERPARTY_PATTERN.search(message)
        account_match = _ACCOUNT_PATTERN.search(message)
        purpose_match = _PURPOSE_PATTERN.search(message)

        return AgentSlots(
            counterparty=counterparty_match.group("name").strip() if counterparty_match else None,
            amount=amount,
            currency=currency,
            period=period,
            account=account_match.group(0).strip() if account_match else None,
            purpose=purpose_match.group("purpose").strip() if purpose_match else None,
        )

    @staticmethod
    def _extract_first(text: str, patterns: tuple[str, ...]) -> str | None:
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(0).strip()
        return None
