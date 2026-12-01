"""HTTP adapter for the organiser-provided banking Mock API.

All paths, headers and payload keys in this module are transcribed from the
organiser DOCX specifications. The base URL and JWT are deployment settings;
no host, token or customer identity is hard-coded.
"""
from __future__ import annotations

import os
from typing import Any
from uuid import uuid4

import httpx


class BankingApiError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable


class BankingMockHttpAdapter:
    """Async client for the exact API surface supplied in Хакатон.rar."""

    def __init__(
        self,
        *,
        base_url: str,
        access_token: str,
        timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not base_url.strip() or not access_token.strip():
            raise ValueError("Banking Mock API URL and access token are required.")
        self._base_url = base_url.rstrip("/")
        self._token = access_token
        self._timeout = timeout_seconds
        self._client = client

    @classmethod
    def from_env(cls) -> "BankingMockHttpAdapter":
        return cls(
            base_url=os.environ["BANKING_API_BASE_URL"],
            access_token=os.environ["BANKING_API_TOKEN"],
            timeout_seconds=float(os.getenv("BANKING_API_TIMEOUT_SECONDS", "10")),
        )

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "X-Request-ID": str(uuid4()),
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"
        if idempotency_key:
            headers["X-Idempotency-Key"] = idempotency_key

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(
            base_url=self._base_url, timeout=self._timeout
        )
        try:
            response = await client.request(
                method,
                path,
                params=params,
                json=json_body,
                headers=headers,
            )
        except httpx.TimeoutException as exc:
            raise BankingApiError(504, "BANKING_TIMEOUT", "Истекло время ожидания ответа банковского Mock API.", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise BankingApiError(502, "BANKING_UNAVAILABLE", "Банковский Mock API временно недоступен.", retryable=True) from exc
        finally:
            if owns_client:
                await client.aclose()

        if not 200 <= response.status_code < 300:
            payload = response.json() if response.content else {}
            error = payload.get("error", {}) if isinstance(payload, dict) else {}
            code = error.get("code") or f"BANKING_HTTP_{response.status_code}"
            # Do not forward raw upstream messages: they may echo account data.
            message = "Банковский Mock API отклонил запрос."
            retryable = response.status_code in {429, 500, 502, 503, 504}
            raise BankingApiError(response.status_code, code, message, retryable=retryable)
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise BankingApiError(502, "BANKING_INVALID_RESPONSE", "Банковский Mock API вернул некорректный JSON.", retryable=True) from exc

    async def get_client_profile(self, client_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/api/v1/clients/{int(client_id)}")

    async def list_accounts(self, client_id: str) -> list[dict[str, Any]]:
        profile = await self.get_client_profile(client_id)
        return [{"accountNumber": account, "clientId": int(client_id)} for account in profile.get("accounts", [])]

    async def get_account_balance(self, account_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/api/v1/accounts/{account_id}/balance")

    async def search_counterparties(
        self, client_id: str, query: str = "", *, unp: str | None = None
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if query:
            params["name"] = query
        if unp:
            params["unp"] = unp
        result = await self._request(
            "GET", f"/api/v1/clients/{int(client_id)}/counterparties", params=params
        )
        return result if isinstance(result, list) else []

    async def search_documents(
        self, client_id: str, filters: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        from decimal import Decimal, InvalidOperation

        filters = filters or {}
        allowed = {"docType", "statusId", "dateFrom", "dateTo", "isFavorite", "limit", "offset"}
        params = {k: v for k, v in filters.items() if k in allowed and v is not None}
        period = filters.get("period")
        if period:
            # The organiser API accepts ISO dates, not natural-language periods.
            # Do not silently drop a semantic filter and return unrelated records.
            if isinstance(period, dict) and set(period) <= {"dateFrom", "dateTo"}:
                params.update({k: v for k, v in period.items() if v is not None})
            else:
                raise BankingApiError(
                    422, "UNSUPPORTED_PERIOD_FILTER",
                    "Для поиска по периоду передайте dateFrom/dateTo в формате YYYY-MM-DD."
                )
        result = await self._request(
            "GET", f"/api/v1/clients/{int(client_id)}/documents", params=params
        )
        documents = result if isinstance(result, list) else []
        currency_codes = {"BYN": "933", "USD": "840", "EUR": "978", "RUB": "643"}

        def attributes(document: dict[str, Any]) -> dict[str, Any]:
            return {
                item.get("enumName"): item.get("value")
                for item in document.get("attributes", [])
                if isinstance(item, dict) and item.get("enumName")
            }

        filtered = []
        for document in documents:
            attrs = attributes(document)
            if filters.get("counterparty") and str(filters["counterparty"]).casefold() not in str(attrs.get("COMMON_COLUMNS_CONTRAGENT", "")).casefold():
                continue
            if filters.get("exclude_counterparty") and str(filters["exclude_counterparty"]).casefold() in str(attrs.get("COMMON_COLUMNS_CONTRAGENT", "")).casefold():
                continue
            if filters.get("purpose") and str(filters["purpose"]).casefold() not in str(attrs.get("PAYMENT_PURPOSE", "")).casefold():
                continue
            if filters.get("account") and str(filters["account"]) not in str(attrs.get("COMMON_COLUMNS_CUSTOMER_ACCOUNT", "")):
                continue
            currency_filter = filters.get("currency")
            if currency_filter:
                expected_code = currency_codes.get(str(currency_filter).upper(), str(currency_filter))
                if expected_code != str(attrs.get("COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE", "")):
                    continue
            if filters.get("amount") is not None:
                try:
                    if Decimal(str(attrs.get("COMMON_COLUMNS_AMOUNT", "NaN"))) != Decimal(str(filters["amount"])):
                        continue
                except (InvalidOperation, ValueError):
                    continue
            filtered.append(document)

        if filters.get("latest_only"):
            filtered.sort(
                key=lambda item: str(attributes(item).get("COMMON_COLUMNS_DATE_RECEIVED") or attributes(item).get("COMMON_COLUMNS_DOC_DATE") or ""),
                reverse=True,
            )
            filtered = filtered[:1]
        return filtered

    async def get_document(self, client_id: str, document_id: str) -> dict[str, Any]:
        documents = await self.search_documents(client_id, {"limit": 100, "offset": 0})
        for document in documents:
            if str(document.get("id")) == str(document_id):
                return document
        raise BankingApiError(404, "DOCUMENT_NOT_FOUND", "Документ не найден.")

    async def get_document_status(self, client_id: str, document_id: str) -> dict[str, Any]:
        document = await self.get_document(client_id, document_id)
        return {"id": document.get("id"), "status": document.get("status")}

    async def create_payment_document(
        self,
        client_id: str,
        *,
        customer_creator_id: int,
        idempotency_key: str,
        service_type: str = "MOBILE_CLIENT",
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/v1/clients/{int(client_id)}/documents",
            json_body={
                "docType": "PAYDOCBY",
                "serviceType": service_type,
                "customerCreatorId": customer_creator_id,
            },
            idempotency_key=idempotency_key,
        )

    async def fill_payment_document(
        self, client_id: str, document_id: str, attributes: list[dict[str, Any]]
    ) -> dict[str, Any]:
        if not attributes:
            raise ValueError("At least one payment attribute is required.")
        names = [item.get("enumName") for item in attributes]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate enumName values are not allowed.")
        return await self._request(
            "PATCH",
            f"/api/v1/clients/{int(client_id)}/documents/{int(document_id)}",
            json_body={"attributes": attributes},
        )
