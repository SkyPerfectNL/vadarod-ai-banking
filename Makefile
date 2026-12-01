.PHONY: backend frontend test

backend:
	cd backend && python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]" && uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm install && npm run dev

test:
	cd backend && . .venv/bin/activate && pytest
