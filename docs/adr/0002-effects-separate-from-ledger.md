# ADR 0002: Committed effects are stored separately from the intent ledger

- Status: accepted
- Date: 2026-12-29

## Context

The local ledger records what the runtime tried and believes. The provider holds what
actually committed. After a lost response or a crash between the provider commit and the
local update, those two diverge; a single "done" flag on the intent hides that gap. The
harness exists to measure provider-side effects, not local optimism.

## Decision

The SQLite ledger has four separate tables:

- `intents` — immutable intent fields, deterministic key, current state, reason;
- `attempts` — one row per provider call, written (`in_flight`) before the call leaves the
  process, finished with an outcome label;
- `effects` — provider-confirmed effects only, with `effect_id TEXT PRIMARY KEY`,
  `intent_id UNIQUE`, `key UNIQUE`; a second effect for the same intent or key raises
  `LedgerInvariantError` instead of overwriting;
- `events` — append-only audit trail (`reconciled_by_read_back`, `duplicate_ack`,
  `duplicate_delivery_skipped`, `unexpected_receipt`, ...).

Effects enter `effects` only from a receipt: direct response, read-back, or callback. The
grader compares the provider's own effect list (`FakeProvider.effects`) with the case
expectation, independently of the ledger.

## Alternatives rejected

- **A single status column on the intent ("done" / "failed").** It cannot distinguish "we
  believe it committed" from "we saw the receipt", and a crash after the provider commit
  leaves either a false "done" or a lost fact.
- **Treat the provider's effect list as the ledger.** The real provider's list is not
  available atomically on demand; the harness needs a local, crash-safe record plus an
  explicit read-back step.
- **Append-only effects without uniqueness constraints.** Duplicate receipts would be
  recorded as history rather than refused, so a second effect would become a valid row
  instead of a loud invariant violation.
- **Update the intent after the call returns.** The window between provider commit and
  local update is exactly where duplicates originate; the write-ahead `attempts` row must
  exist first.

## Consequences

- A crash after commit leaves an `in_flight` intent; the next run reads back by key and
  reconciles the effect.
- Inserting the same receipt twice is idempotent (returns False); inserting a different
  effect for an already-settled intent fails hard.
- The ledger is auditable per intent (attempts and events), and traces can be checked
  against provider-side effects.
