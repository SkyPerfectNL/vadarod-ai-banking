# VADAROD Frontend Design System
**Version:** 1.0  
**Status:** Approved direction for hackathon MVP  
**Product direction:** Dark premium · Selective glass · Workspace-first

## 1. Design intent

VADAROD is a business banking workspace, not a generic chatbot and not a conventional internet-banking portal with an AI text box bolted onto it.

The interface must help a business user complete a banking task with minimal navigation and cognitive effort. The AI assistant is the primary interaction layer; the workspace provides financial context, evidence, structured results and safe controls.

### Design principles
1. **Task before decoration.** Every screen should make the next useful action obvious.
2. **Evidence before confidence.** Show where amounts, counterparties, dates and statuses came from.
3. **One primary action per state.** Avoid competing calls to action.
4. **Conversation becomes UI.** Render search results, forecasts and payment drafts as structured cards, not walls of assistant text.
5. **Human control for money movement.** A payment draft is visibly distinct from a submitted/simulated result. Confirmation is a separate, explicit action.
6. **Quiet visual hierarchy.** Use typography, spacing and alignment before shadows, gradients or blur.
7. **Fast scanning.** Amounts, dates, status and counterparty must be scannable in under a few seconds.

## 2. Visual language

### Palette

Use CSS variables; do not scatter raw hex values through components.

| Token | Value | Usage |
|---|---|---|
| `--bg-canvas` | `#0B1118` | Main application background |
| `--bg-sidebar` | `#0E1722` | Sidebar and navigation |
| `--bg-panel` | `#131F2C` | Primary panels |
| `--bg-elevated` | `#192838` | Cards and elevated surfaces |
| `--bg-input` | `#0D1823` | Inputs and command composer |
| `--border-subtle` | `#263747` | Quiet dividers and borders |
| `--border-strong` | `#3B5265` | Focused/emphasized borders |
| `--text-primary` | `#EDF3F8` | Primary text |
| `--text-secondary` | `#A7B6C5` | Secondary labels |
| `--text-muted` | `#718397` | Metadata and hints |
| `--accent-mint` | `#A7E6C2` | Primary action, positive state, AI accent |
| `--accent-mint-strong` | `#72C99B` | Hover/active accent |
| `--accent-amber` | `#E8B66D` | Pending review and caution |
| `--accent-red` | `#F07878` | Error, rejected, destructive state |
| `--accent-blue` | `#8CBCEB` | Informational links and secondary data |

Do not communicate state through color alone. Pair every state color with a text label and, where useful, an icon.

### Typography
- Primary family: Inter. Use system sans-serif fallback.
- Page title: 28–36 px, weight 600, tight tracking.
- Section title: 16–20 px, weight 600.
- Body: 14–16 px, line-height 1.45–1.6.
- Metadata/eyebrow: 11–12 px, medium/semibold, restrained letter spacing.
- Financial figures: tabular numerals (`font-variant-numeric: tabular-nums`); use consistent decimal precision and currency placement.
- Avoid oversized marketing typography inside operational screens.

### Layout and spacing
Use a 4 px base spacing scale: 4, 8, 12, 16, 20, 24, 32, 40, 48, 64.
- Desktop application max content width: flexible; workspace should use available viewport.
- Sidebar: 220–248 px expanded; 68–76 px collapsed.
- Main content horizontal padding: 28–36 px desktop, 20 px tablet, 16 px mobile.
- Panel radius: 14–18 px.
- Controls radius: 9–12 px.
- Pills: fully rounded only for compact status chips and filters.
- Borders: 1 px, low contrast by default.
- Shadows: subtle and rare; use elevation mainly for overlays.

### Selective glass
Glass is an accent, not the base material.
Use it only for:
- command/AI composer focus state;
- contextual floating panels and popovers;
- modal overlay/backdrop;
- optional compact AI status/insight panel.

Glass recipe: translucent navy surface, 1 px light border, restrained backdrop blur (8–14 px), subtle shadow. Maintain opaque fallback for browsers that do not support backdrop-filter and ensure text contrast. Do not use glass on every card, table row, transaction item or navigation element.

### Shape, iconography and motion
- Icons: Lucide, consistent 18–20 px stroke icons.
- Use icons to reinforce labels, never replace critical labels.
- Motion duration: 140–220 ms for hover/focus/selection; 220–320 ms for panel/overlay transitions.
- Respect `prefers-reduced-motion`.
- No decorative animated blobs, glowing orbs, perpetual shimmer or fake AI typing loops.
- Loading indicators must correspond to real pending requests/workflow states.

## 3. Application shell

Desktop shell:
- Left navigation rail.
- Top bar with active synthetic business/client context, notifications placeholder only if supported, and user/demo identity.
- Main workspace with page title/context and content.
- AI command composer is prominent and available from Overview and AI Workspace.
- On small screens, collapse sidebar into a compact menu; do not squeeze desktop tables into unreadable columns.

Navigation items:
1. Overview
2. AI Workspace
3. Transactions
4. Payments
5. Insights

Keep the navigation compact. Do not add settings, cards, beneficiaries, analytics, profile administration or other sections unless required by the official task or supplied data.

## 4. Core components

### Buttons
Variants: primary, secondary, ghost, danger.
- Primary: mint fill with dark text.
- Secondary: panel surface + border.
- Ghost: transparent, text/icon.
- Danger: red accent, reserved for reject/cancel.
Every button needs hover, focus-visible, disabled and loading states. Disable duplicate submission while an action is in flight.

### Status badges
Semantic states:
- Completed/success: mint.
- Pending confirmation/review: amber.
- Failed/rejected/expired: red.
- Informational/processing: blue or neutral.
Always show a human-readable label; do not rely on badge color alone.

### AI message and action cards
Message transcript is secondary to structured result cards.
Card types:
- TransactionResultCard
- PaymentDraftCard
- ForecastCard
- ClarificationCard
- WorkflowStep/Progress
- Error/RecoveryCard

Cards must show source/evidence and distinguish verified values from assumptions or missing data.

### Transaction result
Required visible fields where supplied:
- counterparty;
- date/time;
- amount and currency;
- purpose;
- status;
- source/reference.
If a field is unavailable, show “Не указано” or omit only when the contract says it is optional. Never fabricate it.

### Payment draft review
Required:
- clear “Черновик · ожидает подтверждения” state;
- payer and beneficiary;
- masked account details;
- amount/currency;
- purpose;
- expiry if returned by backend;
- clear statement that payment has not been submitted;
- separate Confirm and Reject controls.
Show all details needed to identify the exact action before confirmation. Confirmation must submit the backend-provided review fingerprint and must not be sent as ordinary chat text. If any reviewed field changes, require a fresh review.

### Forecast card
Show:
- current balance;
- known inflows;
- known outflows;
- projected balance;
- forecast period;
- calculation/explanation;
- assumptions and unavailable data.
Clearly label forecast as estimate, not guaranteed balance.

### Tables and lists
Use compact but breathable rows. Align money to the right and use tabular numerals. Provide empty, loading and error states. On mobile, convert dense rows into stacked cards rather than horizontal overflow.

## 5. Accessibility and usability
- Meet WCAG AA contrast for normal text and controls.
- All controls keyboard accessible with visible focus.
- Use semantic buttons, inputs, labels, headings and landmarks.
- Provide accessible names for icon-only buttons.
- Announce asynchronous errors/status changes using an appropriate live region.
- Do not use color as the only state indicator.
- Maintain usable touch targets (approximately 44 × 44 px minimum).
- Support zoom and reduced motion.
- Inputs need visible labels or accessible names; placeholders are not labels.

## 6. Responsive breakpoints
Suggested breakpoints:
- Mobile: below 640 px.
- Tablet: 640–1023 px.
- Desktop: 1024 px and above.
- Wide desktop: 1440 px and above.

Mobile priorities:
- one-column content;
- collapsible navigation;
- composer remains easy to reach;
- payment review details remain fully visible before confirmation;
- transaction rows become cards;
- no critical action hidden behind hover.

## 7. Data and content rules
- All demo content must be clearly synthetic.
- Use the exact values returned by Backend. Frontend must not calculate or infer bank facts.
- Display amounts from decimal strings; do not parse financial amounts into JavaScript floating-point for display or decisions.
- Use locale-aware formatting only after parsing with a safe decimal library or backend-formatted display value.
- Use ISO timestamps from API and format for display with explicit timezone policy.
- Never show a success state before a successful backend response.
- Do not invent progress steps. Show only workflow events received from Backend.
- Distinguish “draft created”, “confirmation accepted”, “document signed”, “sent” and “completed”; never collapse them into a generic “Paid”.

## 8. Suggested frontend implementation stack

Current repository foundation: React + TypeScript + Vite. Keep it.

Recommended additions, subject to team agreement:
- Tailwind CSS for utility styling and design tokens.
- Lucide React for icons.
- Framer Motion only for restrained transitions.
- Recharts only for the forecast visualization if the provided data supports a useful chart.
- TanStack Query when API query/mutation volume warrants it; avoid adding dependencies without a concrete use.
- Zod for runtime validation if backend payloads are not otherwise validated at the client boundary.

Do not install a component library and use its default theme unchanged. Components should follow this design system.

## 9. Definition of visual quality
The product should feel like a focused financial operations instrument:
- dense enough to be useful, never cluttered;
- premium through typography, alignment and restraint;
- visually distinctive without decorative gimmicks;
- calm and trustworthy around money movement;
- consistent across all screens and states.
