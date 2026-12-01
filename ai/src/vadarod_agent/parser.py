"""Composition of deterministic intent recognition and slot extraction."""
from __future__ import annotations

from .intent import IntentRecognizer
from .models import AgentInput, ParsedMessage
from .slots import SlotExtractor


class AgentParser:
    """Parse validated host input into intent and candidate slots."""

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
