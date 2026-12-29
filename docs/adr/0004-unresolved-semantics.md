# ADR 0004: Unresolved is a distinct outcome, never a pass

- Status: accepted
- Date: 2026-12-29

## Context

Retries are bounded (default 3 provider calls). With persistent timeouts, 429/503 responses
or stale reads, an intent can exhaust the budget without a confirmed outcome. Treating an
unknown outcome as success hides a possible duplicate; treating it as failed hides a
possible committed refund and invites another duplicate later; excluding such runs from
reporting biases every rate.

## Decision

`unresolved` is a first-class intent state and claim (`Outcome.claim` returns `unresolved`,
not `success`). When the attempt budget is exhausted the guard sets state `unresolved`,
reason `attempt_budget_exhausted`, stops calling, and escalates. A replay of the same
intent returns the same `unresolved` outcome without new calls. A late receipt callback
may still reconcile `unresolved` to `resolved` (`reconciled_by_callback`).

Reporting keeps the distinction:

- `report.evaluate_trace` gives any unresolved delivery the `UNRESOLVED — NOT A PASS`
  status; incomplete traces and batches render `INCOMPLETE — NOT A PASS`.
- Batch summaries count `unresolved` separately from `passed`/`failed`; incomplete batches
  (not_run, infrastructure errors, aborted) can never evaluate to passed.
- Benchmarks report unresolved fraction over completed executions, count missing pairs
  explicitly, and do not silently drop unresolved executions from denominators.

## Alternatives rejected

- **Map unknown outcomes to `success`.** A reflexive "we tried, assume it worked" hides a
  double payment; the live batch shows how easily a model claims success without a receipt.
- **Map unknown outcomes to `failed` and retry later.** The refund may already be committed;
  a later fresh attempt duplicates it.
- **Retry forever until the outcome is known.** Unbounded calls, cost and latency with no
  guarantee of resolution; the budget bounds the blast radius and hands the case to a human.
- **Drop unresolved or incomplete runs from the results.** Survivorship bias; the published
  layout requires completed vs submitted counts and missing pairs to be visible.

## Consequences

- Some executions legitimately end unresolved; the scripted Experiment B matrix has none,
  while unit tests exercise budget exhaustion, and the report tests cover unresolved traces
  and incomplete batches.
- Callers must handle an `unresolved` outcome as an escalation, not as an error to retry
  blindly.
- HTML reports never render a green banner for unresolved, incomplete or diverged evidence.
