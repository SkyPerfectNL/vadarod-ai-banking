# AI Agent Module

Owner: AI Engineer.

## Current implementation

- Deterministic parser for the four required intents and candidate slots.
- Multi-turn context manager for focused clarification replies.
- Deterministic orchestrator that emits only allow-listed internal Backend tool calls.
- `ToolRegistry` that checks intent permissions, required/extra arguments and normalized filter values.
- Optional async LLM provider through the provider-neutral `LLMProvider` interface.
- Groq Responses API adapter using `openai/gpt-oss-20b` and strict JSON Schema output by default.
- Safe fallback to deterministic parsing when the LLM is not configured or the provider call/schema validation fails.

The LLM only interprets the current user message. It does not choose arbitrary tools, construct HTTP requests, call banking endpoints, or confirm/sign/submit payments. Python orchestration chooses the next action, and Backend validates every tool request.

## Configure Groq (free tier)

1. Create a GroqCloud account at https://console.groq.com.
2. Create a secret key at https://console.groq.com/keys.
3. In the VS Code PowerShell terminal, set the key and model:

```powershell
$env:GROQ_API_KEY = "your_groq_api_key"
$env:GROQ_MODEL = "openai/gpt-oss-20b"
```

The adapter uses `https://api.groq.com/openai/v1` automatically when `GROQ_API_KEY` is set. It uses Groq's Responses API and explicitly sets `store: false`.

Then install and test from the repository root:

```powershell
cd ai
python -m pip install -e ".[dev]"
python -m pytest -q
```

The Python host can create the configured agent with `AgentOrchestrator.from_env()` and call `await orchestrator.plan_async(agent_input)`. The synchronous `plan()` method remains available for deterministic offline tests and fallback.

Optional environment variables:
- `GROQ_MODEL` — Groq model identifier; defaults to `openai/gpt-oss-20b`.
- `GROQ_BASE_URL` — API base URL; defaults to `https://api.groq.com/openai/v1`.
- `OPENAI_TIMEOUT_SECONDS` — request timeout; defaults to 12 seconds.

For compatibility, the adapter also accepts `OPENAI_API_KEY`, `OPENAI_MODEL` and `OPENAI_BASE_URL` when `GROQ_API_KEY` is not present.

Groq's Free tier has request/token rate limits; exact limits are visible in the account's Limits page and may change. A 429 response means the account has hit a limit. See https://console.groq.com/docs/rate-limits.

## Data boundary

Per the team's organiser clarification, team-generated synthetic hackathon data may be sent to the chosen LLM provider. Do not send real customer data, real account details, live credentials, API tokens, signatures or OTPs.

## Provider extension

Other models/providers can be added by implementing the `LLMProvider` protocol in `llm.py` (or a separate provider module). Keep the normalized output as `ParsedMessage` and preserve deterministic financial parsing. The current implementation includes the Groq Responses adapter.

Tools may search and prepare drafts, but must never confirm, sign or submit a payment.
