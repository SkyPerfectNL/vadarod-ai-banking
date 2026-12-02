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
_NEGATIVE_AMOUNT_PATTERN = re.compile(
    r"(?<![\w/])-\s*(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[,.]\d{1,2})?"
)

_CURRENCY_ALIASES = {
    "byn": "BYN",
    "eur": "EUR",
    "€": "EUR",
    "евро": "EUR",
    "usd": "USD",
    "$": "USD",
}
_CURRENCY_PATTERN = re.compile(
    r"(?<![A-Z])(?P<currency>BYN|EUR|USD|€|\$|евро|доллар\w*|"
    r"белорусск\w*\s+руб\w*)(?![A-Z])",
    re.IGNORECASE,
)
_MONTH_PATTERN = (
    r"(?:январ[ьяе]|феврал[ьяе]|март[ае]|апрел[ьяе]|ма[йяе]|"
    r"июн[ьяе]|июл[ьяе]|август[ае]|сентябр[ьяе]|октябр[ьяе]|"
    r"ноябр[ьяе]|декабр[ьяе])"
)
_PERIOD_PATTERNS = (
    r"с\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s+по\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}",
    r"(?:за\s+|в\s+|на\s+)?"
    + _MONTH_PATTERN
    + r"(?:\s+20\d{2})?",
    r"(?:за\s+)?последн\w*\s+\d+\s+(?:дн\w*|недел\w*|месяц\w*)",
    r"последн\w*\s+месяц\w*",
    r"прошл\w*\s+месяц\w*",
    r"этот\s+месяц",
    r"(?:(?:за|на)\s+)?прошл\w*\s+недел\w*",
    r"эту\s+недел\w*",
    r"(?:на\s+)?следующ\w*\s+месяц\w*",
    r"в\s+следующ\w*\s+месяц\w*",
    r"до\s+конца\s+(?:этого\s+)?месяц\w*",
    r"последн\w*\s+год\w*",
    r"сегодня",
    r"вчера",
    r"через\s+\d+\s+дн\w*",
    r"через\s+месяц",
    r"за\s+год",
    r"(?:за\s+)?прошл\w*\s+квартал",
    r"(?:за\s+)?этот\s+квартал",
    r"(?:за\s+)?следующ\w*\s+квартал",
)
_COUNTERPARTY_PATTERN = re.compile(
    r"\b(?:контрагенту?|получател[юь]|получатель|кому|от|из|для|поставщику|поставщик)\s+"
    r"(?P<name>.+?)"
    r"(?=\s+\b(?:за|на|с|по|в размере|суммой|период|кроме|исключая)\b|[,;.!?]|$)",
    re.IGNORECASE,
)
_LEGAL_FORM_COUNTERPARTY_PATTERN = re.compile(
    r"\\bпо\\s+(?P<name>(?:ООО|ОАО|ЗАО|ОДО|ИП|ЧУП|УП)\\s+.+?)"
    r"(?=\\s+\\b(?:за|на|с|в размере|суммой|период|кроме|исключая)\\b|[,;.!?]|$)",
    re.IGNORECASE,
)
_VERB_COUNTERPARTY_PATTERN = re.compile(
    r"\b(?:перевел\w*|перечислил\w*|закинул\w*|заплатил\w*|отправил\w*|оплатил\w*)\s+"
    r"(?:деньги\s+)?(?P<name>.+?)"
    r"(?=\s+\b(?:за|на|с|по|в размере|суммой|период|кроме|исключая)\b|[,;.!?]|$)",
    re.IGNORECASE,
)
_EXCLUDED_COUNTERPARTY_PATTERN = re.compile(
    r"\b(?:кроме|исключая|за\s+исключением)\s+"
    r"(?:платеж\w*\s+|перевод\w*\s+)?"
    r"(?P<name>.+?)"
    r"(?=\s+\b(?:за|на|с|по|в размере|суммой|период)\b|[,;.!?]|$)",
    re.IGNORECASE,
)
_LATEST_PATTERN = re.compile(
    r"\b(?:последн\w*|сам\w*\s+свеж\w*)\s+(?:платеж\w*|перевод\w*|операци\w*)\b",
    re.IGNORECASE,
)
_ACCOUNT_PATTERN = re.compile(
    r"\b(?:основн\w*|текущ\w*|зарплатн\w*|сберегательн\w*)\s+сч[её]т(?:а|у|е|ом|ов)?\b"
    r"|\bсч[её]т\s+(?:в\s+)?(?:BYN|EUR|USD|евро|долларах)\b",
    re.IGNORECASE,
)
_IBAN_PATTERN = re.compile(
    r"(?<![A-Z0-9])BY\s*\d{2}(?:[\s-]?[A-Z0-9]){24}(?![A-Z0-9])",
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

        has_negative_amount = _NEGATIVE_AMOUNT_PATTERN.search(message) is not None
        if has_negative_amount:
            amount = None
            currency = None

        currency_match = None if has_negative_amount else _CURRENCY_PATTERN.search(message)
        if currency is None and currency_match:
            raw_currency = currency_match.group("currency").casefold()
            currency = _CURRENCY_ALIASES.get(raw_currency)
            if currency is None and raw_currency.startswith("белорусск"):
                currency = "BYN"
            elif currency is None and raw_currency.startswith("доллар"):
                currency = "USD"

        normalized_message = message.casefold().replace("ё", "е")
        period = self._extract_first(message, _PERIOD_PATTERNS)
        excluded_match = _EXCLUDED_COUNTERPARTY_PATTERN.search(message)
        counterparty_match = _COUNTERPARTY_PATTERN.search(message)
        if counterparty_match is None:
            counterparty_match = _VERB_COUNTERPARTY_PATTERN.search(message)
        if counterparty_match is None:
            counterparty_match = _LEGAL_FORM_COUNTERPARTY_PATTERN.search(message)

        counterparty = counterparty_match.group("name").strip() if counterparty_match else None
        exclude_counterparty = (
            excluded_match.group("name").strip() if excluded_match else None
        )
        # An excluded party must not also become the positive counterparty.
        if counterparty and exclude_counterparty:
            if counterparty.casefold() == exclude_counterparty.casefold():
                counterparty = None

        account_match = _ACCOUNT_PATTERN.search(message)
        iban_match = _IBAN_PATTERN.search(message)
        purpose_match = _PURPOSE_PATTERN.search(message)

        return AgentSlots(
            counterparty=counterparty,
            exclude_counterparty=exclude_counterparty,
            amount=amount,
            currency=currency,
            period=period,
            account=(
                re.sub(r"[\s-]", "", iban_match.group(0)).upper()
                if iban_match
                else account_match.group(0).strip() if account_match else None
            ),
            purpose=purpose_match.group("purpose").strip() if purpose_match else None,
            latest_only=True if _LATEST_PATTERN.search(normalized_message) else None,
        )

    @staticmethod
    def _extract_first(text: str, patterns: tuple[str, ...]) -> str | None:
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(0).strip()
        return None
