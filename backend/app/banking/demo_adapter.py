"""Local adapter backed only by the organisers' supplied Hackathon archive dataset."""
from __future__ import annotations

import gzip
import json
import re
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

_FIXTURE_PATH = Path(__file__).with_name("fixtures") / "hackathon_dataset.json.gz"
_IBAN_RE = re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{24}$")

@lru_cache(maxsize=1)
def _dataset() -> dict[str, Any]:
    with gzip.open(_FIXTURE_PATH, "rt", encoding="utf-8") as source:
        payload = json.load(source)
    required = {"clients", "account_balances", "counterparties", "client_counterparties", "documents_by_client"}
    if not isinstance(payload, dict) or not required.issubset(payload):
        raise RuntimeError("Banking data has an invalid structure.")
    return payload

def _attributes(document: dict[str, Any]) -> dict[str, Any]:
    return {item["enumName"]: item.get("value") for item in document.get("attributes", [])
            if isinstance(item, dict) and isinstance(item.get("enumName"), str)}

def _date_iso(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, "%d.%m.%Y").date().isoformat()
    except ValueError:
        return None

def _mask_iban(value: str) -> str:
    return f"{value[:2]}**...{value[-4:]}"

def _mask_unp(value: Any) -> str | None:
    if value is None:
        return None
    raw = str(value)
    return f"***...{raw[-3:]}" if len(raw) > 3 else "***"

class DemoBankingAdapter:
    """Seven read operations over the exact client/account/counterparty/document fixtures."""

    def __init__(self, client_id: str = "2000000021") -> None:
        if not re.fullmatch(r"\d{1,18}", str(client_id)):
            raise ValueError("Client ID must be numeric.")
        self.client_id = str(client_id)
        self._data = _dataset()
        self._clients = {str(item["id"]): item for item in self._data["clients"]}
        if self.client_id not in self._clients:
            raise ValueError("Client profile is unavailable.")

    def _assert_client(self, client_id: str) -> dict[str, Any]:
        requested = str(client_id)
        if requested != self.client_id:
            raise PermissionError("Requested client is outside the authenticated scope.")
        profile = self._clients.get(requested)
        if profile is None:
            raise LookupError("Client not found.")
        return profile

    def _client_documents(self, client_id: str) -> list[dict[str, Any]]:
        self._assert_client(client_id)
        return list(self._data["documents_by_client"].get(str(client_id), []))

    @staticmethod
    def _profile_accounts(profile: dict[str, Any]) -> list[str]:
        return [value for value in profile.get("accounts", [])
                if isinstance(value, str) and _IBAN_RE.fullmatch(value)]

    async def get_client_profile(self, client_id: str) -> dict[str, Any]:
        profile = self._assert_client(client_id)
        branch = profile.get("branch") if isinstance(profile.get("branch"), dict) else {}
        return {"client_id": str(profile["id"]),
                "bank_name": branch.get("nameBic"),
                "accounts_count": len(self._profile_accounts(profile))}

    async def list_accounts(self, client_id: str) -> list[dict[str, Any]]:
        profile = self._assert_client(client_id)
        return [{"accountNumber": _mask_iban(account), "accountSuffix": account[-4:],
                 "clientId": int(client_id)} for account in self._profile_accounts(profile)]

    async def get_account_balance(self, client_id: str, account_reference: str) -> dict[str, Any]:
        profile = self._assert_client(client_id)
        if not isinstance(account_reference, str) or not account_reference.strip():
            raise ValueError("Account reference is required.")
        reference = account_reference.strip().upper()
        accounts = self._profile_accounts(profile)
        if _IBAN_RE.fullmatch(reference):
            matches = [account for account in accounts if account == reference]
        elif re.fullmatch(r"\d{4}", reference):
            matches = [account for account in accounts if account.endswith(reference)]
        else:
            raise ValueError("Pass a full IBAN or its last four digits.")
        if len(matches) != 1:
            raise PermissionError("The requested account is not uniquely owned by this client.")
        account = matches[0]
        rows = [row for row in self._data["account_balances"]
                if str(row["client_id"]) == str(client_id) and row["account_number"] == account]
        if len(rows) != 1:
            # Do not silently attach orphan balance rows to a different profile account.
            raise LookupError("No unambiguous balance exists for this account.")
        amount = Decimal(str(rows[0]["balance"])).quantize(Decimal("0.01"))
        return {"accountNumber": _mask_iban(account), "clientId": int(client_id),
                "currency": {"code": "933", "alphaCode": "BYN"}, "balance": format(amount, ".2f")}

    @staticmethod
    def _name_matches(query: str, candidate: str) -> bool:
        normalized_query = re.sub(r"[^0-9a-zа-яё]+", " ", query.casefold()).strip()
        normalized_candidate = re.sub(r"[^0-9a-zа-яё]+", " ", candidate.casefold()).strip()
        if not normalized_query:
            return True
        tokens = [token for token in normalized_query.split() if token not in {"ооо", "ип"}]
        return normalized_query in normalized_candidate or all(token in normalized_candidate for token in tokens)

    async def search_counterparties(self, client_id: str, query: str = "",
                                    *, unp: str | None = None) -> list[dict[str, Any]]:
        self._assert_client(client_id)
        allowed_ids = {str(row["counterparty_id"]) for row in self._data["client_counterparties"]
                       if str(row["client_id"]) == str(client_id)}
        matches = []
        for party in self._data["counterparties"]:
            party_id = str(party.get("counterparty_id", ""))
            if party_id not in allowed_ids:
                continue
            if query and not self._name_matches(query, str(party.get("name", ""))):
                continue
            if unp and str(party.get("unp")) != str(unp):
                continue
            account = party.get("account")
            if not isinstance(account, str) or not _IBAN_RE.fullmatch(account):
                continue
            matches.append({"counterparty_id": party_id, "name": party.get("name"),
                "unp_masked": _mask_unp(party.get("unp")), "account_masked": _mask_iban(account),
                "bank": party.get("bank"), "bic": party.get("bic"), "client_id": str(client_id)})
        return matches

    @staticmethod
    def _normalize_document(document: dict[str, Any]) -> dict[str, Any]:
        attributes = _attributes(document)
        status = document.get("status") if isinstance(document.get("status"), dict) else {}
        currency_code = attributes.get("COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE")
        currency = {"933": "BYN", "840": "USD", "978": "EUR", "643": "RUB"}.get(currency_code, currency_code)
        return {"id": str(document.get("id")), "docType": document.get("docType"),
            "date": _date_iso(attributes.get("COMMON_COLUMNS_DOC_DATE")),
            "amount": attributes.get("COMMON_COLUMNS_AMOUNT"), "currency": currency,
            "counterparty_name": attributes.get("COMMON_COLUMNS_CONTRAGENT"),
            "purpose": attributes.get("PAYMENT_PURPOSE"),
            "status": {"id": status.get("id"), "name": status.get("name")}}

    async def search_documents(self, client_id: str,
                               filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self._assert_client(client_id)
        filters = filters or {}
        date_from, date_to = filters.get("dateFrom"), filters.get("dateTo")
        expected_amount = Decimal(str(filters["amount"])) if filters.get("amount") is not None else None
        expected_currency = filters.get("currency")
        selected = []
        for document in self._client_documents(client_id):
            attrs = _attributes(document)
            doc_date = _date_iso(attrs.get("COMMON_COLUMNS_DOC_DATE"))
            if date_from and (doc_date is None or doc_date < date_from):
                continue
            if date_to and (doc_date is None or doc_date > date_to):
                continue
            if expected_amount is not None:
                try:
                    if Decimal(str(attrs.get("COMMON_COLUMNS_AMOUNT"))) != expected_amount:
                        continue
                except Exception:
                    continue
            code = attrs.get("COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE")
            currency = {"933": "BYN", "840": "USD", "978": "EUR", "643": "RUB"}.get(code, code)
            if expected_currency and str(expected_currency).upper() not in {str(currency).upper(), str(code).upper()}:
                continue
            party = str(attrs.get("COMMON_COLUMNS_CONTRAGENT") or "")
            if filters.get("counterparty") and not self._name_matches(str(filters["counterparty"]), party):
                continue
            if filters.get("exclude_counterparty") and self._name_matches(str(filters["exclude_counterparty"]), party):
                continue
            if filters.get("purpose") and str(filters["purpose"]).casefold() not in str(attrs.get("PAYMENT_PURPOSE") or "").casefold():
                continue
            account = str(attrs.get("COMMON_COLUMNS_CUSTOMER_ACCOUNT") or "")
            account_ref = filters.get("account")
            if account_ref and str(account_ref).strip().upper() not in {account.upper(), account[-4:]}:
                continue
            selected.append((document, doc_date or ""))
        selected.sort(key=lambda pair: (pair[1], str(pair[0].get("id"))), reverse=True)
        result = [self._normalize_document(document) for document, _ in selected]
        return result[:1] if filters.get("latest_only") is True else result[:100]

    async def get_document(self, client_id: str, document_id: str) -> dict[str, Any]:
        self._assert_client(client_id)
        if not re.fullmatch(r"\d{1,20}", str(document_id)):
            raise ValueError("Document ID must be numeric.")
        for document in self._client_documents(client_id):
            if str(document.get("id")) == str(document_id):
                return self._normalize_document(document)
        raise LookupError("Document not found for this client.")

    async def get_document_for_repeat_payment(self, client_id: str, document_id: str) -> dict[str, Any]:
        """Return a verified executed-document view with only the payer IBAN suffix."""
        profile = self._assert_client(client_id)
        if not re.fullmatch(r"\d{1,20}", str(document_id)):
            raise ValueError("Document ID must be numeric.")
        for document in self._client_documents(client_id):
            if str(document.get("id")) != str(document_id):
                continue
            attributes = _attributes(document)
            payer_account = attributes.get("COMMON_COLUMNS_CUSTOMER_ACCOUNT")
            if not isinstance(payer_account, str) or not _IBAN_RE.fullmatch(payer_account):
                raise ValueError("Source document has no valid payer account.")
            if payer_account not in self._profile_accounts(profile):
                raise PermissionError("Source document payer account is outside the authenticated client scope.")
            result = self._normalize_document(document)
            result["payer_account_suffix"] = payer_account[-4:]
            return result
        raise LookupError("Document not found for this client.")

    async def get_document_status(self, client_id: str, document_id: str) -> dict[str, Any]:
        document = await self.get_document(client_id, document_id)
        return {"id": document["id"], "status": document["status"]}

    async def resolve_payment_details(self, *args, **kwargs) -> dict[str, Any]:
        raise RuntimeError("The archive-backed demo adapter is read-only; payment details are not exposed.")

    async def create_payment_draft(self, *args, **kwargs) -> dict[str, str]:
        raise RuntimeError("The archive-backed demo adapter is read-only; no bank draft was created.")

    async def fill_payment_draft(self, *args, **kwargs) -> dict[str, Any]:
        raise RuntimeError("The archive-backed demo adapter is read-only; no bank document was changed.")

    def get_overview(self, client_id: str) -> dict[str, Any]:
        profile = self._assert_client(client_id)
        accounts = self._profile_accounts(profile)
        balance_row = next((row for account in accounts for row in self._data["account_balances"]
            if str(row["client_id"]) == str(client_id) and row["account_number"] == account), None)
        balance, suffix = "—", accounts[0][-4:] if accounts else "—"
        if balance_row is not None:
            balance = format(Decimal(str(balance_row["balance"])).quantize(Decimal("0.01")), ".2f")
            suffix = str(balance_row["account_number"])[-4:]
        normalized = [self._normalize_document(item) for item in self._client_documents(client_id)]
        normalized.sort(key=lambda item: (item.get("date") or "", item["id"]), reverse=True)
        dated = [item["date"] for item in normalized if item.get("date")]
        period = max(dated)[:7] if dated else None
        period_docs = [item for item in normalized if period and item.get("date", "").startswith(period)]
        outflows = sum(
            (
                Decimal(str(item["amount"]))
                for item in period_docs
                if item.get("docType") == "PAYDOCBY"
                and item.get("currency") == "BYN"
                and item.get("status", {}).get("name") == "Исполнен"
                and item.get("amount") is not None
            ),
            Decimal("0"),
        )
        return {"client": {"account_suffix": suffix},
            "balance": balance, "currency": "BYN",
            "metrics": {"inflows_month": "—", "outflows_month": format(outflows, ".2f"),
                        "period_net": "—", "planned_documents": 0},
            "transactions": normalized[:20], "updated_at": max(dated) if dated else "2026-11-23",
}
