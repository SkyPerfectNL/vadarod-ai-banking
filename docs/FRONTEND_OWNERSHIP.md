# Frontend ownership update

The Team Lead / Frontend / Speaker role now has a detailed implementation brief:
- `FRONTEND_DESIGN_SYSTEM.md` — approved visual language and component rules.
- `FRONTEND_SPEC.md` — screen-by-screen requirements, API integration, state handling, tests and acceptance criteria.

Approved direction: **dark premium + selective glass + workspace-first**.

The Frontend owner should implement Milestone 1 (visual foundation) immediately, in parallel with backend/API specification work. Do not wait for final banking endpoints to build the shell and fixture-driven visual components. Keep fixtures isolated and clearly labelled; integrate live API only through typed adapters once the internal contract is agreed.

Work in branch `feat/frontend-workspace`. Coordinate changes to `API_CONTRACT.md` with Backend Engineer before merging.
