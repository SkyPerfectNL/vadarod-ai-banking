# VADAROD — local working demo

The integrated demo runs the React interface, FastAPI backend, persistent AI sessions,
the deterministic AI banking orchestrator and a fixture adapter loaded from the organisers' `Хакатон.rar` archive.

It does **not** call a real bank or submit payments. It uses the synthetic client, account, counterparty and document records supplied in the hackathon archive.

## Requirements

- Python 3.11+
- Node.js 20+ and npm

## Install once

From the repository root:

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -e "./ai"
    pip install -e "./backend[dev]"
    cd frontend && npm install && cd ..

## Start everything

From the repository root:

    chmod +x scripts/run-demo.sh
    ./scripts/run-demo.sh

The launcher creates an ephemeral 256-bit bearer token for this local run,
passes it to the frontend and backend process environments, and does not write
it to the repository. Open http://127.0.0.1:5173.

To stop, press Ctrl+C in the launcher terminal.

## Demo prompts

- Найди последний платёж по ООО Эпсилон
- Покажи операции с 01.11.2026 по 30.11.2026
- Подготовь повторный платёж поставщику ООО Эпсилон
- Покажи документы по ООО Дельта

The archive contains 30 historical payment documents across six clients, all
with status 17041 (Исполнен). It contains no future scheduled payments. The
forecast flow therefore stops and explains that a future balance cannot be
calculated from the supplied data; it does not invent planned cashflows.

The repeat-payment flow only displays a review proposal based on a found source
document. It does not create, confirm, sign or send a payment.

## Optional language model

The deterministic banking parser and workflow engine work without an external
model. To enable the configured Groq understanding provider for non-banking,
general-language prompts, export GROQ_API_KEY before starting the launcher.
Banking intents, financial amounts, account identifiers and other sensitive
banking messages stay on the local orchestrator path and are not sent to Groq.
Without the key, the agent uses its deterministic parser.

## Security boundary

Demo auth requires VADAROD_DEMO_AUTH_ENABLED=true, APP_ENV=development|demo, and
a strong VADAROD_DEMO_TOKEN. It accepts only Authorization: Bearer and maps that
credential to a fixed synthetic client ID. JSON client_id and arbitrary identity
headers are never authentication sources.

Do not enable this mode in production. For real banking access, disable demo auth
and configure the organiser-issued HTTPS API URL and JWT plus a real host
authentication layer that sets the trusted client identity.
Payment confirmation remains disabled by design.
