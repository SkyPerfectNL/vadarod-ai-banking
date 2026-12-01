"""Composition of deterministic and model-assisted message understanding."""
from __future__ import annotations

import re

from .intent import IntentRecognizer
from .models import AgentInput, AgentIntent, AgentSlots, ParsedMessage
from .slots import SlotExtractor


_NEGATIVE_AMOUNT_PATTERN = re.compile(
    r"(?<![\w/])-\s*(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[,.]\d{1,2})?"
)


class AgentParser:
    """Parse messages and safely combine model interpretation with local rules."""

    def __init__(
        self,
        intent_recognizer: IntentRecognizer | None = None,
        slot_extractor: SlotExtractor | None = None,
    ) -> None:
        self._intent_recognizer = intent_recognizer or IntentRecognizer()
        self._slot_extractor = slot_extractor or SlotExtractor()

    def parse(self, payload: AgentInput) -> ParsedMessage:
        return self.parse_text(payload.message)

    def parse_text(self, message: str) -> ParsedMessage:
        return ParsedMessage(
            intent=self._intent_recognizer.recognize(message),
            slots=self._slot_extractor.extract(message),
        )

    def merge_model_output(self, model_result: ParsedMessage, message: str) -> ParsedMessage:
        """Use model semantics while preserving deterministic financial safeguards."""
        deterministic = self.parse_text(message)
        model_slots = model_result.slots.model_dump()
        rule_slots = deterministic.slots.model_dump()

        merged = {
            field_name: (
                model_slots[field_name]
                if model_slots[field_name] is not None
                else rule_slots[field_name]
            )
            for field_name in model_slots
        }

        # A local, explicit currency+amount match is authoritative. When local
        # parsing sees an ambiguous generic "рубли", it intentionally returns
        # currency=None and that ambiguity must not be overridden by the model.
        if rule_slots["amount"] is not None:
            merged["amount"] = rule_slots["amount"]
            merged["currency"] = rule_slots["currency"]
        elif _NEGATIVE_AMOUNT_PATTERN.search(message):
            # Never let the model reinterpret "-500" as a positive 500.
            merged["amount"] = None
            merged["currency"] = None

        safety_intents = {
            AgentIntent.PAYMENT_SUBMISSION_REQUEST,
            AgentIntent.UNSAFE_BANKING_REQUEST,
        }
        if deterministic.intent in safety_intents:
            # Local safety classifications must not be overridden by an LLM.
            intent = deterministic.intent
        else:
            intent = (
                model_result.intent
                if model_result.intent is not AgentIntent.UNKNOWN
                else deterministic.intent
            )
        return ParsedMessage(
            intent=intent,
            slots=AgentSlots.model_validate(merged),
        )
