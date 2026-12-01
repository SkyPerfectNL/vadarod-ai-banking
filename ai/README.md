# AI Agent Module

Owner: AI Engineer.

## Current implementation

- Deterministic parser for the supported intents and candidate slots.
- Multi-turn context manager for focused clarification replies.
- Deterministic orchestrator that emits only allow-listed internal Backend tool calls.
- `ToolRegistry` checks intent permissions, required/extra arguments and normalized filter values.
- Provider-neutral async `LLMProvider` interface.
- Groq Responses API adapter, configured through `GROQ_API_KEY`.
- Safe fallback to deterministic parsing when the LLM is not configured or provider call/schema validation fails.

The LLM only interprets the current user message. It does not choose arbitrary tools,
construct HTTP requests, call banking endpoints, or confirm/sign/submit payments.
Python orchestration chooses the next action, and Backend validates every tool request.

## Configure Groq

Set the API key and optional model:

```powershell
$env:GROQ_API_KEY = "your_groq_api_key"
$env:GROQ_MODEL = "openai/gpt-oss-20b"
```

Optional environment variables:
- `GROQ_BASE_URL` — defaults to `https://api.groq.com/openai/v1`.
- `GROQ_TIMEOUT_SECONDS` — request timeout.

Install and test from the repository root:

```powershell
cd ai
python -m pip install -e ".[dev]"
python -m pytest -q
```

The Python host creates the configured agent with `AgentOrchestrator.from_env()`
and calls `await orchestrator.plan_async(agent_input)`. The synchronous `plan()`
method remains available for deterministic offline tests and fallback.

## Free-tier and data notes

Gemini API offers a free tier for eligible models, including Gemini 3.8 Flash at the time this configuration was added. Free-tier limits and model availability can change; check the current [Gemini API pricing page](https://ai.google.dev/gemini-api/docs/pricing).

Google states that data sent through the free tier may be used to improve its products. Use only team-generated synthetic hackathon data. Never send real customer data, real account details, live credentials, API tokens, signatures or OTPs.

## Provider extension

Other models/providers can be added by implementing the `LLMProvider` protocol in `llm.py`. Keep the normalized output as `ParsedMessage` and preserve deterministic financial parsing.

Tools may search and prepare drafts, but must never confirm, sign or submit a payment.
