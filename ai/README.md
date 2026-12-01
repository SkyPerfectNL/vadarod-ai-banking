# AI Agent Module

Owner: AI Engineer.

## Current implementation

- Deterministic parser for the four required intents and candidate slots.
- Multi-turn context manager for focused clarification replies.
- Deterministic orchestrator that emits only allow-listed internal Backend tool calls.
- `ToolRegistry` that checks intent permissions, required/extra arguments and normalized filter values.
- Optional async LLM provider through the provider-neutral `LLMProvider` interface.
- OpenAI Responses API adapter with strict JSON Schema output.
- Safe fallback to deterministic parsing when the LLM is not configured or the provider call/schema validation fails.

The LLM only interprets the current user message. It does not choose arbitrary tools, construct HTTP requests, call banking endpoints, or confirm/sign/submit payments. Python orchestration chooses the next action, and Backend validates every tool request.

## Configure OpenAI

The current default provider is OpenAI Responses API. The default model is `gpt-6.2-sol`; override it with `OPENAI_MODEL`. The API key is never stored in source code.

PowerShell (from VS Code terminal):

```powershell
$env:OPENAI_API_KEY = "your_api_key"
$env:OPENAI_MODEL = "gpt-6.2-sol"
$env:OPENAI_BASE_URL = "https://api.openai.com/v1"
```

Then install and test from the repository root:

```powershell
cd ai
python -m pip install -e ".[dev]"
python -m pytest
```

The Python host can create the configured agent with `AgentOrchestrator.from_env()` and call `await orchestrator.plan_async(agent_input)`. The synchronous `plan()` method remains available for deterministic offline tests and fallback.

Optional environment variables:
- `OPENAI_MODEL` — model identifier; defaults to `gpt-6.2-sol`.
- `OPENAI_BASE_URL` — API base URL; defaults to the OpenAI API.
- `OPENAI_TIMEOUT_SECONDS` — request timeout; defaults to 12 seconds.

## Data boundary

Per the team's organiser clarification, team-generated synthetic hackathon data may be sent to the chosen LLM provider. Do not send real customer data, real account details, live credentials, API tokens, signatures or OTPs.

## Provider extension

Other models/providers can be added by implementing the `LLMProvider` protocol in `llm.py` (or a separate provider module). Keep the normalized output as `ParsedMessage` and preserve deterministic financial parsing. The current implementation includes the OpenAI adapter only. A GitHub Actions workflow runs the AI test suite on pushes and pull requests.

Tools may search and prepare drafts, but must never confirm, sign or submit a payment.
