# AI Agent Module

Owner: AI Engineer.

## Current implementation

- Deterministic parser for the four required intents and candidate slots.
- Multi-turn context manager for focused clarification replies.
- Deterministic orchestrator that emits only allow-listed internal Backend tool calls.
- `ToolRegistry` that checks intent permissions, required/extra arguments and normalized filter values.
- Provider-neutral async `LLMProvider` interface.
- Google Gemini Chat Completions adapter using Google's OpenAI-compatible endpoint.
- Gemini is preferred automatically when `GEMINI_API_KEY` is set; Groq/OpenAI Responses adapters remain available as alternatives.
- Safe fallback to deterministic parsing when the LLM is not configured or the provider call/schema validation fails.

The LLM only interprets the current user message. It does not choose arbitrary tools, construct HTTP requests, call banking endpoints, or confirm/sign/submit payments. Python orchestration chooses the next action, and Backend validates every tool request.

## Configure Google Gemini (free tier)

1. Open [Google AI Studio API keys](https://aistudio.google.com/apikey).
2. Sign in with a Google account and create an API key in a project.
3. In the VS Code PowerShell terminal, set the key and model:

```powershell
$env:GEMINI_API_KEY = "your_gemini_api_key"
$env:GEMINI_MODEL = "gemini-3.8-flash"
```

The adapter uses Google's OpenAI-compatible Chat Completions endpoint:
`https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`.

Then install and test from the repository root:

```powershell
cd ai
python -m pip install -e ".[dev]"
python -m pytest -q
```

The Python host creates the configured agent with `AgentOrchestrator.from_env()` and calls `await orchestrator.plan_async(agent_input)`. The synchronous `plan()` method remains available for deterministic offline tests and fallback.

Optional environment variables:
- `GEMINI_MODEL` — defaults to `gemini-3.8-flash`.
- `GEMINI_BASE_URL` — defaults to `https://generativelanguage.googleapis.com/v1beta/openai`.
- `GEMINI_TIMEOUT_SECONDS` — request timeout, defaults to 12 seconds.

## Alternative providers

If `GEMINI_API_KEY` is absent, `AgentOrchestrator.from_env()` falls back to the existing Responses-compatible provider configuration:

```powershell
$env:GROQ_API_KEY = "your_groq_api_key"
$env:GROQ_MODEL = "openai/gpt-oss-20b"
```

Or for OpenAI:

```powershell
$env:OPENAI_API_KEY = "your_openai_api_key"
$env:OPENAI_MODEL = "your_model_id"
```

## Free-tier and data notes

Gemini API offers a free tier for eligible models, including Gemini 3.8 Flash at the time this configuration was added. Free-tier limits and model availability can change; check the current [Gemini API pricing page](https://ai.google.dev/gemini-api/docs/pricing).

Google states that data sent through the free tier may be used to improve its products. Use only team-generated synthetic hackathon data. Never send real customer data, real account details, live credentials, API tokens, signatures or OTPs.

## Provider extension

Other models/providers can be added by implementing the `LLMProvider` protocol in `llm.py`. Keep the normalized output as `ParsedMessage` and preserve deterministic financial parsing.

Tools may search and prepare drafts, but must never confirm, sign or submit a payment.
