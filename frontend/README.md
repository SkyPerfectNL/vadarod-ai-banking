# Frontend

## Product direction
Workspace-first business banking UI: dark premium, selective glass, editorial typography. The AI assistant is the primary task interface; search results, forecasts and payment drafts render as structured action cards.

## Documentation
- [Design system](../FRONTEND_DESIGN_SYSTEM.md)
- [Frontend implementation specification](../FRONTEND_SPEC.md)
- [Internal API contract](../API_CONTRACT.md)

## Local development

    npm install
    npm run dev

The initial UI sends messages to the backend at `VITE_API_BASE_URL` (see `.env.example`). Until a backend route is implemented, use only clearly labelled frontend fixtures. Never silently replace a failed live API response with fixture data.

## Current status
The repository contains an initial React/Vite shell. The design system and implementation specification define the next frontend milestones; this is not yet the finished UI.
