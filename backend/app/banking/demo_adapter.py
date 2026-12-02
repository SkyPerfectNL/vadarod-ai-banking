"""Deterministic, explicitly synthetic banking data for local demonstrations.
Selected only when local demo authentication is explicitly enabled.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
import re
from typing import Any


class DemoBankingAdapter:
    """In-memory banking fixture matching the safe contract of the real adapter."""

    def __init__(self, client_id: str = "100200300") -> None:
        if not re.fullmatch(r"\d{1,18}", client_id):
            raise ValueError("Demo client ID must be numeric.")
        self.client_id = client_id
        self._account = "BY11VADR00000000000000004821"
        self._records: list[dict[str, Any]] = [
            self._document("D-02841", "2026-12-01", "4850.00", "ООО «Северный поток»", "Поставка оборудования · счёт 184", "outflow", "Исполнено"),
            self._document("D-02840", "2026-12-01", "12400.00", "ИП Ковалёв А. А.", "Оплата по договору № 19", "inflow", "Зачислено"),
            self._document("D-02839", "2026-11-30", "1280.50", "ООО «ТехноСнаб»", "Комплектующие и материалы", "outflow", "Исполнено"),
            self._document("D-02838", "2026-11-30", "96.00", "Белтелеком", "Услуги связи · договор 0091", "outflow", "Исполнено"),
            self._document("D-02837", "2026-11-28", "620.00", "ООО «ГринМаркет»", "Возврат по договору поставки", "inflow", "Зачислено"),
            self._document("D-02836", "2026-11-28", "1500.00", "ООО «Аренда офиса»", "Арендная плата за декабрь", "outflow", "Исполнено"),
            self._document("P-12008", "2026-12-08", "12400.00", "ИП Ковалёв А. А.", "Плановое поступление по договору № 19", "inflow", "Запланировано"),
            self._document("P-12010", "2026-12-10", "4850.00", "ООО «Северный поток»", "Плановая оплата поставки оборудования", "outflow", "Запланировано"),
            self._document("P-12015", "2026-12-15", "2200.00", "ООО «ТехноСнаб»", "Плановая закупка комплектующих", "outflow", "Запланировано"),
            self._document("P-12020", "2026-12-20", "1500.00", "ООО «Аренда офиса»", "Аренда офиса", "outflow", "Запланировано"),
            self._document("P-12025", "2026-12-25", "8400.00", "ООО «ГринМаркет»", "Плановое поступление по договору", "inflow", "Запланировано"),
            self._document("P-12028", "2026-12-28", "1800.00", "Белтелеком", "Услуги связи", "outflow", "Запланировано"),
            self._document("P-12030", "2026-12-30", "5000.00", "ИП Ковалёв А. А.", "Плановое поступление по договору № 21", "inflow", "Запланировано"),
        ]

    def _assert_client(self, client_id: str) -> None:
        if str(client_id) != self.client_id:
            raise PermissionError("Demo resource belongs to another client.")

    def _document(self, identifier: str, document_date: str, amount: str,
                  counterparty: str, purpose: str, direction: str, status: str) -> dict[str, Any]:
        return {
            "id": identifier, "docType": "PAYMENT", "date": document_date,
            "amount": amount, "currency": "BYN", "counterparty_name": counterparty,
            "purpose": purpose,
            "status": {"id": 5 if status == "Исполнено" else 6, "name": status},
            "direction": direction,
            "included_in_forecast": status == "Запланировано",
            "account": "4821",
        }

    async def get_client_profile(self, client_id: str) -> dict[str, Any]:
        self._assert_client(client_id)
        return {"client_id": self.client_id, "name": "ООО «Вадар Финанс»",
                "bank_name": "VADAROD Demo Bank", "accounts_count": 1}

    async def list_accounts(self, client_id: str) -> list[dict[str, Any]]:
        self._assert_client(client_id)
        return [{"accountNumber": "BY**...4821", "accountSuffix": "4821",
                 "clientId": int(self.client_id)}]

    async def get_account_balance(self, client_id: str, account_reference: str) -> dict[str, Any]:
        self._assert_client(client_id)
        if str(account_reference).strip() not in {"4821", self._account}:
            raise PermissionError("The requested account is outside the demo client scope.")
        return {"accountNumber": "BY**...4821", "clientId": int(self.client_id),
                "currency": {"code": "933", "alphaCode": "BYN"}, "balance": "128450.80"}

    @staticmethod
    def _name_matches(query: str, candidate: str) -> bool:
        words = re.findall(r"[a-zа-яё0-9]+", query.casefold())
        target = re.findall(r"[a-zа-яё0-9]+", candidate.casefold())
        meaningful = [word for word in words if len(word) >= 4 and word not in {"ооо", "ип"}]
        return not meaningful or all(
            any(word[:5] in target_word or target_word[:5] in word for target_word in target)
            for word in meaningful
        )

    async def search_counterparties(self, client_id: str, query: str = "",
                                    *, unp: str | None = None) -> list[dict[str, Any]]:
        self._assert_client(client_id)
        parties = [
            ("CP-01", "ООО «Северный поток»"), ("CP-02", "ИП Ковалёв А. А."),
            ("CP-03", "ООО «ТехноСнаб»"), ("CP-04", "Белтелеком"),
            ("CP-05", "ООО «ГринМаркет»"),
        ]
        return [
            {"counterparty_id": party_id, "name": name, "unp_masked": "***...321",
             "account_masked": "BY**...7742", "bank": "Demo Bank",
             "bic": "VADRBY2X", "client_id": self.client_id}
            for party_id, name in parties if not query or self._name_matches(query, name)
        ]

    async def search_documents(self, client_id: str,
                               filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self._assert_client(client_id)
        filters = filters or {}
        date_from, date_to = filters.get("dateFrom"), filters.get("dateTo")
        expected_amount, expected_currency = filters.get("amount"), filters.get("currency")
        counterparty, exclude_counterparty = filters.get("counterparty"), filters.get("exclude_counterparty")
        purpose, account = filters.get("purpose"), filters.get("account")
        latest_only = filters.get("latest_only") is True
        selected = []
        for record in self._records:
            if date_from and record["date"] < date_from:
                continue
            if date_to and record["date"] > date_to:
                continue
            if expected_amount is not None and Decimal(record["amount"]) != Decimal(str(expected_amount)):
                continue
            if expected_currency and expected_currency.upper() not in {"BYN", "933"}:
                continue
            if counterparty and not self._name_matches(str(counterparty), record["counterparty_name"]):
                continue
            if exclude_counterparty and self._name_matches(str(exclude_counterparty), record["counterparty_name"]):
                continue
            if purpose and str(purpose).casefold() not in record["purpose"].casefold():
                continue
            if account and str(account).strip() not in {"4821", "BY**...4821"}:
                continue
            if latest_only and record["status"]["name"] not in {"Исполнено", "Зачислено"}:
                continue
            selected.append(record.copy())
        selected.sort(key=lambda item: (item["date"], item["id"]), reverse=True)
        return selected[:1] if latest_only else selected[:100]

    async def get_document(self, client_id: str, document_id: str) -> dict[str, Any]:
        self._assert_client(client_id)
        for record in self._records:
            if record["id"] == document_id:
                return record.copy()
        raise LookupError("Demo document not found.")

    async def get_document_status(self, client_id: str, document_id: str) -> dict[str, Any]:
        record = await self.get_document(client_id, document_id)
        return {"id": record["id"], "status": record["status"]}

    def get_overview(self, client_id: str) -> dict[str, Any]:
        self._assert_client(client_id)
        history = [record.copy() for record in self._records
                   if record["status"]["name"] in {"Исполнено", "Зачислено"}]
        history.sort(key=lambda item: (item["date"], item["id"]), reverse=True)
        return {
            "mode": "synthetic",
            "client": {"name": "ООО «Вадар Финанс»", "account_suffix": "4821"},
            "balance": "128450.80", "currency": "BYN",
            "metrics": {"inflows_month": "13020.00", "outflows_month": "7726.50",
                        "period_net": "5293.50", "planned_documents": 7},
            "transactions": history[:6], "updated_at": date.today().isoformat(),
        }
