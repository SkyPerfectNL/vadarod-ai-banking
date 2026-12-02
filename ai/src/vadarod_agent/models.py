"""Typed contracts shared by the AI agent and its host backend.

These are internal v0.1 contracts. Tool argument/result payloads must be aligned
with the Backend Engineer before connecting the organiser's Mock API.
"""
from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    """Base model that rejects unknown fields at module boundaries."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
    )


class AgentIntent(str, Enum):
    SEARCH_TRANSACTION = "search_transaction"
    PREPARE_REPEAT_PAYMENT = "prepare_repeat_payment"
    PREPARE_NEW_PAYMENT = "prepare_new_payment"
    FINANCIAL_FORECAST = "financial_forecast"
    WHAT_IF_SIMULATION = "what_if_simulation"
    EXPLAIN_LAST_ACTION = "explain_last_action"
    PAYMENT_SUBMISSION_REQUEST = "payment_submission_request"
    UNSAFE_BANKING_REQUEST = "unsafe_banking_request"
    UNKNOWN = "unknown"


class AgentStatus(str, Enum):
    PROCESSING = "processing"
    NEEDS_CLARIFICATION = "needs_clarification"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    AWAITING_RECOVERY_DECISION = "awaiting_recovery_decision"
    DRAFT_REVIEW_REQUIRED = "draft_review_required"
    COMPLETED = "completed"
    FAILED = "failed"


class ToolName(str, Enum):
    """Allow-list of internal tools available to the orchestrator.

    Payment confirmation, signing and submission are intentionally absent.
    """

    GET_CLIENT_PROFILE = "get_client_profile"
    LIST_ACCOUNTS = "list_accounts"
    GET_ACCOUNT_BALANCE = "get_account_balance"
    SEARCH_COUNTERPARTIES = "search_counterparties"
    SEARCH_DOCUMENTS = "search_documents"
    GET_DOCUMENT = "get_document"
    CREATE_PAYMENT_DRAFT = "create_payment_draft"
    FILL_PAYMENT_DRAFT = "fill_payment_draft"
    GET_DOCUMENT_STATUS = "get_document_status"
    SIMULATE_WHAT_IF = "simulate_what_if"


class AgentSlots(StrictModel):
    """Candidate values explicitly extracted from a user message."""

    counterparty: str | None = Field(default=None, min_length=1, max_length=160)
    exclude_counterparty: str | None = Field(default=None, min_length=1, max_length=160)
    amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    period: str | None = Field(default=None, min_length=1, max_length=120)
    account: str | None = Field(default=None, min_length=1, max_length=160)
    purpose: str | None = Field(default=None, min_length=1, max_length=240)
    latest_only: bool | None = None
    reserve_amount: Decimal | None = Field(default=None, ge=Decimal("0"), max_digits=16, decimal_places=2)
    reserve_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    reserve_amount_invalid: bool | None = None
    amount_ambiguous: bool | None = None
    no_additional_expense: bool | None = None


class AgentContext(StrictModel):
    """Small serializable context snapshot; persistence belongs to Backend."""

    active_intent: AgentIntent | None = None
    collected_slots: AgentSlots = Field(default_factory=AgentSlots)
    pending_question: str | None = Field(default=None, max_length=500)
    pending_field: Literal[
        "counterparty",
        "exclude_counterparty",
        "amount",
        "currency",
        "period",
        "account",
        "purpose",
    ] | None = None
    workflow_id: str | None = Field(default=None, max_length=128)
    forecast_account_reference: str | None = Field(default=None, max_length=64)
    forecast_balance: str | None = Field(default=None, max_length=32)
    forecast_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    pending_tool_call_id: str | None = Field(default=None, max_length=128)
    pending_tool_name: ToolName | None = None
    payment_confirmation_pending: bool = False
    payment_retry_pending: bool = False
    payment_attempt_id: str | None = Field(default=None, max_length=128)


class AgentInput(StrictModel):
    """Input passed from the FastAPI host to the AI package."""

    session_id: str = Field(min_length=1, max_length=128)
    client_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=4000)
    request_id: str | None = Field(default=None, max_length=128)
    context: AgentContext | None = None

    @field_validator("message")
    @classmethod
    def message_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must contain non-whitespace characters")
        return value


class ParsedMessage(StrictModel):
    """Deterministic output of intent recognition and slot extraction."""

    intent: AgentIntent
    slots: AgentSlots


class ToolCall(StrictModel):
    """A request for one allow-listed Backend tool."""

    tool_call_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1)
    tool_name: ToolName
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolError(StrictModel):
    code: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=500)
    retryable: bool = False


class ToolResult(StrictModel):
    """Normalized result returned by Backend after tool execution."""

    tool_call_id: str = Field(min_length=1)
    tool_name: ToolName
    success: bool
    data: dict[str, Any] | None = None
    source_ids: list[str] = Field(default_factory=list)
    error: ToolError | None = None

    @model_validator(mode="after")
    def validate_result_state(self) -> "ToolResult":
        if self.success and self.error is not None:
            raise ValueError("successful tool result cannot contain an error")
        if not self.success and self.error is None:
            raise ValueError("failed tool result must contain an error")
        return self


class AgentAction(StrictModel):
    """An action proposed by the orchestrator for the host application."""

    action_type: Literal["ask_clarification", "call_tool", "respond"]
    question: str | None = Field(default=None, max_length=500)
    tool_call: ToolCall | None = None
    message: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_action_payload(self) -> "AgentAction":
        if self.action_type == "ask_clarification":
            if not self.question:
                raise ValueError("ask_clarification action requires a question")
            if self.tool_call is not None or self.message is not None:
                raise ValueError("clarification action can contain only a question")
        elif self.action_type == "call_tool":
            if self.tool_call is None:
                raise ValueError("call_tool action requires a tool_call")
            if self.question is not None or self.message is not None:
                raise ValueError("tool action can contain only a tool_call")
        elif self.action_type == "respond":
            if not self.message:
                raise ValueError("respond action requires a message")
            if self.question is not None or self.tool_call is not None:
                raise ValueError("respond action can contain only a message")
        return self


class AgentResponse(StrictModel):
    """Response contract exposed by the AI package to the Backend."""

    session_id: str = Field(min_length=1, max_length=128)
    message_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1)
    status: AgentStatus
    assistant_message: str = Field(min_length=1, max_length=4000)
    intent: AgentIntent | None = None
    slots: AgentSlots = Field(default_factory=AgentSlots)
    required_fields: list[str] = Field(default_factory=list)
    actions: list[AgentAction] = Field(default_factory=list)
    data: dict[str, Any] | None = None
    source_ids: list[str] = Field(default_factory=list)
    workflow_id: str | None = None
    request_id: str | None = None
