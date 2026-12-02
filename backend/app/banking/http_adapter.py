"""HTTP adapter for the organiser-provided Banking Mock API.

The public methods return deliberately reduced response objects. Raw profile,
account and document payloads never cross this adapter boundary into the agent.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit, quote
from uuid import UUID, uuid4

import httpx


_IBAN_RE = re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{24}$")
_MONEY_RE = re.compile(r"^-?[0-9]+\.[0-9]{2}$")
_ALLOWED_CURRENCY_CODES = {"933": "BYN", "840": "USD", "978": "EUR", "643": "RUB"}
_MAX_DOCUMENT_SCAN = 500
_PAGE_SIZE = 100


class BankingApiError(RuntimeError):
    """Sanitized upstream failure; never stores the upstream response body."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable


class BankingMockHttpAdapter:
    """Async client for the documented organiser Banking Mock API endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        access_token: str,
        timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        parsed = urlsplit(base_url.strip())
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Banking API base URL must be an HTTPS origin or path.")
        if not access_token or not access_token.strip():
            raise ValueError("Banking API access token is required.")
        if not 0 < timeout_seconds <= 30:
            raise ValueError("Banking API timeout must be greater than 0 and at most 30 seconds.")

        self._base_url = base_url.rstrip("/")
        self._token = access_token.strip()
        self._timeout = timeout_seconds
        self._client = client

    @classmethod
    def from_env(cls) -> "BankingMockHttpAdapter":
        """Build from deployment settings; never falls back to guessed defaults."""
        base_url = os.environ["BANKING_API_BASE_URL"]
        access_token = os.environ["BANKING_API_TOKEN"]
        timeout = float(os.getenv("BANKING_API_TIMEOUT_SECONDS", "10"))
        return cls(
            base_url=base_url,
            access_token=access_token,
            timeout_seconds=timeout,
        )

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _request(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        method: str = "GET",
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        expected_status: int | tuple[int, ...] = 200,
        include_headers: bool = False,
    ) -> Any:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "X-Request-ID": str(uuid4()),
            "Accept": "application/json",
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        if idempotency_key is not None:
            headers["X-Idempotency-Key"] = idempotency_key

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(self._timeout),
            follow_redirects=False,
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
            raise BankingApiError(
                504,
                "BANKING_TIMEOUT",
                "Истекло время ожидания ответа банковского сервиса.",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise BankingApiError(
                502,
                "BANKING_UNAVAILABLE",
                "Банковский сервис временно недоступен.",
                retryable=True,
            ) from exc
        finally:
            if owns_client:
                await client.aclose()

        expected = {expected_status} if isinstance(expected_status, int) else set(expected_status)
        if response.status_code not in expected:
            self._raise_upstream_error(response)

        content_type = response.headers.get("content-type", "").lower()
        if "application/json" not in content_type:
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул ответ в неподдерживаемом формате.",
                retryable=True,
            )
        try:
            payload = response.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул некорректный JSON.",
                retryable=True,
            ) from exc
        return (payload, response.headers) if include_headers else payload

    @staticmethod
    def _raise_upstream_error(response: httpx.Response) -> None:
        # The two documented error envelopes differ. Read only a known error code;
        # never forward an upstream message, path, timestamp, or raw payload.
        upstream_code = None
        try:
            payload = response.json()
            if isinstance(payload, dict):
                nested = payload.get("error")
                if isinstance(nested, dict):
                    upstream_code = nested.get("code")
        except (ValueError, UnicodeDecodeError):
            pass

        status_codes = {
            400: ("BANKING_BAD_REQUEST", False, "Банковский сервис отклонил параметры запроса."),
            401: ("BANKING_UNAUTHORIZED", False, "Не удалось авторизоваться в банковском сервисе."),
            403: ("BANKING_FORBIDDEN", False, "Недостаточно прав для запрошенных банковских данных."),
            404: ("BANKING_NOT_FOUND", False, "Запрошенные банковские данные не найдены."),
            409: ("BANKING_CONFLICT", False, "Банковский сервис сообщил о конфликте состояния."),
            422: ("BANKING_VALIDATION_ERROR", False, "Банковский сервис не прошёл проверку данных."),
            429: ("BANKING_RATE_LIMITED", True, "Банковский сервис временно ограничил частоту запросов."),
            500: ("BANKING_INTERNAL_ERROR", True, "В банковском сервисе произошла внутренняя ошибка."),
            502: ("BANKING_BAD_GATEWAY", True, "Банковская система временно недоступна."),
            503: ("BANKING_UNAVAILABLE", True, "Банковский сервис временно недоступен."),
            504: ("BANKING_TIMEOUT", True, "Истекло время ожидания ответа банковской системы."),
        }
        code, retryable, message = status_codes.get(
            response.status_code,
            ("BANKING_UPSTREAM_ERROR", False, "Банковский сервис не смог выполнить запрос."),
        )
        # ACCOUNT_NOT_FOUND is the only organiser-specific code used by the
        # balance API and is safe to preserve as an identifier.
        if upstream_code == "ACCOUNT_NOT_FOUND" and response.status_code == 404:
            code = "ACCOUNT_NOT_FOUND"
        raise BankingApiError(response.status_code, code, message, retryable=retryable)

    @staticmethod
    def _client_number(client_id: str) -> int:
        if not isinstance(client_id, str) or not re.fullmatch(r"[0-9]{1,20}", client_id):
            raise BankingApiError(
                400, "INVALID_CLIENT_ID", "Идентификатор клиента имеет неверный формат."
            )
        return int(client_id)

    @staticmethod
    def _require_object(value: Any, operation: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                f"Банковский сервис вернул некорректные данные для операции {operation}.",
                retryable=True,
            )
        return value

    @staticmethod
    def _require_list(value: Any, operation: str) -> list[dict[str, Any]]:
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                f"Банковский сервис вернул некорректный список для операции {operation}.",
                retryable=True,
            )
        return value

    @classmethod
    def _require_wrapped_list(cls, value: Any, key: str, operation: str) -> list[dict[str, Any]]:
        if isinstance(value, dict) and key in value:
            value = value[key]
        return cls._require_list(value, operation)

    async def _get_profile(self, client_id: str) -> dict[str, Any]:
        client_number = self._client_number(client_id)
        raw_profile = await self._request(f"/api/v1/clients/{client_number}")
        if isinstance(raw_profile, dict) and "clients" in raw_profile:
            clients = self._require_wrapped_list(raw_profile, "clients", "client profiles")
            profile = next(
                (
                    item for item in clients
                    if str(item.get("Id", item.get("id"))) == str(client_number)
                ),
                None,
            )
            if profile is None:
                raise BankingApiError(
                    404,
                    "BANKING_NOT_FOUND",
                    "Клиент не найден в банковском сервисе.",
                )
        else:
            profile = self._require_object(raw_profile, "client profile")
        returned_id = profile.get("Id", profile.get("id"))
        if str(returned_id) != str(client_number):
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул профиль другого клиента.",
                retryable=False,
            )
        accounts = profile.get("accounts")
        if not isinstance(accounts, list) or any(
            not isinstance(account, str) or not _IBAN_RE.fullmatch(account)
            for account in accounts
        ):
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул некорректный список счетов.",
                retryable=False,
            )
        return profile

    async def get_client_profile(self, client_id: str) -> dict[str, Any]:
        profile = await self._get_profile(client_id)
        branch = profile.get("branch")
        branch = branch if isinstance(branch, dict) else {}
        # Exclude UNP, legal address, contacts and complete account numbers.
        return {
            "client_id": str(self._client_number(client_id)),
            "name": profile.get("name") if isinstance(profile.get("name"), str) else None,
            "bank_name": branch.get("nameBic") if isinstance(branch.get("nameBic"), str) else None,
            "accounts_count": len(profile["accounts"]),
        }

    @staticmethod
    def _mask_iban(account_number: str) -> str:
        return f"{account_number[:2]}**...{account_number[-4:]}"

    @staticmethod
    def _mask_unp(unp: Any) -> str | None:
        if unp is None:
            return None
        value = str(unp)
        return f"***...{value[-3:]}" if len(value) > 3 else "***"

    async def list_accounts(self, client_id: str) -> list[dict[str, Any]]:
        profile = await self._get_profile(client_id)
        client_number = self._client_number(client_id)
        # Keep the canonical IBAN only inside the adapter for ownership checks.
        return [
            {
                "accountNumber": self._mask_iban(account),
                "accountSuffix": account[-4:],
                "clientId": client_number,
            }
            for account in profile["accounts"]
        ]

    async def get_account_balance(
        self,
        client_id: str,
        account_reference: str,
    ) -> dict[str, Any]:
        """Resolve only an account owned by this client before requesting balance.

        The caller may supply a full IBAN or an unambiguous last-four-digit suffix.
        A full IBAN is never included in the returned tool result.
        """
        client_number = self._client_number(client_id)
        if not isinstance(account_reference, str) or not account_reference.strip():
            raise BankingApiError(400, "INVALID_ACCOUNT_REFERENCE", "Укажите счёт для проверки остатка.")
        reference = account_reference.strip().upper()
        profile = await self._get_profile(client_id)
        if _IBAN_RE.fullmatch(reference):
            matches = [account for account in profile["accounts"] if account == reference]
        elif re.fullmatch(r"[0-9]{4}", reference):
            matches = [account for account in profile["accounts"] if account.endswith(reference)]
        else:
            raise BankingApiError(
                400, "INVALID_ACCOUNT_REFERENCE",
                "Для выбора счёта передайте IBAN или его последние четыре цифры.",
            )
        if not matches:
            raise BankingApiError(
                403, "ACCOUNT_SCOPE_MISMATCH",
                "Счёт не принадлежит клиенту текущей сессии.",
            )
        if len(matches) != 1:
            raise BankingApiError(
                409, "ACCOUNT_REFERENCE_AMBIGUOUS",
                "Последние цифры соответствуют нескольким счетам. Уточните IBAN.",
            )

        canonical_account = matches[0]
        payload = self._require_object(
            await self._request(
                f"/api/v1/accounts/{quote(canonical_account, safe='')}/balance"
            ),
            "account balance",
        )
        if (
            payload.get("accountNumber") != canonical_account
            or str(payload.get("clientId")) != str(client_number)
        ):
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул остаток не для выбранного счёта.",
                retryable=False,
            )
        currency = payload.get("currency")
        if not isinstance(currency, dict):
            raise BankingApiError(
                502, "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул некорректную валюту счёта.", retryable=True
            )
        currency_code = currency.get("code")
        alpha_code = currency.get("alphaCode")
        if (
            not isinstance(currency_code, str)
            or _ALLOWED_CURRENCY_CODES.get(currency_code) != alpha_code
        ):
            raise BankingApiError(
                502, "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул неизвестную валюту счёта.", retryable=False
            )
        balance = payload.get("balance")
        if not isinstance(balance, str) or not _MONEY_RE.fullmatch(balance):
            raise BankingApiError(
                502, "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул некорректный денежный остаток.", retryable=False
            )
        try:
            if not Decimal(balance).is_finite():
                raise InvalidOperation
        except InvalidOperation as exc:
            raise BankingApiError(
                502, "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул некорректный денежный остаток.", retryable=False
            ) from exc
        return {
            "accountNumber": self._mask_iban(canonical_account),
            "clientId": client_number,
            "currency": {"code": currency_code, "alphaCode": alpha_code},
            "balance": balance,
        }

    async def resolve_payment_details(
        self,
        client_id: str,
        *,
        payer_account_reference: str,
        counterparty_name: str,
    ) -> dict[str, Any]:
        """Resolve private payment fields for Backend-only use; never call from AI tools."""
        client_number = self._client_number(client_id)
        if not isinstance(payer_account_reference, str) or not payer_account_reference.strip():
            raise BankingApiError(400, "INVALID_PAYER_ACCOUNT", "Укажите счёт списания.")
        reference = payer_account_reference.strip().upper()
        profile = await self._get_profile(str(client_number))
        if _IBAN_RE.fullmatch(reference):
            owned = [account for account in profile["accounts"] if account == reference]
        elif re.fullmatch(r"[0-9]{4}", reference):
            owned = [account for account in profile["accounts"] if account.endswith(reference)]
        else:
            raise BankingApiError(400, "INVALID_PAYER_ACCOUNT", "Для счёта списания укажите IBAN или последние четыре цифры.")
        if not owned:
            raise BankingApiError(403, "ACCOUNT_SCOPE_MISMATCH", "Счёт списания не принадлежит клиенту текущей сессии.")
        if len(owned) != 1:
            raise BankingApiError(409, "ACCOUNT_REFERENCE_AMBIGUOUS", "Последние цифры соответствуют нескольким счетам. Уточните счёт.")
        if not isinstance(counterparty_name, str) or not counterparty_name.strip() or len(counterparty_name) > 160:
            raise BankingApiError(400, "INVALID_COUNTERPARTY", "Укажите точное название контрагента.")

        raw_response = await self._request(
            f"/api/v1/clients/{client_number}/counterparties",
            params={"name": counterparty_name.strip()},
        )
        raw_items = self._require_wrapped_list(raw_response, "counterparties", "counterparties")
        exact_matches = [
            item for item in raw_items
            if isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and item["name"].strip().casefold() == counterparty_name.strip().casefold()
        ]
        if not exact_matches:
            raise BankingApiError(404, "COUNTERPARTY_NOT_FOUND", "Контрагент не найден в банковском справочнике.")
        if len(exact_matches) != 1:
            raise BankingApiError(409, "COUNTERPARTY_AMBIGUOUS", "В банковском справочнике найдено несколько одинаковых контрагентов.")
        item = exact_matches[0]
        counterparty_id = item.get("counterparty_id")
        name = item.get("name")
        unp = item.get("unp")
        account = item.get("account")
        bank = item.get("bank")
        bic = item.get("bic")
        if (
            isinstance(counterparty_id, bool)
            or not isinstance(counterparty_id, (str, int))
            or not isinstance(name, str)
            or not isinstance(unp, (str, int))
            or not re.fullmatch(r"[0-9]{9}", str(unp))
            or not isinstance(account, str)
            or not _IBAN_RE.fullmatch(account)
            or not isinstance(bank, str)
            or not bank.strip()
            or not isinstance(bic, str)
            or not re.fullmatch(r"[A-Z0-9]{8}(?:[A-Z0-9]{3})?", bic)
        ):
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                "Банковский справочник вернул неполные реквизиты контрагента.",
                retryable=False,
            )
        payer_account = owned[0]
        return {
            "payer_account": payer_account,
            "payer_account_masked": self._mask_iban(payer_account),
            "counterparty": {
                "counterparty_id": str(counterparty_id),
                "name": name,
                "unp": str(unp),
                "account": account,
                "account_masked": self._mask_iban(account),
                "bank": bank,
                "bic": bic,
            },
        }

    async def search_counterparties(
        self,
        client_id: str,
        query: str = "",
        *,
        unp: str | None = None,
    ) -> list[dict[str, Any]]:
        client_number = self._client_number(client_id)
        if query and (not isinstance(query, str) or len(query) > 160):
            raise BankingApiError(400, "INVALID_COUNTERPARTY_QUERY", "Укажите корректное название контрагента.")
        params: dict[str, Any] = {}
        if query:
            params["name"] = query
        if unp:
            params["unp"] = unp
        raw_response = await self._request(
            f"/api/v1/clients/{client_number}/counterparties",
            params=params or None,
        )
        raw_items = self._require_wrapped_list(raw_response, "counterparties", "counterparties")
        safe_items: list[dict[str, Any]] = []
        for item in raw_items:
            account = item.get("account")
            if (
                not isinstance(item.get("counterparty_id"), (str, int))
                or not isinstance(item.get("name"), str)
                or not isinstance(account, str)
                or not _IBAN_RE.fullmatch(account)
                or not isinstance(item.get("bank"), str)
                or not isinstance(item.get("bic"), str)
            ):
                raise BankingApiError(
                    502, "BANKING_INVALID_RESPONSE",
                    "Банковский сервис вернул некорректные данные контрагента.",
                    retryable=True,
                )
            safe_items.append(
                {
                    "counterparty_id": str(item["counterparty_id"]),
                    "name": item["name"],
                    "unp_masked": self._mask_unp(item.get("unp")),
                    "account_masked": self._mask_iban(account),
                    "bank": item["bank"],
                    "bic": item["bic"],
                    "client_id": str(client_number),
                }
            )
        return safe_items

    @staticmethod
    def _attributes(document: dict[str, Any]) -> dict[str, Any]:
        attributes = document.get("attributes")
        if not isinstance(attributes, list):
            raise BankingApiError(
                502, "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул документ без корректного списка реквизитов.",
                retryable=True,
            )
        result: dict[str, Any] = {}
        for attribute in attributes:
            if not isinstance(attribute, dict) or not isinstance(attribute.get("enumName"), str):
                raise BankingApiError(
                    502, "BANKING_INVALID_RESPONSE",
                    "Банковский сервис вернул некорректный реквизит документа.",
                    retryable=True,
                )
            value = attribute.get("value")
            if value is not None and not isinstance(value, str):
                raise BankingApiError(
                    502, "BANKING_INVALID_RESPONSE",
                    "Банковский сервис вернул реквизит в неподдерживаемом формате.",
                    retryable=True,
                )
            result[attribute["enumName"]] = value
        return result

    @staticmethod
    def _document_datetime(attributes: dict[str, Any]) -> datetime:
        for key, fmt in (
            ("COMMON_COLUMNS_DATE_RECEIVED", "%d.%m.%Y %H:%M:%S"),
            ("COMMON_COLUMNS_DOC_DATE", "%d.%m.%Y"),
        ):
            raw = attributes.get(key)
            if isinstance(raw, str):
                try:
                    return datetime.strptime(raw, fmt)
                except ValueError:
                    continue
        return datetime.min

    @classmethod
    def _normalize_document(cls, document: dict[str, Any]) -> dict[str, Any]:
        document_id = document.get("id")
        doc_type = document.get("docType")
        status = document.get("status")
        if (
            not isinstance(document_id, (str, int))
            or isinstance(document_id, bool)
            or not isinstance(doc_type, str)
            or not isinstance(status, dict)
            or not isinstance(status.get("name"), str)
        ):
            raise BankingApiError(
                502, "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул документ с некорректной структурой.",
                retryable=True,
            )
        attributes = cls._attributes(document)
        amount = attributes.get("COMMON_COLUMNS_AMOUNT")
        if amount is not None and (
            not isinstance(amount, str) or not _MONEY_RE.fullmatch(amount)
        ):
            raise BankingApiError(
                502, "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул некорректную сумму документа.",
                retryable=False,
            )
        currency_code = attributes.get("COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE")
        currency = _ALLOWED_CURRENCY_CODES.get(currency_code, currency_code)
        document_date = attributes.get("COMMON_COLUMNS_DOC_DATE")
        if isinstance(document_date, str):
            try:
                document_date = datetime.strptime(document_date, "%d.%m.%Y").date().isoformat()
            except ValueError:
                document_date = None
        else:
            document_date = None
        status_id = status.get("id")
        return {
            "id": str(document_id),
            "docType": doc_type,
            "date": document_date,
            "amount": amount,
            "currency": currency,
            "counterparty_name": attributes.get("COMMON_COLUMNS_CONTRAGENT"),
            "purpose": attributes.get("PAYMENT_PURPOSE"),
            "status": {
                "id": status_id if isinstance(status_id, (str, int)) else None,
                "name": status["name"],
            },
        }

    async def _fetch_document_pages(
        self,
        client_id: str,
        *,
        server_filters: dict[str, Any] | None = None,
        scan_all: bool = False,
    ) -> list[dict[str, Any]]:
        client_number = self._client_number(client_id)
        filters = dict(server_filters or {})
        filters["limit"] = _PAGE_SIZE
        filters.setdefault("offset", 0)
        first_offset = filters["offset"]
        raw_documents: list[dict[str, Any]] = []
        offsets = range(first_offset, first_offset + (_MAX_DOCUMENT_SCAN if scan_all else _PAGE_SIZE), _PAGE_SIZE)
        for offset in offsets:
            params = {**filters, "offset": offset}
            raw_page = await self._request(
                f"/api/v1/clients/{client_number}/documents",
                params=params,
            )
            page = self._require_wrapped_list(raw_page, "documents", "documents")
            raw_documents.extend(page)
            if len(page) < _PAGE_SIZE:
                break
        if scan_all and len(raw_documents) == _MAX_DOCUMENT_SCAN:
            raise BankingApiError(
                422,
                "BANKING_RESULT_LIMIT_EXCEEDED",
                "Найдено слишком много документов для безопасной проверки. Уточните период или параметры поиска.",
                retryable=False,
            )
        return raw_documents

    async def search_documents(
        self,
        client_id: str,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        filters = filters or {}
        allowed = {
            "docType", "statusId", "dateFrom", "dateTo", "isFavorite",
            "limit", "offset", "counterparty", "exclude_counterparty",
            "amount", "currency", "period", "account", "purpose", "latest_only",
        }
        unknown = set(filters) - allowed
        if unknown:
            raise BankingApiError(400, "UNSUPPORTED_DOCUMENT_FILTER", "Передан неподдерживаемый фильтр документов.")
        # The organiser expects explicit ISO dateFrom/dateTo. The agent's
        # natural-language period is not silently discarded or guessed here.
        if filters.get("period"):
            raise BankingApiError(
                422, "UNSUPPORTED_PERIOD_FILTER",
                "Для поиска по периоду нужны точные dateFrom/dateTo в формате YYYY-MM-DD.",
            )
        server_filters: dict[str, Any] = {}
        for key in ("docType", "statusId", "dateFrom", "dateTo", "isFavorite"):
            value = filters.get(key)
            if value is not None:
                server_filters[key] = value
        for key in ("dateFrom", "dateTo"):
            if key in server_filters:
                try:
                    datetime.strptime(server_filters[key], "%Y-%m-%d")
                except (TypeError, ValueError) as exc:
                    raise BankingApiError(400, "INVALID_DOCUMENT_DATE", "Дата должна быть в формате YYYY-MM-DD.") from exc
        if "statusId" in server_filters and (
            not isinstance(server_filters["statusId"], int)
            or isinstance(server_filters["statusId"], bool)
            or server_filters["statusId"] <= 0
        ):
            raise BankingApiError(400, "INVALID_DOCUMENT_STATUS", "Идентификатор статуса документа некорректен.")
        if "isFavorite" in server_filters and type(server_filters["isFavorite"]) is not bool:
            raise BankingApiError(400, "INVALID_FAVORITE_FILTER", "Фильтр избранного должен быть логическим.")
        limit = filters.get("limit", _PAGE_SIZE)
        offset = filters.get("offset", 0)
        if (
            not isinstance(limit, int) or isinstance(limit, bool)
            or not 1 <= limit <= _PAGE_SIZE
            or not isinstance(offset, int) or isinstance(offset, bool)
            or offset < 0
        ):
            raise BankingApiError(400, "INVALID_DOCUMENT_PAGINATION", "Параметры пагинации документов некорректны.")
        server_filters.update({"limit": limit, "offset": offset})

        local_filter_keys = {
            "counterparty", "exclude_counterparty", "amount", "currency",
            "account", "purpose", "latest_only",
        }
        scan_all = any(key in filters for key in local_filter_keys)
        raw_documents = await self._fetch_document_pages(
            client_id,
            server_filters=server_filters,
            scan_all=scan_all,
        )
        filtered: list[dict[str, Any]] = []
        currency_codes = {value: key for key, value in _ALLOWED_CURRENCY_CODES.items()}
        expected_amount = None
        if filters.get("amount") is not None:
            try:
                expected_amount = Decimal(str(filters["amount"]))
            except InvalidOperation as exc:
                raise BankingApiError(400, "INVALID_AMOUNT_FILTER", "Сумма для поиска некорректна.") from exc
            if not expected_amount.is_finite() or expected_amount <= 0:
                raise BankingApiError(400, "INVALID_AMOUNT_FILTER", "Сумма для поиска должна быть положительной.")
        expected_currency = filters.get("currency")
        if expected_currency:
            expected_currency = currency_codes.get(str(expected_currency).upper(), str(expected_currency).upper())
        for raw in raw_documents:
            attributes = self._attributes(raw)
            counterparty = str(attributes.get("COMMON_COLUMNS_CONTRAGENT") or "")
            purpose = str(attributes.get("PAYMENT_PURPOSE") or "")
            account = str(attributes.get("COMMON_COLUMNS_CUSTOMER_ACCOUNT") or "")
            amount = attributes.get("COMMON_COLUMNS_AMOUNT")
            currency = str(attributes.get("COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE") or "")
            if filters.get("counterparty") and str(filters["counterparty"]).casefold() not in counterparty.casefold():
                continue
            if filters.get("exclude_counterparty") and str(filters["exclude_counterparty"]).casefold() in counterparty.casefold():
                continue
            if filters.get("purpose") and str(filters["purpose"]).casefold() not in purpose.casefold():
                continue
            if filters.get("account") and str(filters["account"]).casefold() not in account.casefold():
                continue
            if expected_currency and expected_currency not in {currency, _ALLOWED_CURRENCY_CODES.get(currency)}:
                continue
            if expected_amount is not None:
                try:
                    if Decimal(str(amount)) != expected_amount:
                        continue
                except (InvalidOperation, TypeError, ValueError):
                    continue
            filtered.append(raw)

        if filters.get("latest_only"):
            filtered.sort(
                key=lambda item: self._document_datetime(self._attributes(item)),
                reverse=True,
            )
            filtered = filtered[:1]
        return [self._normalize_document(item) for item in filtered]

    async def get_document(self, client_id: str, document_id: str) -> dict[str, Any]:
        if not isinstance(document_id, str) or not re.fullmatch(r"[0-9]{1,20}", document_id):
            raise BankingApiError(400, "INVALID_DOCUMENT_ID", "Идентификатор документа имеет неверный формат.")
        raw_documents = await self._fetch_document_pages(client_id, scan_all=True)
        for item in raw_documents:
            if str(item.get("id")) == document_id:
                return self._normalize_document(item)
        raise BankingApiError(404, "DOCUMENT_NOT_FOUND", "Документ не найден.")

    async def get_document_for_repeat_payment(self, client_id: str, document_id: str) -> dict[str, Any]:
        """Return an executed-document view with a verified, masked payer account suffix."""
        if not isinstance(document_id, str) or not re.fullmatch(r"[0-9]{1,20}", document_id):
            raise BankingApiError(400, "INVALID_DOCUMENT_ID", "Идентификатор документа имеет неверный формат.")
        raw_documents = await self._fetch_document_pages(client_id, scan_all=True)
        raw = next((item for item in raw_documents if str(item.get("id")) == document_id), None)
        if raw is None:
            raise BankingApiError(404, "DOCUMENT_NOT_FOUND", "Документ не найден.")
        attributes = self._attributes(raw)
        payer_account = attributes.get("COMMON_COLUMNS_CUSTOMER_ACCOUNT")
        if not isinstance(payer_account, str) or not _IBAN_RE.fullmatch(payer_account):
            raise BankingApiError(422, "SOURCE_ACCOUNT_UNAVAILABLE", "В исходном документе не удалось подтвердить счёт списания.")
        profile = await self._get_profile(client_id)
        if payer_account not in profile["accounts"]:
            raise BankingApiError(403, "ACCOUNT_SCOPE_MISMATCH", "Счёт исходного документа не принадлежит клиенту текущей сессии.")
        result = self._normalize_document(raw)
        result["payer_account_suffix"] = payer_account[-4:]
        return result

    async def get_document_status(self, client_id: str, document_id: str) -> dict[str, Any]:
        document = await self.get_document(client_id, document_id)
        return {"id": document["id"], "status": document["status"]}

    @staticmethod
    def _require_uuid(value: str, field_name: str) -> str:
        error_code = "INVALID_IDEMPOTENCY_KEY" if field_name == "X-Idempotency-Key" else "INVALID_UUID"
        if not isinstance(value, str):
            raise BankingApiError(400, error_code, f"Заголовок {field_name} должен быть UUID.")
        try:
            parsed = UUID(value)
        except (ValueError, TypeError, AttributeError) as exc:
            raise BankingApiError(400, error_code, f"Заголовок {field_name} должен быть UUID.") from exc
        if str(parsed) != value.lower():
            raise BankingApiError(400, error_code, f"Заголовок {field_name} должен быть UUID.")
        return str(parsed)

    @staticmethod
    def _validate_document_attributes(
        attributes: Any,
        *,
        owned_accounts: list[str],
    ) -> list[dict[str, Any]]:
        writable = {
            "PAYMENT_TYPE",
            "PAYMENT_URGENCY",
            "CHARGES_TYPE",
            "COMMON_COLUMNS_DOC_DATE",
            "COMMON_COLUMNS_DOC_NUMBER",
            "COMMON_COLUMNS_CUSTOMER_ACCOUNT",
            "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE",
            "COMMON_COLUMNS_AMOUNT",
            "PAYMENT_PURPOSE",
            "COMMON_COLUMNS_CONTRAGENT",
            "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER",
            "COMMON_COLUMNS_CONTRAGENT_ACCOUNT",
            "CONTRAGENT_BANK_NAME",
            "COMMON_COLUMNS_CONTRAGENT_BANK_BIC",
            "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE",
        }
        if not isinstance(attributes, list) or not attributes:
            raise BankingApiError(
                400,
                "INVALID_DOCUMENT_ATTRIBUTES",
                "Передайте непустой массив реквизитов документа.",
            )
        seen: set[str] = set()
        normalized: list[dict[str, Any]] = []
        for item in attributes:
            if not isinstance(item, dict):
                raise BankingApiError(400, "INVALID_DOCUMENT_ATTRIBUTES", "Реквизит документа имеет неверный формат.")
            enum_name = item.get("enumName")
            value = item.get("value")
            if not isinstance(enum_name, str) or enum_name not in writable:
                raise BankingApiError(
                    400,
                    "READ_ONLY_OR_UNKNOWN_ATTRIBUTE",
                    "Передан неизвестный или системный реквизит, недоступный для редактирования.",
                )
            if enum_name in seen:
                raise BankingApiError(
                    400,
                    "DUPLICATE_DOCUMENT_ATTRIBUTE",
                    "Один и тот же enumName нельзя передавать дважды.",
                )
            seen.add(enum_name)
            if value is not None and not isinstance(value, str):
                raise BankingApiError(
                    422,
                    "INVALID_DOCUMENT_ATTRIBUTE_VALUE",
                    "Значение реквизита должно быть строкой или null.",
                )
            if value == "":
                normalized.append({"enumName": enum_name, "value": ""})
                continue
            if value is None:
                normalized.append({"enumName": enum_name, "value": None})
                continue

            if enum_name in {"COMMON_COLUMNS_CUSTOMER_ACCOUNT", "COMMON_COLUMNS_CONTRAGENT_ACCOUNT"}:
                if not _IBAN_RE.fullmatch(value):
                    raise BankingApiError(
                        422,
                        "INVALID_IBAN",
                        "Номер счёта должен быть IBAN длиной 28 символов.",
                    )
                if enum_name == "COMMON_COLUMNS_CUSTOMER_ACCOUNT" and value not in owned_accounts:
                    raise BankingApiError(
                        403,
                        "ACCOUNT_SCOPE_MISMATCH",
                        "Счёт списания не принадлежит клиенту текущей сессии.",
                    )
            elif enum_name == "COMMON_COLUMNS_AMOUNT":
                if not _MONEY_RE.fullmatch(value):
                    raise BankingApiError(
                        422,
                        "INVALID_AMOUNT",
                        "Сумма должна быть положительным decimal-значением с двумя знаками после точки.",
                    )
                try:
                    amount = Decimal(value)
                except InvalidOperation as exc:
                    raise BankingApiError(422, "INVALID_AMOUNT", "Сумма платежа некорректна.") from exc
                if not amount.is_finite() or amount <= 0:
                    raise BankingApiError(422, "INVALID_AMOUNT", "Сумма платежа должна быть положительной.")
            elif enum_name == "COMMON_COLUMNS_DOC_DATE":
                try:
                    datetime.strptime(value, "%d.%m.%Y")
                except ValueError as exc:
                    raise BankingApiError(
                        422,
                        "INVALID_DOCUMENT_DATE",
                        "Дата документа должна иметь формат DD.MM.YYYY.",
                    ) from exc
            elif enum_name == "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE" and value not in _ALLOWED_CURRENCY_CODES:
                raise BankingApiError(422, "UNSUPPORTED_CURRENCY", "Код валюты не поддерживается.")
            elif enum_name in {"PAYMENT_TYPE", "PAYMENT_URGENCY", "CHARGES_TYPE"}:
                if not re.fullmatch(r"[0-9]{1,4}", value):
                    raise BankingApiError(422, "INVALID_PAYMENT_CODE", "Код платёжного реквизита некорректен.")
            elif enum_name == "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE":
                if not re.fullmatch(r"[0-9]{3}", value):
                    raise BankingApiError(422, "INVALID_COUNTRY_CODE", "Код страны банка должен содержать три цифры.")

            normalized.append({"enumName": enum_name, "value": value})
        return normalized

    async def create_payment_draft(
        self,
        client_id: str,
        *,
        doc_type: str,
        service_type: str,
        customer_creator_id: int,
        idempotency_key: str,
    ) -> dict[str, str]:
        """Create a bank-side draft only; this operation never signs or submits it."""
        client_number = self._client_number(client_id)
        if doc_type != "PAYDOCBY":
            raise BankingApiError(400, "UNSUPPORTED_DOCUMENT_TYPE", "Поддерживается только PAYDOCBY.")
        if service_type not in {"MOBILE_CLIENT", "INTERNET_CLIENT"}:
            raise BankingApiError(400, "INVALID_SERVICE_TYPE", "Канал ДБО указан некорректно.")
        if (
            not isinstance(customer_creator_id, int)
            or isinstance(customer_creator_id, bool)
            or not 1 <= customer_creator_id <= 9_223_372_036_854_775_807
        ):
            raise BankingApiError(400, "INVALID_CREATOR_ID", "Идентификатор создателя документа некорректен.")
        key = self._require_uuid(idempotency_key, "X-Idempotency-Key")

        # The profile check also prevents using this adapter with an unknown client.
        await self._get_profile(str(client_number))
        result, response_headers = await self._request(
            f"/api/v1/clients/{client_number}/documents",
            method="POST",
            json_body={
                "docType": doc_type,
                "serviceType": service_type,
                "customerCreatorId": customer_creator_id,
            },
            idempotency_key=key,
            expected_status=201,
            include_headers=True,
        )
        payload = self._require_object(result, "create payment draft")
        document_id = payload.get("id")
        if (
            isinstance(document_id, bool)
            or not isinstance(document_id, (int, str))
            or not re.fullmatch(r"[0-9]{1,20}", str(document_id))
        ):
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                "Банковский сервис создал документ с некорректным идентификатором.",
                retryable=False,
            )
        expected_location = f"/api/v1/clients/{client_number}/documents/{document_id}"
        upstream_location = response_headers.get("location")
        # Do not expose a foreign absolute URL returned by an upstream proxy.
        location = expected_location
        if isinstance(upstream_location, str) and urlsplit(upstream_location).path == expected_location:
            location = expected_location
        return {"id": str(document_id), "location": location}

    async def fill_payment_draft(
        self,
        client_id: str,
        document_id: str,
        *,
        attributes: list[dict[str, Any]],
        is_favorite: bool | None = None,
    ) -> dict[str, Any]:
        """Update a draft's EAV fields and favourite flag; never signs/submits."""
        client_number = self._client_number(client_id)
        if not isinstance(document_id, str) or not re.fullmatch(r"[0-9]{1,20}", document_id):
            raise BankingApiError(400, "INVALID_DOCUMENT_ID", "Идентификатор документа имеет неверный формат.")
        if is_favorite is not None and type(is_favorite) is not bool:
            raise BankingApiError(400, "INVALID_FAVORITE_VALUE", "isFavorite должен быть логическим значением.")

        profile = await self._get_profile(str(client_number))
        owned_accounts = profile["accounts"]
        normalized_attributes = self._validate_document_attributes(
            attributes,
            owned_accounts=owned_accounts,
        )
        body: dict[str, Any] = {"attributes": normalized_attributes}
        if is_favorite is not None:
            body["isFavorite"] = is_favorite

        raw_document = await self._request(
            f"/api/v1/clients/{client_number}/documents/{document_id}",
            method="PATCH",
            json_body=body,
        )
        document = self._require_object(raw_document, "fill payment draft")
        if str(document.get("id")) != document_id:
            raise BankingApiError(
                502,
                "BANKING_INVALID_RESPONSE",
                "Банковский сервис вернул другой документ после редактирования.",
                retryable=False,
            )
        normalized = self._normalize_document(document)
        if "isFavorite" in document:
            if type(document["isFavorite"]) is not bool:
                raise BankingApiError(
                    502,
                    "BANKING_INVALID_RESPONSE",
                    "Банковский сервис вернул некорректный признак избранного.",
                    retryable=False,
                )
            normalized["isFavorite"] = document["isFavorite"]
        return normalized

