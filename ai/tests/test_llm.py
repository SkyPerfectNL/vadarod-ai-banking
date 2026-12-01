"""Tests for the provider-neutral LLM boundary and safe parser merge."""
from __future__ import annotations

import asyncio
import json
from decimal import Decimal

import httpx
import pytest

from vadarod_agent.llm import (
    GeminiChatCompletionsConfig,
    GeminiChatCompletionsProvider,
    LLMProviderError,
    OpenAIResponsesConfig,
    OpenAIResponsesProvider,
)
from vadarod_agent.models import AgentIntent, AgentSlots, ParsedMessage
from vadarod_agent.parser import AgentParser


def _provider(handler) -> OpenAIResponsesProvider:
    return OpenAIResponsesProvider(
        OpenAIResponsesConfig(
            api_key="test-key",
            model="openai/gpt-oss-20b",
            base_url="https://api.groq.com/openai/v1",
        ),
        transport=httpx.MockTransport(handler),
    )


def test_provider_sends_structured_request_and_parses_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/openai/v1/responses"
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == "openai/gpt-oss-20b"
        assert body["store"] is False
        assert body["text"]["format"]["type"] == "json_schema"

        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output_text": json.dumps(
                    {
                        "intent": "search_transaction",
                        "slots": {
                            "counterparty": "ООО Альфа",
                            "amount": "1250.50",
                            "currency": "BYN",
                            "period": "за ноябрь",
                            "account": None,
                            "purpose": None,
                        },
                    },
                    ensure_ascii=False,
                ),
            },
        )

    parsed = asyncio.run(_provider(handler).understand("Найди платёж ООО Альфа за ноябрь"))

    assert parsed.intent is AgentIntent.SEARCH_TRANSACTION
    assert parsed.slots.amount == Decimal("1250.50")
    assert parsed.slots.currency == "BYN"
    assert parsed.slots.counterparty == "ООО Альфа"


def test_provider_normalizes_currency_aliases() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output_text": json.dumps(
                    {
                        "intent": "search_transaction",
                        "slots": {
                            "counterparty": None,
                            "amount": "25",
                            "currency": "евро",
                            "period": None,
                            "account": None,
                            "purpose": None,
                        },
                    },
                    ensure_ascii=False,
                ),
            },
        )

    parsed = asyncio.run(_provider(handler).understand("Покажи операцию на 25 евро"))
    assert parsed.slots.currency == "EUR"


def test_provider_rejects_malformed_structured_output() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": "completed", "output_text": '{"intent":"unknown"}'},
        )

    with pytest.raises(LLMProviderError):
        asyncio.run(_provider(handler).understand("Что-нибудь"))


def test_provider_maps_http_failures_to_safe_provider_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    with pytest.raises(LLMProviderError, match="HTTP 429"):
        asyncio.run(_provider(handler).understand("Привет"))


def test_llm_cannot_override_deterministic_negative_money_parse() -> None:
    model_result = ParsedMessage(
        intent=AgentIntent.SEARCH_TRANSACTION,
        slots=AgentSlots(amount=Decimal("500"), currency="BYN"),
    )

    merged = AgentParser().merge_model_output(
        model_result,
        "Найди перевод на -500 BYN",
    )

    assert merged.intent is AgentIntent.SEARCH_TRANSACTION
    assert merged.slots.amount is None
    assert merged.slots.currency is None


def test_llm_can_fill_semantic_slots_when_local_parser_cannot() -> None:
    model_result = ParsedMessage(
        intent=AgentIntent.SEARCH_TRANSACTION,
        slots=AgentSlots(counterparty="ООО Альфа", period="в прошлом квартале"),
    )

    merged = AgentParser().merge_model_output(
        model_result,
        "Поищи старый платёж у Альфы",
    )

    assert merged.slots.counterparty == "ООО Альфа"
    assert merged.slots.period == "в прошлом квартале"



def test_model_can_extract_bare_amount_but_not_guess_currency() -> None:
    model_result = ParsedMessage(
        intent=AgentIntent.SEARCH_TRANSACTION,
        slots=AgentSlots(amount=Decimal("500")),
    )

    merged = AgentParser().merge_model_output(
        model_result,
        "Найди перевод на 500",
    )

    assert merged.slots.amount == Decimal("500")
    assert merged.slots.currency is None


def test_model_cannot_override_ambiguous_generic_rubles() -> None:
    model_result = ParsedMessage(
        intent=AgentIntent.SEARCH_TRANSACTION,
        slots=AgentSlots(amount=Decimal("500"), currency="RUB"),
    )

    merged = AgentParser().merge_model_output(
        model_result,
        "Найди перевод на 500 рублей",
    )

    assert merged.slots.amount == Decimal("500")
    assert merged.slots.currency is None



def test_groq_environment_configuration(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "groq-test-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("GROQ_BASE_URL", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)

    config = OpenAIResponsesConfig.from_env()

    assert config is not None
    assert config.api_key == "groq-test-key"
    assert config.model == "openai/gpt-oss-20b"
    assert config.base_url == "https://api.groq.com/openai/v1"


def test_openai_environment_compatibility(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "openai-test-key")
    monkeypatch.delenv("GROQ_BASE_URL", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)

    config = OpenAIResponsesConfig.from_env()

    assert config is not None
    assert config.api_key == "openai-test-key"
    assert config.base_url == "https://api.openai.com/v1"


def test_missing_provider_key_disables_llm_provider(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert OpenAIResponsesConfig.from_env() is None



def _gemini_provider(handler) -> GeminiChatCompletionsProvider:
    return GeminiChatCompletionsProvider(
        GeminiChatCompletionsConfig(
            api_key="gemini-test-key",
            model="gemini-3.8-flash",
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        ),
        transport=httpx.MockTransport(handler),
    )


def test_gemini_provider_uses_chat_completions_and_structured_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1beta/openai/chat/completions"
        assert request.headers["Authorization"] == "Bearer gemini-test-key"
        body = json.loads(request.content)
        assert body["model"] == "gemini-3.8-flash"
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["strict"] is True

        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "intent": "search_transaction",
                                    "slots": {
                                        "counterparty": "ООО Альфа",
                                        "amount": "1250.50",
                                        "currency": "BYN",
                                        "period": "за ноябрь",
                                        "account": None,
                                        "purpose": None,
                                    },
                                },
                                ensure_ascii=False,
                            ),
                        },
                        "finish_reason": "stop",
                    }
                ]
            },
        )

    parsed = asyncio.run(
        _gemini_provider(handler).understand("Найди платёж ООО Альфа за ноябрь")
    )

    assert parsed.intent is AgentIntent.SEARCH_TRANSACTION
    assert parsed.slots.counterparty == "ООО Альфа"
    assert parsed.slots.amount == Decimal("1250.50")
    assert parsed.slots.currency == "BYN"


def test_gemini_provider_maps_http_failures() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    with pytest.raises(LLMProviderError, match="HTTP 429"):
        asyncio.run(_gemini_provider(handler).understand("Привет"))


def test_gemini_environment_configuration(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.delenv("GEMINI_BASE_URL", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    config = GeminiChatCompletionsConfig.from_env()

    assert config is not None
    assert config.api_key == "gemini-test-key"
    assert config.model == "gemini-3.8-flash"
    assert config.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"


def test_orchestrator_prefers_gemini_when_key_is_configured(monkeypatch) -> None:
    from vadarod_agent import AgentOrchestrator

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    orchestrator = AgentOrchestrator.from_env()

    assert isinstance(orchestrator._llm_provider, GeminiChatCompletionsProvider)
