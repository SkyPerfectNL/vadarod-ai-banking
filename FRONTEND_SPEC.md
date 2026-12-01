# Frontend Implementation Specification
**Version:** 1.0  
**Owner:** Team Lead / Frontend / Speaker  
**Design basis:** `FRONTEND_DESIGN_SYSTEM.md`  
**Status:** Ready for implementation against the internal API contract v0.1; adjust only when backend schemas are frozen.

## 1. Objective

Build a responsive business banking workspace where a user can:
1. understand the current synthetic business context at a glance;
2. ask the AI agent to search, prepare or explain a banking task;
3. inspect structured evidence and results;
4. review a payment draft and explicitly confirm or reject it;
5. inspect the outcome and activity/audit trail.

This is a hackathon simulation using synthetic data and organiser mock API materials. It is not a production banking application.

## 2. Product UX concept

**Workspace-first AI banking.** The home screen combines a concise financial overview with a prominent AI command area. The AI is the primary entry point, but results are rendered as purpose-built UI cards, not only chat messages.

The guiding user outcome is “complete the business banking task with fewer steps”. Avoid adding features that do not support the required demo flows.

## 3. Routes and navigation

Implement these client-side routes (React Router is optional; a small state-based router is acceptable for five views):
- `/overview` — Overview.
- `/workspace` — AI Workspace.
- `/transactions` — Transactions.
- `/payments` — Payments.
- `/insights` — Insights/forecast.

Default route: `/overview`.

Persistent shell:
- left sidebar with VADAROD wordmark and five nav items;
- compact top bar with active synthetic client/business label and demo mode indicator;
- main content region;
- no fake notification count, live connection state or user profile features without real backing data.

## 4. Screen requirements

### 4.1 Overview

Purpose: orient the user and make the main action immediately available.

Sections:
- Greeting and short context label.
- Key metric cards, only for data actually available from API/fixtures: total available balance, known incoming amount or another supported metric.
- Large AI command composer with example prompts.
- Recent transactions list (small, useful subset).
- Pending payment drafts, only when any exist.

Interactions:
- Clicking a suggested prompt places it into the composer or submits it only when that action is explicitly designed and confirmed.
- Selecting a transaction opens its detail view/drawer.
- Selecting a pending draft opens Payment Review.
- Empty state explains that the connected synthetic profile has no data; never fill with invented financial values.

### 4.2 AI Workspace

Purpose: execute and explain the core multi-step agent scenarios.

Layout:
- conversation/workflow column;
- structured result/context column on wide screens, collapses below or into inline cards on narrow screens;
- composer fixed to the bottom of the workspace region, not the entire browser viewport if it obscures content.

Composer:
- multiline input;
- send button;
- disabled/loading state;
- keyboard behaviour: Enter sends; Shift+Enter inserts newline;
- character limit consistent with backend contract;
- visible synthetic-data notice.

Message types:
- user message;
- assistant text;
- clarification request;
- workflow progress event (only if backend supplies it);
- structured result card;
- recoverable error.

Required behaviour:
- preserve session ID across messages in the active session;
- render `needs_clarification` and required fields;
- keep prior conversation visible;
- prevent duplicate sends;
- show request/workflow reference in a discreet expandable diagnostic area if useful for demo;
- on timeout, state that completion is unknown and provide safe refresh/status path if available; do not claim failure if the server may have completed the action.

### 4.3 Transactions

Purpose: inspect specific transaction/document records returned by backend.

Requirements:
- list/table with date, counterparty, purpose, amount, status;
- search/filter controls only for fields supported by API;
- sorting only where useful and deterministic;
- detail drawer/card with all returned fields and source reference;
- loading, empty and error states;
- responsive card layout on mobile.

Do not build advanced analytics, export, bulk operations or arbitrary filters unless official mock API supports them and time permits.

### 4.4 Payments

Purpose: review payment drafts and show their actual lifecycle.

Requirements:
- list drafts/payments with status;
- select a draft to open full review;
- display payer, beneficiary, masked account details, amount, currency, purpose, expiry and any required reference data returned by backend;
- prominent pending-confirmation status;
- explicit text: “Платёж не отправлен” before confirmation;
- Confirm and Reject are separate controls;
- Reject may request an optional reason if backend supports it;
- disable both controls while request is in flight;
- prevent double submission in UI, while relying on Backend for authoritative replay protection;
- display exact result status returned by Backend/mock API.

Confirmation contract:
- call `POST /api/v1/payments/{payment_id}/confirm`;
- send `review_fingerprint` from the exact draft shown to user and the agreed explicit confirmation field;
- never call this endpoint from chat submission;
- if details/fingerprint are stale or the draft expires, refresh and require review again;
- do not display “payment completed” unless the backend returns a status that explicitly means completed.

Reject contract:
- call `POST /api/v1/payments/{payment_id}/reject`;
- render rejected state only after backend response.

### 4.5 Insights

Purpose: explain a numeric financial forecast.

Requirements:
- current balance;
- forecast horizon/period;
- known inflows and outflows;
- projected balance;
- assumptions and excluded/unknown data;
- chart only when enough dated data points exist to avoid misleading visualization;
- show equation or concise calculation explanation;
- clear “Прогноз, не гарантия” note.

Do not imply statistical prediction or machine learning if the result is a deterministic calculation from known operations.

### 4.6 Activity

Activity can be a panel within Overview or a subview of Payments; do not add a sixth primary nav item in the MVP unless backend exposes a useful audit endpoint. Show structured events when available: time, action, actor/source, object, outcome, request/workflow ID. Chat transcript alone is not an audit log.

## 5. Internal API integration

Base URL must come from `VITE_API_BASE_URL`, defaulting to `http://localhost:8000/api/v1`. Never hardcode the API URL inside React components.

Implement a typed API layer in `src/api/`:
- `client.ts`: fetch wrapper, JSON handling, common error parsing and request ID propagation.
- `chat.ts`: `POST /chat/messages`.
- `payments.ts`: get payment, confirm, reject (only once backend endpoints are ready).
- `transactions.ts`: list/search when backend exposes the route.
- `accounts.ts`: list accounts when backend exposes the route.
- `insights.ts`: forecast when backend exposes the route.

Types in `src/types/` must match `API_CONTRACT.md`. Do not invent endpoint paths that are not in the agreed internal contract. If a route is not implemented yet, use an explicit local fixture adapter behind the same interface and label it “Демонстрационные данные”. Never silently substitute fixtures for failed live API calls.

Current internal contract includes:
- `POST /api/v1/chat/messages`;
- `POST /api/v1/payments/{payment_id}/confirm`;
- `POST /api/v1/payments/{payment_id}/reject`.
Other list/detail routes are described as planned and must be confirmed with Backend before use.

## 6. Suggested source structure

    frontend/
      src/
        app/
          App.tsx
          routes.tsx
          navigation.ts
        components/
          layout/
            AppShell.tsx
            Sidebar.tsx
            TopBar.tsx
          ui/
            Button.tsx
            Badge.tsx
            Panel.tsx
            EmptyState.tsx
            ErrorState.tsx
            Skeleton.tsx
            Modal.tsx
        features/
          overview/
          workspace/
            ChatComposer.tsx
            Conversation.tsx
            ClarificationCard.tsx
            WorkflowCard.tsx
          transactions/
            TransactionList.tsx
            TransactionCard.tsx
            TransactionDetails.tsx
          payments/
            PaymentList.tsx
            PaymentReview.tsx
          insights/
            ForecastSummary.tsx
            ForecastChart.tsx
          activity/
        api/
          client.ts
          chat.ts
          payments.ts
        types/
          api.ts
          domain.ts
        data/
          fixtures/
        styles/
          tokens.css
          globals.css
        main.tsx

Do not create empty abstractions just to match this tree. Add modules when implementing the corresponding feature.

## 7. State management

Keep the MVP simple:
- local React state for navigation, composer and transient UI;
- server state fetched through API client; TanStack Query is optional;
- persist session ID in sessionStorage only if the team agrees and no sensitive data is stored there;
- do not store payment secrets, signatures or full bank payloads in browser storage;
- derive pending/confirmed/rejected UI from backend response, not from optimistic assumptions.

## 8. Error, loading and empty states

Every data-driven screen must support:
- initial loading;
- refresh/loading;
- empty result;
- API/network error;
- partial data where relevant;
- stale/expired payment draft;
- action in progress;
- action result.

Errors must be actionable and non-technical by default. Provide request ID in a collapsible “Подробности” area for demo/debugging. Never show raw stack traces, tokens or upstream headers.

## 9. Demo data policy

Fixtures are allowed only for frontend development and fallback demo rehearsal:
- label fixture-driven content as “Демонстрационные данные”;
- keep fixture records in one isolated directory;
- never mix fixtures with live API results in the same list without a clear source label;
- do not invent values and present them as organiser API results;
- replace fixture adapter with backend adapter through the same typed interface.

## 10. Testing requirements

Minimum:
- navigation between all five views;
- responsive sidebar/menu;
- composer sends a correctly shaped request;
- clarification response renders required fields;
- transaction result card renders optional/missing fields safely;
- payment draft review shows all supplied details;
- confirmation sends the exact review fingerprint;
- reject path does not call confirm;
- double-click cannot trigger duplicate UI requests;
- API error and timeout states are clear;
- no success UI before backend success;
- keyboard-only operation of core flow;
- production build succeeds.

Suggested tools: Vitest + React Testing Library; Playwright only if time permits.

## 11. Delivery milestones

### Milestone 1 — Visual foundation
- tokens, typography, shell, navigation, responsive behaviour;
- Overview static layout using clearly marked fixtures;
- reusable buttons, badges, panels and states.

### Milestone 2 — AI Workspace
- composer, conversation, clarification and structured action cards;
- typed chat API integration;
- session continuity and error handling.

### Milestone 3 — Financial workflows
- transaction details;
- payment draft review, confirm/reject;
- forecast card and chart where supported;
- activity evidence.

### Milestone 4 — Demo hardening
- run through full user journey;
- remove placeholder text and fake status indicators;
- responsive and keyboard checks;
- build/test;
- record backup demo path and known limitations.

## 12. Acceptance criteria

Frontend is ready for integration/demo when:
1. It looks consistent with `FRONTEND_DESIGN_SYSTEM.md` across all views.
2. The primary user task is reachable from Overview without hunting through navigation.
3. AI responses can render text, clarification and structured result states.
4. User can inspect a payment draft before confirming.
5. Confirmation is a separate explicit action, never triggered by chat.
6. Rejection, timeout, expiry and backend errors do not display success.
7. Every financial fact is sourced from backend or visibly labelled fixture.
8. Loading, empty, error and responsive states are implemented.
9. Core path works by keyboard and on mobile.
10. `npm run build` succeeds.

## 13. Out of scope for hackathon MVP
- real banking/payment execution;
- production authentication, roles and permissions;
- multiple banks or multi-tenant administration;
- full account management;
- card management;
- transfers between real accounts;
- voice assistant;
- complex analytics dashboards;
- custom theme switcher;
- decorative 3D scenes, animated backgrounds and excessive glassmorphism.
