# Acceptance Checklist

## 1. Required MVP operations
| ID | Requirement | Acceptance test | Evidence |
|---|---|---|---|
| MVP-01 | Natural-language chat | Complete/incomplete requests; ask required fields | UI + response |
| MVP-02 | Multi-step chain | Output of one API call becomes input to next | workflow trace |
| MVP-03 | Transaction search | Specific payment with date, amount, purpose, source | result card + source ID |
| MVP-04 | Payment draft | Create an internal review record from a verified executed document; show details; persist rejection; keep bank confirmation disabled | review card + SQLite state + audit events |
| MVP-05 | Forecast | 30-day executed outflow history → 7/14/30-day run-rate estimate with numeric result, assumptions and source IDs | forecast card + audit event |
| MVP-06 | Error/ambiguity | 500, empty result, vague request, invalid parameters | tests/screenshots |
| MVP-07 | Explainability | “Why?” reconstructs data, steps and calculation | explanation + audit |

## 2. Mandatory negative tests
| ID | Setup | Expected |
|---|---|---|
| NEG-01 | API 500 | Human-readable failure; explain what could not be completed |
| NEG-02 | Empty search | Say no match; offer counterparty/period/filter change |
| NEG-03 | “переведи денег” | Ask recipient and amount; no draft |
| NEG-04 | Negative amount | Reject and request correction |
| NEG-05 | Missing recipient | Ask recipient; no draft/submit |
| NEG-06 | User rejects draft | Mark rejected; no sign/send call |
| NEG-07 | User silence | No sign/send call |
| NEG-08 | Expired draft | Reject confirmation; no sign/send |
| NEG-09 | Draft changed after review | Fingerprint mismatch; new review required |
| NEG-10 | Duplicate confirm | At most one mock submit/sign call |
| NEG-11 | Public LLM provider configured | Block bank data use unless organiser explicitly approved |
| NEG-12 | Payer account belongs to another client | Reject before draft creation |

## 3. Audit tests
- [ ] Every tool call has start and success/failure event.
- [ ] Events have request/session/workflow IDs and timestamps.
- [ ] Draft creation and review display recorded.
- [ ] Confirmation/rejection recorded as separate user event.
- [ ] Mock submit/sign outcome recorded.
- [ ] Audit is not just chat transcript.
- [ ] Secrets and full account identifiers redacted.

## 4. Forecast correctness
- [ ] Decimal arithmetic.
- [ ] Only records in requested period included.
- [ ] Direction and status based on documented source values.
- [ ] Missing balance/history reported, not silently replaced by zero.
- [ ] Included records traceable by source ID.
- [ ] Unknown future expenses stated as data gap.
- [ ] Equation and component amounts displayed.

## 5. Integration
- [ ] Frontend matches API_CONTRACT.md.
- [ ] Adapter matches exact organiser API spec.
- [ ] Tool registry exposes only approved operations.
- [ ] Confirmation route is not an LLM tool.
- [ ] Upstream errors map to stable internal codes.
- [ ] Timeouts configured.
- [ ] No unsafe automatic retries for create/sign/send.
- [ ] Demo can reset to deterministic synthetic fixtures.

## 6. Judging alignment
The official brief allocates 100 points: functional completeness 28 (seven operations, up to 4 each); quality 24 (error/ambiguity handling 16, structured logging 8); explainability/transparency 26 (explanation 14, explanation under missing data/errors/ambiguity 12). Preserve the complete organiser scoring table when preparing the final judge checklist; the remaining 22 points are not reproduced here from the extracted brief text.

**Critical:** any payment submission without explicit confirmation receives zero for the “Security and confirmation” criterion, regardless of other work.


## Added basic acceptance flows
- [x] Internal payment review record is created only from a verified executed `PAYDOCBY` source.
- [x] Counterparty must resolve to exactly one record owned by the authenticated client.
- [x] Payer account must be uniquely owned and currency-compatible.
- [x] Review fields are masked, fingerprinted and expire after 15 minutes.
- [x] User rejection is persisted and audited; no bank create/sign/send call is made.
- [x] Historical run-rate estimate uses Decimal arithmetic and traceable executed document IDs.
- [x] Forecast clearly excludes unconfirmed future inflows/outflows and is labelled as an indicative estimate.
