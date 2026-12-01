"""Composition of deterministic and model-assisted message understanding."""
from __future__ import annotations

from .intent import IntentRecognizer
from .models import AgentInput, AgentIntent, AgentSlots, ParsedMessage
from .slots import SlotExtractor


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
        """Use the LLM for language understanding, but keep money parsing deterministic.

        Explicit amount/currency parsing is deliberately anchored to the local
        extractor to avoid turning negative, ambiguous or invented values into
        financial filters.
        """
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
        merged["amount"] = rule_slots["amount"]
        merged["currency"] = rule_slots["currency"]

        intent = (
            model_result.intent
            if model_result.intent is not AgentIntent.UNKNOWN
            else deterministic.intent
        )
        return ParsedMessage(
            intent=intent,
            slots=AgentSlots.model_validate(merged),
        )
