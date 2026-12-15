# AI Agent Module

The AI module provides intent parsing, conversation context and workflow orchestration for VADAROD.

## Components

- Deterministic parsing for supported banking intents and candidate slots.
- Multi-turn context management for clarification and workflow continuity.
- Orchestration that emits typed, allow-listed Backend tool calls.
- Tool registry validation for permissions, required arguments and normalized filters.
- Provider-neutral asynchronous `LLMProvider` interface.
- Optional Groq Responses API integration for general-language, non-banking prompts.
- Deterministic fallback when the external provider is unavailable or returns invalid output.

Banking intents, financial amounts, account identifiers and other sensitive banking messages remain on the local deterministic path. The external model does not receive banking requests or credentials, call banking endpoints, choose arbitrary tools, or confirm, sign or submit payments. Backend independently validates every tool request.

## Configure the optional Groq provider

Set the API key and, optionally, the model:

```powershell
$env:GROQ_API_KEY = "your_groq_api_key"
$env:GROQ_MODEL = "openai/gpt-oss-20b"
```

Optional settings:

- `GROQ_BASE_URL` — defaults to `https://api.groq.com/openai/v1`.
- `GROQ_TIMEOUT_SECONDS` — provider request timeout.

Without `GROQ_API_KEY`, the application uses its deterministic local parser.

## Install and test

From the repository root:

```powershell
cd ai
python -m pip install -e ".[dev]"
python -m pytest -q
```

The Python host can create the configured agent with `AgentOrchestrator.from_env()` and call `await orchestrator.plan_async(agent_input)`. The synchronous `plan()` method is available for deterministic offline execution and tests.

## Provider extension

Additional providers can implement the `LLMProvider` protocol in `llm.py`. Preserve the normalized `ParsedMessage` output and deterministic handling of financial data.

## Security requirements

- Use synthetic data only.
- Never send customer data, account details, credentials, API tokens, signatures or OTPs to an external model.
- Keep payment authorization and state validation in Backend.
- Never expose confirmation, signing or submission as LLM tools.
