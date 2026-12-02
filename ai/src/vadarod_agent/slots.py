"""Conservative extraction of candidate financial slots from Russian text."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .models import AgentSlots


_AMOUNT_PATTERN = re.compile(
    r"(?<![\w/-])"
    r"(?P<amount>\d{1,3}(?:[ \u00a0]\d{3})+(?:[,.]\d{1,2})?|\d+(?:[,.]\d{1,2})?)"
    r"\s*"
    r"(?P<currency>BYN|EUR|USD|RUB|€|\$|белорусск\w*\s+руб\w*|российск\w*\s+руб\w*|евро|доллар\w*|руб\w*\.?)"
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
    "rub": "RUB",
}
_CURRENCY_PATTERN = re.compile(
    r"(?<![A-Z])(?P<currency>BYN|EUR|USD|RUB|€|\$|евро|доллар\w*|российск\w*\s+руб\w*|"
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
    r"\bпо\s+(?P<name>(?:ООО|ОАО|ЗАО|ОДО|ИП|ЧУП|УП)\s+.+?)"
    r"(?=\s+\b(?:за|на|с|в размере|суммой|период|кроме|исключая)\b|[,;.!?]|$)",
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
_SCENARIO_NUMBER = r"(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[,.]\d{1,2})?"
_SCENARIO_CURRENCY = r"(?:BYN|EUR|USD|RUB|€|\$|белорусск\w*\s+руб\w*|российск\w*\s+руб\w*|евро|доллар\w*|руб\w*\.?)"
_SCENARIO_EXPENSE_PATTERN = re.compile(
    r"\b(?:потрат[а-яё]*|потрач[а-яё]*|трат[а-яё]*|трач[а-яё]*|расход[а-яё]*|спис[а-яё]*|добав[а-яё]*)\b\s+(?:ещ[а-яё]*\s+)?(?P<sign>-?)\s*(?P<amount>"
    + _SCENARIO_NUMBER
    + r")(?:\s*(?P<currency>" + _SCENARIO_CURRENCY + r"))?",
    re.IGNORECASE,
)
_SCENARIO_RESERVE_PATTERN = re.compile(
    r"(?:резерв|минимальн[а-яё]*\s+остаток)\s*(?:не\s+ниже|в\s+размере|:)?\s*(?P<sign>-?)\s*(?P<amount>"
    + _SCENARIO_NUMBER
    + r")(?:\s*(?P<currency>" + _SCENARIO_CURRENCY + r"))?",
    re.IGNORECASE,
)
_SCENARIO_QUESTION_PATTERN = re.compile(
    r"\b(?:что будет|что произойдет|что изменится|если|при сценарии|смогу ли|хватит ли)\b",
    re.IGNORECASE,
)
_SCENARIO_VERB_PATTERN = re.compile(
    r"\b(?:потрат[а-яё]*|потрач[а-яё]*|трат[а-яё]*|трач[а-яё]*|расход[а-яё]*|спис[а-яё]*|добав[а-яё]*)\b",
    re.IGNORECASE,
)
_SCENARIO_NEGATION_PATTERN = re.compile(
    r"\bне\s+(?:(?:буду|будет|будем|будете|стану|станет|станем|планирую|планируем|собираюсь|собирается|собираемся|намерен|намерена|намерены|хочу)\s+)?(?:потрат[а-яё]*|потрач[а-яё]*|трат[а-яё]*|трач[а-яё]*|расход[а-яё]*|спис[а-яё]*)\b",
    re.IGNORECASE,
)


def _scenario_currency(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = raw.casefold().strip()
    if value.startswith("белорусск"):
        return "BYN"
    if value.startswith("российск"):
        return "RUB"
    if value.startswith("доллар"):
        return "USD"
    return _CURRENCY_ALIASES.get(value)


def _scenario_decimal(raw: str) -> Decimal:
    return Decimal(raw.replace(" ", "").replace("\u00a0", "").replace(",", "."))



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
            elif currency is None and raw_currency.startswith("российск"):
                currency = "RUB"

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

        scenario_context = bool(
            _SCENARIO_QUESTION_PATTERN.search(normalized_message)
            and _SCENARIO_VERB_PATTERN.search(normalized_message)
        )
        reserve_match = _SCENARIO_RESERVE_PATTERN.search(message) if scenario_context else None
        expense_matches = list(_SCENARIO_EXPENSE_PATTERN.finditer(message)) if scenario_context else []
        scenario_reserve_amount = None
        scenario_reserve_currency = None
        reserve_amount_invalid = bool(reserve_match and reserve_match.group("sign"))
        if reserve_match and not reserve_amount_invalid:
            scenario_reserve_amount = _scenario_decimal(reserve_match.group("amount"))
            scenario_reserve_currency = _scenario_currency(reserve_match.group("currency"))

        no_additional_expense = (
            True if scenario_context and _SCENARIO_NEGATION_PATTERN.search(normalized_message) else None
        )
        amount_ambiguous = None
        if scenario_context:
            reserve_span = reserve_match.span() if reserve_match else None
            monetary_matches = [
                match for match in _AMOUNT_PATTERN.finditer(message)
                if reserve_span is None or not (
                    match.start() < reserve_span[1] and match.end() > reserve_span[0]
                )
            ]
            amount_ambiguous = len(expense_matches) > 1 or len(monetary_matches) > 1
            if expense_matches and not amount_ambiguous and not no_additional_expense:
                expense_match = expense_matches[0]
                if not expense_match.group("sign"):
                    amount = _scenario_decimal(expense_match.group("amount"))
                    currency = _scenario_currency(expense_match.group("currency"))
            elif no_additional_expense:
                amount = None
                currency = next(
                    (_scenario_currency(match.group("currency")) for match in expense_matches
                     if match.group("currency")),
                    None,
                )
            if amount_ambiguous:
                amount = None
                currency = None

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
            reserve_amount=scenario_reserve_amount,
            reserve_currency=scenario_reserve_currency,
            reserve_amount_invalid=True if reserve_amount_invalid else None,
            amount_ambiguous=amount_ambiguous,
            no_additional_expense=no_additional_expense,
        )

    @staticmethod
    def _extract_first(text: str, patterns: tuple[str, ...]) -> str | None:
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(0).strip()
        return None
