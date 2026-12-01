# Backend

Run from this directory:

    python -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev]"
    uvicorn app.main:app --reload --port 8000

Swagger: http://localhost:8000/docs

This is a scaffold only. The chat route is an honest placeholder. Payment confirmation is deliberately disabled. Do not implement organiser HTTP calls until API_MOCK_MAPPING.md contains exact verified paths, methods, headers and JSON schemas from the supplied API documents.
