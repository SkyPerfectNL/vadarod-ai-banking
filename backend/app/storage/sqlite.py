from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator, Mapping
from uuid import uuid4


_PAYMENT_STATES = {
    "draft",
    "pending_confirmation",
    "rejected",
    "expired",
    "submitted_in_simulation",
    "submission_failed",
    "cancelled",
}
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")
_SENSITIVE_KEY_PARTS = (
    "account",
    "iban",
    "tax_id",
    "authorization",
    "token",
    "api_key",
    "password",
    "secret",
    "signature",
    "otp",
)


class StoreError(Exception):
    """Base class for safe persistence/domain errors."""


class StoreNotFound(StoreError):
    pass


class StoreConflict(StoreError):
    pass


class PaymentExpired(StoreConflict):
    pass


@dataclass(frozen=True)
class PaymentDraft:
    payment_id: str
    session_id: str
    client_id: str
    source_document_id: str | None
    payer_account_id: str
    payer_account_masked: str
    counterparty_id: str
    counterparty_name: str
    counterparty_account_masked: str
    amount: str
    currency: str
    purpose: str
    status: str
    review_fingerprint: str | None
    created_at: str
    expires_at: str
    confirmed_at: str | None
    submitted_at: str | None
    submission_started_at: str | None
    version: int


@dataclass(frozen=True)
class Workflow:
    workflow_id: str
    session_id: str
    intent: str
    collected_slots: dict[str, Any]
    executed_tool_refs: list[str]
    current_step: str | None
    result_refs: list[str]
    status: str
    created_at: str
    updated_at: str


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_utc(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Timestamp must be ISO 8601.") from exc
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _decimal_string(value: str | Decimal) -> str:
    if isinstance(value, float):
        raise ValueError("Money must not be supplied as float.")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Invalid money amount.") from exc
    if not amount.is_finite() or amount <= 0:
        raise ValueError("Money amount must be positive and finite.")
    return format(amount, "f")


def _fingerprint(fields: Mapping[str, str]) -> str:
    canonical = json.dumps(dict(fields), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


_IBAN_VALUE_RE = re.compile(
    r"(?<![A-Z0-9])[A-Z]{2}\s*\d{2}(?:[\s-]?[A-Z0-9]){10,30}(?![A-Z0-9])",
    re.IGNORECASE,
)
_UNP_VALUE_RE = re.compile(r"(?<!\d)\d{9}(?!\d)")
_BEARER_VALUE_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]+=*", re.IGNORECASE)
_JWT_VALUE_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b"
)
_API_KEY_VALUE_RE = re.compile(
    r"\b(?:sk|pk|ghp|gho|github_pat)_[A-Za-z0-9_-]{12,}\b",
    re.IGNORECASE,
)
_SECRET_ASSIGNMENT_RE = re.compile(
    r"\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret)\s*[:=]\s*[^\s,;]+",
    re.IGNORECASE,
)


def _redact_string(value: str) -> str:
    """Scrub sensitive values even when callers put them under neutral keys."""
    # Structured tokens may themselves contain nine-digit runs, so redact
    # credentials before applying the generic UNP pattern.
    value = _IBAN_VALUE_RE.sub("[REDACTED_IBAN]", value)
    value = _BEARER_VALUE_RE.sub("Bearer [REDACTED]", value)
    value = _JWT_VALUE_RE.sub("[REDACTED_JWT]", value)
    value = _API_KEY_VALUE_RE.sub("[REDACTED_TOKEN]", value)
    value = _SECRET_ASSIGNMENT_RE.sub("[REDACTED_SECRET]", value)
    return _UNP_VALUE_RE.sub("[REDACTED_UNP]", value)


def _redact(value: Any) -> Any:
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            normalized_key = str(key).lower()
            if any(part in normalized_key for part in _SENSITIVE_KEY_PARTS):
                result[str(key)] = "[REDACTED]"
            else:
                result[str(key)] = _redact(item)
        return result
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        return _redact_string(value)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return _redact_string(str(value))


class SQLiteStore:
    """Small SQLite persistence layer for sessions, workflows, drafts and audit.

    The store intentionally persists normalized fields only. Raw bank payloads,
    credentials, signatures and unmasked account numbers do not belong here.
    """

    def __init__(self, database: str | Path = "./vadarod.db") -> None:
        self.database = str(database)
        if self.database != ":memory:":
            Path(self.database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            self.database,
            isolation_level=None,
            check_same_thread=False,
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        if self.database != ":memory:":
            self._connection.execute("PRAGMA journal_mode = WAL")
        self._initialize()

    @classmethod
    def from_database_url(cls, database_url: str) -> "SQLiteStore":
        prefix = "sqlite:///"
        if not database_url.startswith(prefix):
            raise ValueError("Only SQLite DATABASE_URL values are supported by this prototype.")
        database = database_url[len(prefix):]
        if not database:
            raise ValueError("SQLite database path is empty.")
        return cls(database)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
            except Exception:
                self._connection.rollback()
                raise
            else:
                self._connection.commit()

    def _initialize(self) -> None:
        with self._lock:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    context_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    intent TEXT NOT NULL,
                    collected_slots_json TEXT NOT NULL DEFAULT '{}',
                    executed_tool_refs_json TEXT NOT NULL DEFAULT '[]',
                    current_step TEXT,
                    result_refs_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS payment_drafts (
                    payment_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    client_id TEXT NOT NULL,
                    source_document_id TEXT,
                    payer_account_id TEXT NOT NULL,
                    payer_account_masked TEXT NOT NULL,
                    counterparty_id TEXT NOT NULL,
                    counterparty_name TEXT NOT NULL,
                    counterparty_account_masked TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    status TEXT NOT NULL,
                    review_fingerprint TEXT,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    confirmed_at TEXT,
                    submitted_at TEXT,
                    submission_started_at TEXT,
                    confirmation_idempotency_key TEXT,
                    version INTEGER NOT NULL DEFAULT 1
                );

                CREATE INDEX IF NOT EXISTS idx_payment_drafts_session
                    ON payment_drafts(session_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_workflows_session
                    ON workflows(session_id, created_at);

                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    session_id TEXT,
                    workflow_id TEXT,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    resource_id TEXT,
                    outcome TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE INDEX IF NOT EXISTS idx_audit_session_time
                    ON audit_events(session_id, timestamp);
                CREATE INDEX IF NOT EXISTS idx_audit_request
                    ON audit_events(request_id);
                """
            )

    def create_session(self, session_id: str, client_id: str) -> dict[str, str]:
        now = utc_now()
        with self._transaction() as connection:
            try:
                connection.execute(
                    """
                    INSERT INTO sessions(session_id, client_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (session_id, client_id, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise StoreConflict("Session already exists.") from exc
        return {"session_id": session_id, "client_id": client_id, "created_at": now}

    def get_session(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if row is None:
            raise StoreNotFound("Session not found.")
        return {
            "session_id": row["session_id"],
            "client_id": row["client_id"],
            "context": json.loads(row["context_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def update_session_context(
        self, session_id: str, context: Mapping[str, Any]
    ) -> None:
        """Persist the serializable AI context owned by this Backend session."""
        encoded = json.dumps(
            dict(context), ensure_ascii=False, separators=(",", ":")
        )
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE sessions
                SET context_json = ?, updated_at = ?
                WHERE session_id = ?
                """,
                (encoded, utc_now(), session_id),
            )
            if cursor.rowcount == 0:
                raise StoreNotFound("Session not found.")

    def create_workflow(
        self,
        *,
        workflow_id: str,
        session_id: str,
        intent: str,
        status: str = "processing",
    ) -> Workflow:
        now = utc_now()
        with self._transaction() as connection:
            if connection.execute(
                "SELECT 1 FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone() is None:
                raise StoreNotFound("Session not found.")
            try:
                connection.execute(
                    """
                    INSERT INTO workflows(workflow_id, session_id, intent, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (workflow_id, session_id, intent, status, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise StoreConflict("Workflow already exists.") from exc
        return self.get_workflow(workflow_id)

    def update_workflow(
        self,
        workflow_id: str,
        *,
        collected_slots: Mapping[str, Any] | None = None,
        executed_tool_refs: list[str] | None = None,
        current_step: str | None = None,
        result_refs: list[str] | None = None,
        status: str | None = None,
    ) -> Workflow:
        allowed_statuses = {
            "processing", "needs_clarification", "awaiting_confirmation",
            "awaiting_recovery_decision", "draft_review_required",
            "completed", "failed", "cancelled",
        }
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM workflows WHERE workflow_id = ?", (workflow_id,)
            ).fetchone()
            if row is None:
                raise StoreNotFound("Workflow not found.")
            next_status = status if status is not None else row["status"]
            if next_status not in allowed_statuses:
                raise ValueError("Invalid workflow status.")
            connection.execute(
                """
                UPDATE workflows
                SET collected_slots_json = ?,
                    executed_tool_refs_json = ?,
                    current_step = ?,
                    result_refs_json = ?,
                    status = ?,
                    updated_at = ?
                WHERE workflow_id = ?
                """,
                (
                    json.dumps(
                        collected_slots if collected_slots is not None else json.loads(row["collected_slots_json"]),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    json.dumps(
                        executed_tool_refs if executed_tool_refs is not None else json.loads(row["executed_tool_refs_json"]),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    current_step if current_step is not None else row["current_step"],
                    json.dumps(
                        result_refs if result_refs is not None else json.loads(row["result_refs_json"]),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    next_status,
                    utc_now(),
                    workflow_id,
                ),
            )
        return self.get_workflow(workflow_id)

    def get_workflow(self, workflow_id: str) -> Workflow:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM workflows WHERE workflow_id = ?", (workflow_id,)
            ).fetchone()
        if row is None:
            raise StoreNotFound("Workflow not found.")
        return Workflow(
            workflow_id=row["workflow_id"],
            session_id=row["session_id"],
            intent=row["intent"],
            collected_slots=json.loads(row["collected_slots_json"]),
            executed_tool_refs=json.loads(row["executed_tool_refs_json"]),
            current_step=row["current_step"],
            result_refs=json.loads(row["result_refs_json"]),
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_payment_draft(
        self,
        *,
        payment_id: str,
        session_id: str,
        client_id: str,
        payer_account_id: str,
        payer_account_masked: str,
        counterparty_id: str,
        counterparty_name: str,
        counterparty_account_masked: str,
        amount: str | Decimal,
        currency: str,
        purpose: str,
        expires_at: str,
        source_document_id: str | None = None,
        request_id: str | None = None,
        actor: str = "backend",
    ) -> PaymentDraft:
        amount_value = _decimal_string(amount)
        if not _CURRENCY_PATTERN.fullmatch(currency):
            raise ValueError("Currency must be a three-letter uppercase code.")
        if not purpose.strip():
            raise ValueError("Payment purpose is required.")
        if not all(
            value.strip()
            for value in (
                payment_id,
                session_id,
                client_id,
                payer_account_id,
                payer_account_masked,
                counterparty_id,
                counterparty_name,
                counterparty_account_masked,
            )
        ):
            raise ValueError("Required payment fields must not be empty.")
        if _parse_utc(expires_at) <= _parse_utc(utc_now()):
            raise ValueError("Payment expiry must be in the future.")

        now = utc_now()
        event_id = f"evt_{uuid4().hex}"
        with self._transaction() as connection:
            session = connection.execute(
                "SELECT client_id FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if session is None:
                raise StoreNotFound("Session not found.")
            if session["client_id"] != client_id:
                raise StoreConflict("Session does not belong to this client.")
            try:
                connection.execute(
                    """
                    INSERT INTO payment_drafts(
                        payment_id, session_id, client_id, source_document_id,
                        payer_account_id, payer_account_masked, counterparty_id,
                        counterparty_name, counterparty_account_masked, amount,
                        currency, purpose, status, created_at, expires_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)
                    """,
                    (
                        payment_id, session_id, client_id, source_document_id,
                        payer_account_id, payer_account_masked, counterparty_id,
                        counterparty_name, counterparty_account_masked, amount_value,
                        currency, purpose.strip(), now, expires_at,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise StoreConflict("Payment draft already exists or session is invalid.") from exc
            self._insert_audit(
                connection,
                event_id=event_id,
                request_id=request_id or "internal",
                session_id=session_id,
                workflow_id=None,
                event_type="PAYMENT_DRAFT_CREATED",
                actor=actor,
                resource_id=payment_id,
                outcome="success",
                metadata={"currency": currency, "amount": amount_value, "version": 1},
                timestamp=now,
            )
        return self.get_payment_draft(payment_id)

    def get_payment_draft(self, payment_id: str) -> PaymentDraft:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM payment_drafts WHERE payment_id = ?", (payment_id,)
            ).fetchone()
        if row is None:
            raise StoreNotFound("Payment draft not found.")
        return PaymentDraft(
            payment_id=row["payment_id"],
            session_id=row["session_id"],
            client_id=row["client_id"],
            source_document_id=row["source_document_id"],
            payer_account_id=row["payer_account_id"],
            payer_account_masked=row["payer_account_masked"],
            counterparty_id=row["counterparty_id"],
            counterparty_name=row["counterparty_name"],
            counterparty_account_masked=row["counterparty_account_masked"],
            amount=row["amount"],
            currency=row["currency"],
            purpose=row["purpose"],
            status=row["status"],
            review_fingerprint=row["review_fingerprint"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            confirmed_at=row["confirmed_at"],
            submitted_at=row["submitted_at"],
            submission_started_at=row["submission_started_at"],
            version=row["version"],
        )

    def _payment_review_fields(self, row: sqlite3.Row) -> dict[str, str]:
        return {
            "payment_id": row["payment_id"],
            "client_id": row["client_id"],
            "payer_account_id": row["payer_account_id"],
            "payer_account_masked": row["payer_account_masked"],
            "counterparty_id": row["counterparty_id"],
            "counterparty_name": row["counterparty_name"],
            "counterparty_account_masked": row["counterparty_account_masked"],
            "amount": row["amount"],
            "currency": row["currency"],
            "purpose": row["purpose"],
            "version": str(row["version"]),
        }

    def mark_pending_confirmation(
        self,
        payment_id: str,
        *,
        request_id: str | None = None,
        actor: str = "backend",
    ) -> PaymentDraft:
        now = utc_now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM payment_drafts WHERE payment_id = ?", (payment_id,)
            ).fetchone()
            if row is None:
                raise StoreNotFound("Payment draft not found.")
            if row["status"] != "draft":
                raise StoreConflict("Only a draft can be sent for user review.")
            if _parse_utc(row["expires_at"]) <= _parse_utc(now):
                connection.execute(
                    "UPDATE payment_drafts SET status = 'expired' WHERE payment_id = ?",
                    (payment_id,),
                )
                self._insert_audit(
                    connection,
                    event_id=f"evt_{uuid4().hex}",
                    request_id=request_id or "internal",
                    session_id=row["session_id"],
                    workflow_id=None,
                    event_type="PAYMENT_EXPIRED",
                    actor=actor,
                    resource_id=payment_id,
                    outcome="expired",
                    metadata={"version": row["version"]},
                    timestamp=now,
                )
                expired = True
            else:
                fingerprint = _fingerprint(self._payment_review_fields(row))
                connection.execute(
                    """
                    UPDATE payment_drafts
                    SET status = 'pending_confirmation', review_fingerprint = ?
                    WHERE payment_id = ?
                    """,
                    (fingerprint, payment_id),
                )
                self._insert_audit(
                    connection,
                    event_id=f"evt_{uuid4().hex}",
                    request_id=request_id or "internal",
                    session_id=row["session_id"],
                    workflow_id=None,
                    event_type="PAYMENT_REVIEW_SHOWN",
                    actor=actor,
                    resource_id=payment_id,
                    outcome="success",
                    metadata={"version": row["version"], "review_fingerprint": fingerprint},
                    timestamp=now,
                )
                expired = False
        if expired:
            raise PaymentExpired("Payment draft has expired.")
        return self.get_payment_draft(payment_id)

    def update_payment_draft(
        self,
        payment_id: str,
        *,
        request_id: str | None = None,
        actor: str = "backend",
        **changes: str,
    ) -> PaymentDraft:
        allowed = {
            "payer_account_id",
            "payer_account_masked",
            "counterparty_id",
            "counterparty_name",
            "counterparty_account_masked",
            "amount",
            "currency",
            "purpose",
            "expires_at",
        }
        if not changes or set(changes) - allowed:
            raise ValueError("Unsupported or empty payment draft update.")
        normalized = dict(changes)
        if "amount" in normalized:
            normalized["amount"] = _decimal_string(normalized["amount"])
        if "currency" in normalized and not _CURRENCY_PATTERN.fullmatch(normalized["currency"]):
            raise ValueError("Currency must be a three-letter uppercase code.")
        if "purpose" in normalized:
            normalized["purpose"] = normalized["purpose"].strip()
            if not normalized["purpose"]:
                raise ValueError("Payment purpose is required.")
        if "expires_at" in normalized and _parse_utc(normalized["expires_at"]) <= _parse_utc(utc_now()):
            raise ValueError("Payment expiry must be in the future.")
        now = utc_now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM payment_drafts WHERE payment_id = ?", (payment_id,)
            ).fetchone()
            if row is None:
                raise StoreNotFound("Payment draft not found.")
            if row["status"] not in {"draft", "pending_confirmation"}:
                raise StoreConflict("This payment draft can no longer be changed.")
            if row["submission_started_at"] is not None:
                raise StoreConflict("A payment submission attempt has already started.")
            for field in {
                "payer_account_id",
                "payer_account_masked",
                "counterparty_id",
                "counterparty_name",
                "counterparty_account_masked",
            }:
                if field in normalized and not normalized[field].strip():
                    raise ValueError(f"{field} must not be empty.")
            assignments = [f"{name} = ?" for name in normalized]
            values = list(normalized.values())
            assignments.extend(
                ["status = 'draft'", "review_fingerprint = NULL", "version = version + 1"]
            )
            values.append(payment_id)
            connection.execute(
                f"UPDATE payment_drafts SET {', '.join(assignments)} WHERE payment_id = ?",
                values,
            )
            self._insert_audit(
                connection,
                event_id=f"evt_{uuid4().hex}",
                request_id=request_id or "internal",
                session_id=row["session_id"],
                workflow_id=None,
                event_type="PAYMENT_DRAFT_UPDATED",
                actor=actor,
                resource_id=payment_id,
                outcome="success",
                metadata={"changed_fields": sorted(normalized), "new_version": row["version"] + 1},
                timestamp=now,
            )
        return self.get_payment_draft(payment_id)

    def reject_payment(
        self,
        payment_id: str,
        *,
        request_id: str | None = None,
        actor: str = "user",
        reason: str = "user_rejected",
    ) -> PaymentDraft:
        now = utc_now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM payment_drafts WHERE payment_id = ?", (payment_id,)
            ).fetchone()
            if row is None:
                raise StoreNotFound("Payment draft not found.")
            if row["status"] not in {"draft", "pending_confirmation"}:
                raise StoreConflict("Payment draft is not rejectable in its current state.")
            if row["submission_started_at"] is not None:
                raise StoreConflict("A payment submission attempt has already started.")
            if _parse_utc(row["expires_at"]) <= _parse_utc(now):
                connection.execute(
                    "UPDATE payment_drafts SET status = 'expired' WHERE payment_id = ?",
                    (payment_id,),
                )
                event_type = "PAYMENT_EXPIRED"
                outcome = "expired"
            else:
                connection.execute(
                    "UPDATE payment_drafts SET status = 'rejected' WHERE payment_id = ?",
                    (payment_id,),
                )
                event_type = "PAYMENT_REJECTED"
                outcome = "rejected"
            self._insert_audit(
                connection,
                event_id=f"evt_{uuid4().hex}",
                request_id=request_id or "internal",
                session_id=row["session_id"],
                workflow_id=None,
                event_type=event_type,
                actor=actor,
                resource_id=payment_id,
                outcome=outcome,
                metadata={
                    "version": row["version"],
                    "reason": reason if reason in {"user_rejected", "user_cancelled"} else "other",
                },
                timestamp=now,
            )
        return self.get_payment_draft(payment_id)

    def claim_payment_submission(
        self,
        payment_id: str,
        *,
        review_fingerprint: str,
        idempotency_key: str,
        request_id: str,
        actor: str = "user",
    ) -> PaymentDraft:
        """Atomically consume the single confirmation opportunity.

        This records the attempt before any upstream call. If the process crashes
        after this point, a later request is blocked and must be reconciled rather
        than blindly replayed.
        """
        now = utc_now()
        expired = False
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM payment_drafts WHERE payment_id = ?", (payment_id,)
            ).fetchone()
            if row is None:
                raise StoreNotFound("Payment draft not found.")
            if row["status"] == "submitted_in_simulation":
                return self.get_payment_draft(payment_id)
            if row["status"] != "pending_confirmation":
                raise StoreConflict("Payment is not awaiting confirmation.")
            if not row["review_fingerprint"] or not hmac.compare_digest(
                row["review_fingerprint"], review_fingerprint
            ):
                raise StoreConflict("Payment review fingerprint does not match.")
            if _parse_utc(row["expires_at"]) <= _parse_utc(now):
                connection.execute(
                    "UPDATE payment_drafts SET status = 'expired' WHERE payment_id = ?",
                    (payment_id,),
                )
                self._insert_audit(
                    connection,
                    event_id=f"evt_{uuid4().hex}",
                    request_id=request_id,
                    session_id=row["session_id"],
                    workflow_id=None,
                    event_type="PAYMENT_EXPIRED",
                    actor=actor,
                    resource_id=payment_id,
                    outcome="expired",
                    metadata={"version": row["version"]},
                    timestamp=now,
                )
                expired = True
            elif row["submission_started_at"] is not None:
                raise StoreConflict("A submission attempt has already started.")
            else:
                connection.execute(
                    """
                    UPDATE payment_drafts
                    SET submission_started_at = ?, confirmation_idempotency_key = ?
                    WHERE payment_id = ?
                    """,
                    (now, idempotency_key, payment_id),
                )
                self._insert_audit(
                    connection,
                    event_id=f"evt_{uuid4().hex}",
                    request_id=request_id,
                    session_id=row["session_id"],
                    workflow_id=None,
                    event_type="PAYMENT_CONFIRMATION_RECEIVED",
                    actor=actor,
                    resource_id=payment_id,
                    outcome="accepted_for_processing",
                    metadata={"version": row["version"], "idempotency_key": idempotency_key},
                    timestamp=now,
                )
        if expired:
            raise PaymentExpired("Payment draft has expired.")
        return self.get_payment_draft(payment_id)

    def mark_submission_succeeded(
        self,
        payment_id: str,
        *,
        request_id: str,
        upstream_status: str,
        actor: str = "backend",
    ) -> PaymentDraft:
        now = utc_now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM payment_drafts WHERE payment_id = ?", (payment_id,)
            ).fetchone()
            if row is None:
                raise StoreNotFound("Payment draft not found.")
            if row["status"] != "pending_confirmation" or row["submission_started_at"] is None:
                raise StoreConflict("No active submission attempt exists.")
            connection.execute(
                """
                UPDATE payment_drafts
                SET status = 'submitted_in_simulation', confirmed_at = ?, submitted_at = ?
                WHERE payment_id = ?
                """,
                (now, now, payment_id),
            )
            self._insert_audit(
                connection,
                event_id=f"evt_{uuid4().hex}",
                request_id=request_id,
                session_id=row["session_id"],
                workflow_id=None,
                event_type="PAYMENT_SUBMISSION_SUCCEEDED",
                actor=actor,
                resource_id=payment_id,
                outcome="success",
                metadata={"upstream_status": upstream_status, "version": row["version"]},
                timestamp=now,
            )
        return self.get_payment_draft(payment_id)

    def mark_submission_failed(
        self,
        payment_id: str,
        *,
        request_id: str,
        safe_error_code: str,
        actor: str = "backend",
    ) -> PaymentDraft:
        now = utc_now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM payment_drafts WHERE payment_id = ?", (payment_id,)
            ).fetchone()
            if row is None:
                raise StoreNotFound("Payment draft not found.")
            if row["status"] != "pending_confirmation" or row["submission_started_at"] is None:
                raise StoreConflict("No active submission attempt exists.")
            connection.execute(
                "UPDATE payment_drafts SET status = 'submission_failed' WHERE payment_id = ?",
                (payment_id,),
            )
            self._insert_audit(
                connection,
                event_id=f"evt_{uuid4().hex}",
                request_id=request_id,
                session_id=row["session_id"],
                workflow_id=None,
                event_type="PAYMENT_SUBMISSION_FAILED",
                actor=actor,
                resource_id=payment_id,
                outcome="failed",
                metadata={"error_code": safe_error_code, "version": row["version"]},
                timestamp=now,
            )
        return self.get_payment_draft(payment_id)

    def append_audit_event(
        self,
        *,
        request_id: str,
        event_type: str,
        actor: str,
        outcome: str,
        session_id: str | None = None,
        workflow_id: str | None = None,
        resource_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        event_id: str | None = None,
    ) -> dict[str, Any]:
        timestamp = utc_now()
        identifier = event_id or f"evt_{uuid4().hex}"
        with self._transaction() as connection:
            self._insert_audit(
                connection,
                event_id=identifier,
                request_id=request_id,
                session_id=session_id,
                workflow_id=workflow_id,
                event_type=event_type,
                actor=actor,
                resource_id=resource_id,
                outcome=outcome,
                metadata=metadata or {},
                timestamp=timestamp,
            )
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM audit_events WHERE event_id = ?", (identifier,)
            ).fetchone()
        return self._audit_from_row(row)

    def list_audit_events(
        self,
        *,
        session_id: str | None = None,
        client_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if not 1 <= limit <= 500:
            raise ValueError("Audit limit must be between 1 and 500.")
        if client_id is not None:
            clauses = ["s.client_id = ?"]
            values: list[Any] = [client_id]
            if session_id is not None:
                clauses.append("a.session_id = ?")
                values.append(session_id)
            values.append(limit)
            query = (
                "SELECT a.* FROM audit_events a "
                "JOIN sessions s ON s.session_id = a.session_id "
                f"WHERE {' AND '.join(clauses)} "
                "ORDER BY a.timestamp DESC LIMIT ?"
            )
        elif session_id is not None:
            query = "SELECT * FROM audit_events WHERE session_id = ? ORDER BY timestamp DESC LIMIT ?"
            values = [session_id, limit]
        else:
            query = "SELECT * FROM audit_events ORDER BY timestamp DESC LIMIT ?"
            values = [limit]
        with self._lock:
            rows = self._connection.execute(query, values).fetchall()
        return [self._audit_from_row(row) for row in rows]

    def _insert_audit(
        self,
        connection: sqlite3.Connection,
        *,
        event_id: str,
        request_id: str,
        session_id: str | None,
        workflow_id: str | None,
        event_type: str,
        actor: str,
        resource_id: str | None,
        outcome: str,
        metadata: Mapping[str, Any],
        timestamp: str,
    ) -> None:
        safe_metadata = _redact(metadata)
        connection.execute(
            """
            INSERT INTO audit_events(
                event_id, timestamp, request_id, session_id, workflow_id,
                event_type, actor, resource_id, outcome, metadata_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id, timestamp, request_id, session_id, workflow_id,
                event_type, actor, resource_id, outcome,
                json.dumps(safe_metadata, ensure_ascii=False, separators=(",", ":")),
            ),
        )

    @staticmethod
    def _audit_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "event_id": row["event_id"],
            "timestamp": row["timestamp"],
            "request_id": row["request_id"],
            "session_id": row["session_id"],
            "workflow_id": row["workflow_id"],
            "event_type": row["event_type"],
            "actor": row["actor"],
            "resource_id": row["resource_id"],
            "outcome": row["outcome"],
            "metadata": json.loads(row["metadata_json"]),
        }
