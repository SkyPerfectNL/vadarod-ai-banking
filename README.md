# VADAROD AI Banking Agent

VADAROD is a simulated banking workspace for individual entrepreneurs. It combines a React interface, a FastAPI backend and an AI-assisted workflow engine connected to synthetic banking data.

The application supports natural-language requests, transaction and document search, historical cash-flow analysis, payment-draft preparation and auditable review workflows. It does not connect to a real bank or move real money.

## Core capabilities

- Multi-turn chat with clarification and persisted workflow context.
- Search for accounts, counterparties and historical payment documents.
- Explain results using returned source data.
- Calculate indicative balance scenarios from available historical records.
- Prepare payment information for review, with server-side validation and ownership checks.
- Record structured activity and audit events.
- Run a local demonstration using the supplied synthetic dataset.

## Architecture

- `frontend/` — React, TypeScript and Vite application.
- `backend/` — FastAPI routes, domain services, persistence, security boundaries and banking adapters.
- `ai/` — intent parsing, conversation context, orchestration and optional LLM provider integration.
- `docs/` — integration and ownership notes.
- `scripts/` — local demo launcher.

The backend is the trusted policy boundary. The frontend does not call banking services directly, and the LLM cannot independently execute arbitrary tools or authorize payment submission.

## Run the local demo

Requirements: Python 3.11+, Node.js 20+ and npm.

From the repository root, install the Python packages and frontend dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e "./ai"
pip install -e "./backend[dev]"
cd frontend && npm install && cd ..
```

Start the demo:

```bash
chmod +x scripts/run-demo.sh
./scripts/run-demo.sh
```

Open http://127.0.0.1:5173. Stop the processes with Ctrl+C.

The demo uses synthetic records and local authentication intended only for development/demo mode. See [DEMO_QUICKSTART.md](DEMO_QUICKSTART.md) for configuration and example requests.

## Payment safety

- Payment data is validated by the backend and displayed for review.
- Draft preparation and payment submission are distinct operations.
- Signing and submission remain disabled in the current demo.
- Rejection, silence, ambiguous input or an expired/modified review must not submit a payment.
- The application must never claim that real money was transferred.

Never commit credentials, tokens, signatures, OTPs or real customer data. Use only approved synthetic data. See [SECURITY.md](SECURITY.md).

## Tests

Backend:

```bash
cd backend
python -m pytest -q
```

AI module:

```bash
cd ai
python -m pip install -e ".[dev]"
python -m pytest -q
```

Frontend production build:

```bash
cd frontend
npm install
npm run build
```

## Project documentation

- [Architecture](ARCHITECTURE.md)
- [Frontend/backend API contract](API_CONTRACT.md)
- [Banking Mock API mapping](API_MOCK_MAPPING.md)
- [Data model](DATA_MODEL.md)
- [Security rules](SECURITY.md)
- [Acceptance checklist](ACCEPTANCE_CHECKLIST.md)
- [Demo quickstart](DEMO_QUICKSTART.md)
- [Demo scenario](DEMO_SCENARIO.md)
- [Frontend specification](FRONTEND_SPEC.md)
- [Frontend design system](FRONTEND_DESIGN_SYSTEM.md)
- [Synthetic dataset notes](HACKATHON_DATASET_NOTES.md)
