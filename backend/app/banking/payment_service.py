"""Backend-owned payment draft preparation; it never signs or submits payments."""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.banking.http_adapter import BankingApiError
from app.storage.sqlite import (
    PaymentDraft,
    SQLiteStore,
    StoreConflict,
    StoreNotFound,
)


_IBAN_RE = re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{24}$")
_UNP_RE = re.compile(r"^[0-9]{9}$")
_BIC_RE = re.compile(r"^[A-Z0-9]{8}(?:[A-Z0-9]{3})?$")
_CURRENCIES = {"BYN": "933", "USD": "840", "EUR": "978", "RUB": "643"}


class PaymentDraftPreparationService:
    """Resolve private bank details, create/fill a draft, then persist a review copy.

    Full account and tax identifiers are used only in the adapter request. SQLite,
    tool results and audit metadata receive masked values only.
    """

    def __init__(self, banking_adapter: Any, store: SQLiteStore) -> None:
        self._banking = banking_adapter
        self._store = store

    @staticmethod
    def _settings() -> dict[str, Any]:
        required = (
            "BANKING_CUSTOMER_CREATOR_ID",
            "BANKING_SERVICE_TYPE",
            "BANKING_PAYMENT_TYPE",
            "BANKING_PAYMENT_URGENCY",
            "BANKING_CHARGES_TYPE",
            "BANKING_COUNTERPARTY_BANK_COUNTRY_CODE",
        )
        values = {key: os.getenv(key, "").strip() for key in required}
        if any(not value for value in values.values()):
            raise BankingApiError(
                503,
                "BANKING_PAYMENT_CONFIG_MISSING",
                "Не заданы серверные настройки создания платёжного черновика; запрос не отправлялся.",
            )
        try:
            creator_id = int(values["BANKING_CUSTOMER_CREATOR_ID"])
        except ValueError as exc:
            raise BankingApiError(
                503, "BANKING_PAYMENT_CONFIG_INVALID",
                "Серверные настройки создания платёжного черновика некорректны.",
            ) from exc
        if not 1 <= creator_id <= 9_223_372_036_854_775_807:
            raise BankingApiError(503, "BANKING_PAYMENT_CONFIG_INVALID", "Серверные настройки создания платёжного черновика некорректны.")
        if values["BANKING_SERVICE_TYPE"] not in {"MOBILE_CLIENT", "INTERNET_CLIENT"}:
            raise BankingApiError(503, "BANKING_PAYMENT_CONFIG_INVALID", "Серверные настройки создания платёжного черновика некорректны.")
        for key in ("BANKING_PAYMENT_TYPE", "BANKING_PAYMENT_URGENCY", "BANKING_CHARGES_TYPE"):
            if not re.fullmatch(r"[0-9]{1,4}", values[key]):
                raise BankingApiError(503, "BANKING_PAYMENT_CONFIG_INVALID", "Серверные настройки создания платёжного черновика некорректны.")
        if not re.fullmatch(r"[0-9]{3}", values["BANKING_COUNTERPARTY_BANK_COUNTRY_CODE"]):
            raise BankingApiError(503, "BANKING_PAYMENT_CONFIG_INVALID", "Серверные настройки создания платёжного черновика некорректны.")
        try:
            ttl_minutes = int(os.getenv("BANKING_PAYMENT_DRAFT_TTL_MINUTES", "15"))
        except ValueError as exc:
            raise BankingApiError(503, "BANKING_PAYMENT_CONFIG_INVALID", "Серверные настройки срока действия черновика некорректны.") from exc
        if not 1 <= ttl_minutes <= 60:
            raise BankingApiError(503, "BANKING_PAYMENT_CONFIG_INVALID", "Срок действия черновика должен быть от 1 до 60 минут.")
        return {
            "creator_id": creator_id,
            "service_type": values["BANKING_SERVICE_TYPE"],
            "payment_type": values["BANKING_PAYMENT_TYPE"],
            "urgency": values["BANKING_PAYMENT_URGENCY"],
            "charges_type": values["BANKING_CHARGES_TYPE"],
            "country_code": values["BANKING_COUNTERPARTY_BANK_COUNTRY_CODE"],
            "ttl_minutes": ttl_minutes,
        }

    @staticmethod
    def _validate_input(payment: Any) -> dict[str, str]:
        required = {"account_id", "counterparty", "amount", "currency", "purpose"}
        if not isinstance(payment, dict) or set(payment) != required:
            raise BankingApiError(
                400,
                "INVALID_PAYMENT_DRAFT",
                "Для черновика нужны счёт списания, контрагент, сумма, валюта и назначение.",
            )
        account = payment["account_id"]
        counterparty = payment["counterparty"]
        purpose = payment["purpose"]
        currency = payment["currency"]
        raw_amount = payment["amount"]
        if not isinstance(account, str) or not account.strip() or len(account.strip()) > 64:
            raise BankingApiError(400, "INVALID_PAYER_ACCOUNT", "Укажите счёт списания или его последние четыре цифры.")
        if not isinstance(counterparty, str) or not counterparty.strip() or len(counterparty.strip()) > 160:
            raise BankingApiError(400, "INVALID_COUNTERPARTY", "Укажите точное название контрагента.")
        if not isinstance(purpose, str) or not purpose.strip() or len(purpose.strip()) > 240:
            raise BankingApiError(400, "INVALID_PAYMENT_PURPOSE", "Назначение платежа должно содержать от 1 до 240 символов.")
        if not isinstance(currency, str) or currency.strip().upper() not in _CURRENCIES:
            raise BankingApiError(422, "UNSUPPORTED_CURRENCY", "Поддерживается BYN, USD, EUR или RUB.")
        if isinstance(raw_amount, (float, bool)):
            raise BankingApiError(422, "INVALID_AMOUNT", "Сумма должна передаваться десятичной строкой.")
        try:
            amount = Decimal(str(raw_amount))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise BankingApiError(422, "INVALID_AMOUNT", "Сумма платежа некорректна.") from exc
        if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
            raise BankingApiError(422, "INVALID_AMOUNT", "Сумма должна быть положительной и содержать не более двух знаков после запятой.")
        try:
            amount_text = format(amount.quantize(Decimal("0.01")), ".2f")
        except (InvalidOperation, OverflowError, ValueError) as exc:
            raise BankingApiError(
                422,
                "INVALID_AMOUNT",
                "Сумма платежа не поддерживается банковским форматом.",
            ) from exc
        return {
            "account_id": account.strip().upper(),
            "counterparty": counterparty.strip(),
            "amount": amount_text,
            "currency": currency.strip().upper(),
            "purpose": purpose.strip(),
        }

    async def prepare(
        self,
        *,
        client_id: str,
        session_id: str,
        request_id: str,
        tool_call_id: str,
        validated_payment: Any,
    ) -> dict[str, Any]:
        if not session_id or not request_id or not tool_call_id:
            raise BankingApiError(400, "PAYMENT_CONTEXT_REQUIRED", "Не удалось связать платёж с активной сессией.")
        payment = self._validate_input(validated_payment)
        settings = self._settings()
        resolver = getattr(self._banking, "resolve_payment_details", None)
        if not callable(resolver):
            raise BankingApiError(
                503,
                "BANKING_PAYMENT_PREPARATION_UNAVAILABLE",
                "Создание платежей недоступно для текущего банковского адаптера.",
            )

        # This method returns private details only to Backend code. They are never
        # placed in a ToolResult, session context, SQLite row or audit metadata.
        resolved = await resolver(
            client_id,
            payer_account_reference=payment["account_id"],
            counterparty_name=payment["counterparty"],
        )
        payer_account = resolved.get("payer_account") if isinstance(resolved, dict) else None
        payer_masked = resolved.get("payer_account_masked") if isinstance(resolved, dict) else None
        counterparty = resolved.get("counterparty") if isinstance(resolved, dict) else None
        if (
            not isinstance(payer_account, str)
            or not _IBAN_RE.fullmatch(payer_account)
            or not isinstance(payer_masked, str)
            or not re.fullmatch(r"[A-Z]{2}\*\*\.\.\.[0-9]{4}", payer_masked)
            or not isinstance(counterparty, dict)
        ):
            raise BankingApiError(502, "BANKING_INVALID_RESPONSE", "Не удалось проверить платёжные реквизиты из банковского справочника.")
        cp_id = counterparty.get("counterparty_id")
        cp_name = counterparty.get("name")
        cp_unp = counterparty.get("unp")
        cp_account = counterparty.get("account")
        cp_masked = counterparty.get("account_masked")
        cp_bank = counterparty.get("bank")
        cp_bic = counterparty.get("bic")
        if (
            not isinstance(cp_id, str)
            or not cp_id.strip()
            or not isinstance(cp_name, str)
            or cp_name.strip().casefold() != payment["counterparty"].casefold()
            or not isinstance(cp_unp, str)
            or not _UNP_RE.fullmatch(cp_unp)
            or not isinstance(cp_account, str)
            or not _IBAN_RE.fullmatch(cp_account)
            or not isinstance(cp_masked, str)
            or not re.fullmatch(r"[A-Z]{2}\*\*\.\.\.[0-9]{4}", cp_masked)
            or not isinstance(cp_bank, str)
            or not cp_bank.strip()
            or not isinstance(cp_bic, str)
            or not _BIC_RE.fullmatch(cp_bic)
        ):
            raise BankingApiError(502, "BANKING_INVALID_RESPONSE", "Банковский справочник вернул неполные реквизиты контрагента.")

        now = datetime.now(timezone.utc)
        idem_key = str(uuid5(NAMESPACE_URL, f"vadarod-payment:{client_id}:{session_id}:{tool_call_id}"))
        try:
            created = await self._banking.create_payment_draft(
                client_id,
                doc_type="PAYDOCBY",
                service_type=settings["service_type"],
                customer_creator_id=settings["creator_id"],
                idempotency_key=idem_key,
            )
            document_id = created.get("id") if isinstance(created, dict) else None
            if not isinstance(document_id, str) or not re.fullmatch(r"[0-9]{1,20}", document_id):
                # The POST may have committed even if its response was malformed.
                # Recovery must replay the same idempotency key, never start a fresh payment.
                raise BankingApiError(
                    502,
                    "PAYMENT_DRAFT_CREATE_UNCONFIRMED",
                    "Банк не подтвердил результат создания черновика. Повторите восстановление с тем же запросом.",
                    retryable=True,
                )

            attributes = [
                {"enumName": "PAYMENT_TYPE", "value": settings["payment_type"]},
                {"enumName": "PAYMENT_URGENCY", "value": settings["urgency"]},
                {"enumName": "CHARGES_TYPE", "value": settings["charges_type"]},
                {"enumName": "COMMON_COLUMNS_DOC_DATE", "value": now.strftime("%d.%m.%Y")},
                {"enumName": "COMMON_COLUMNS_DOC_NUMBER", "value": now.strftime("%Y%m%d%H%M%S")},
                {"enumName": "COMMON_COLUMNS_CUSTOMER_ACCOUNT", "value": payer_account},
                {"enumName": "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE", "value": _CURRENCIES[payment["currency"]]},
                {"enumName": "COMMON_COLUMNS_AMOUNT", "value": payment["amount"]},
                {"enumName": "PAYMENT_PURPOSE", "value": payment["purpose"]},
                {"enumName": "COMMON_COLUMNS_CONTRAGENT", "value": cp_name},
                {"enumName": "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER", "value": cp_unp},
                {"enumName": "COMMON_COLUMNS_CONTRAGENT_ACCOUNT", "value": cp_account},
                {"enumName": "CONTRAGENT_BANK_NAME", "value": cp_bank},
                {"enumName": "COMMON_COLUMNS_CONTRAGENT_BANK_BIC", "value": cp_bic},
                {"enumName": "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE", "value": settings["country_code"]},
            ]
            filled = await self._banking.fill_payment_draft(
                client_id,
                document_id,
                attributes=attributes,
            )
            # Do not mark the payment reviewable unless the upstream PATCH
            # response confirms that it updated the exact document we created.
            filled_document_id = filled.get("id") if isinstance(filled, dict) else None
            if str(filled_document_id) != document_id:
                raise BankingApiError(
                    502,
                    "PAYMENT_DRAFT_FILL_UNCONFIRMED",
                    "Банк не подтвердил заполнение черновика. Повторите восстановление с тем же запросом.",
                    retryable=True,
                )
        except BankingApiError as exc:
            document_id = locals().get("document_id")
            phase = "fill" if document_id else "create"
            safe_error = exc
            if document_id and not exc.retryable:
                # The create succeeded; a failed/invalid PATCH response is
                # ambiguous about the document state. Retrying with the same
                # stable tool-call id is the only safe recovery path.
                safe_error = BankingApiError(
                    502,
                    "PAYMENT_DRAFT_FILL_UNCONFIRMED",
                    "Банк не подтвердил заполнение черновика. Повторите восстановление с тем же запросом.",
                    retryable=True,
                )
            self._store.append_audit_event(
                request_id=request_id,
                session_id=session_id,
                event_type="PAYMENT_DRAFT_UPSTREAM_FAILED",
                actor="backend",
                outcome="failed_or_ambiguous",
                resource_id=document_id,
                metadata={
                    "error_code": safe_error.code,
                    "phase": phase,
                },
            )
            # Never retry POST with a new key: after a timeout the bank may
            # already have created a document. Recovery uses the same key.
            if safe_error is not exc:
                raise safe_error from exc
            raise
        except Exception as exc:
            self._store.append_audit_event(
                request_id=request_id,
                session_id=session_id,
                event_type="PAYMENT_DRAFT_UPSTREAM_FAILED",
                actor="backend",
                outcome="failed_or_ambiguous",
                resource_id=locals().get("document_id"),
                metadata={
                    "error_code": "UNEXPECTED_UPSTREAM_FAILURE",
                    "phase": "fill" if locals().get("document_id") else "create",
                },
            )
            raise BankingApiError(
                502,
                "PAYMENT_DRAFT_UPSTREAM_UNCONFIRMED",
                "Банк не подтвердил результат подготовки черновика. Повторите восстановление с тем же запросом.",
                retryable=True,
            ) from exc

        expires_at = (now + timedelta(minutes=settings["ttl_minutes"])).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        try:
            try:
                self._store.create_payment_draft(
                    payment_id=document_id,
                    session_id=session_id,
                    client_id=client_id,
                    # The legacy field is intentionally populated with the masked value.
                    # Full IBANs must not be persisted in SQLite.
                    payer_account_id=payer_masked,
                    payer_account_masked=payer_masked,
                    counterparty_id=cp_id,
                    counterparty_name=cp_name,
                    counterparty_account_masked=cp_masked,
                    amount=payment["amount"],
                    currency=payment["currency"],
                    purpose=payment["purpose"],
                    expires_at=expires_at,
                    request_id=request_id,
                    actor="backend",
                )
            except StoreConflict:
                # An upstream idempotent replay may return the same document id. Reuse
                # the matching local draft, but never attach it to another session.
                try:
                    existing = self._store.get_payment_draft(document_id)
                except StoreNotFound as exc:
                    raise BankingApiError(
                        409,
                        "PAYMENT_DRAFT_CONFLICT",
                        "Банковский черновик существует, но локальная запись не найдена.",
                    ) from exc
                if (
                    existing.session_id != session_id
                    or existing.client_id != client_id
                    or existing.amount != payment["amount"]
                    or existing.currency != payment["currency"]
                    or existing.purpose != payment["purpose"]
                    or existing.payer_account_masked != payer_masked
                    or existing.counterparty_id != cp_id
                ):
                    raise BankingApiError(409, "PAYMENT_DRAFT_CONFLICT", "Черновик уже существует с другими реквизитами.")
            draft = self._store.get_payment_draft(document_id)
            if draft.status == "draft":
                draft = self._store.mark_pending_confirmation(
                    document_id,
                    request_id=request_id,
                    actor="backend",
                )
            elif draft.status != "pending_confirmation":
                raise BankingApiError(409, "PAYMENT_DRAFT_STATE_CONFLICT", "Черновик уже нельзя отправить на проверку.")
        except BankingApiError:
            raise
        except Exception as exc:
            try:
                self._store.append_audit_event(
                    request_id=request_id,
                    session_id=session_id,
                    event_type="PAYMENT_DRAFT_LOCAL_PERSIST_FAILED",
                    actor="backend",
                    outcome="failed",
                    resource_id=document_id,
                    metadata={"error_code": "LOCAL_PERSISTENCE_FAILURE"},
                )
            except Exception:
                # Do not mask the safe API error if SQLite is itself unavailable.
                pass
            raise BankingApiError(
                503,
                "PAYMENT_DRAFT_LOCAL_PERSIST_FAILED",
                "Банковский черновик подготовлен, но Backend не смог сохранить его для проверки. Повторите восстановление с тем же запросом; новый документ создаваться не должен.",
                retryable=True,
            ) from exc

        return self._to_safe_payload(draft)

    @staticmethod
    def _to_safe_payload(draft: PaymentDraft) -> dict[str, Any]:
        return {
            "id": draft.payment_id,
            "payment_status": draft.status,
            "amount": draft.amount,
            "currency": draft.currency,
            "counterparty_name": draft.counterparty_name,
            "counterparty_account_masked": draft.counterparty_account_masked,
            "payer_account_masked": draft.payer_account_masked,
            "purpose": draft.purpose,
            "review_fingerprint": draft.review_fingerprint,
            "expires_at": draft.expires_at,
            "version": draft.version,
            "submitted": False,
        }
