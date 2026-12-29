# ADR 0005: SQLite is the default ledger store

- Status: accepted
- Date: 2026-12-29

## Context

The personal phase runs on one laptop with no hosted services, accounts or billing. The
ledger must survive a process crash (write-ahead attempts), enforce one-effect invariants,
and tolerate two workers racing on the same intent (threads and two OS processes are tested
in `tests/test_concurrency.py`). A future hosted service is parked and out of scope.

## Decision

Use Python's stdlib `sqlite3` as the default ledger (`Ledger(path)`, with `":memory:"` for
tests and the per-delivery live guard). File ledgers enable `journal_mode=WAL` and
`synchronous=NORMAL`, set `busy_timeout=5000`, wrap writes in `BEGIN IMMEDIATE`
transactions, enable foreign keys, and enforce states, positive amounts, unique keys and
the one-effect-per-intent/key rule with CHECK and UNIQUE constraints. No server process,
driver dependency or configuration is needed.

## Alternatives rejected

- **PostgreSQL (or another server database).** Adds a service to install, run and secure
  for a local tool; the cloud schema is deliberately parked separately (`cloud/schema.sql`,
  `compose.yaml` are not part of the package).
- **JSON or append-only log files.** No atomic multi-row transactions or UNIQUE
  constraints, races between two processes can interleave writes, and a crash can leave a
  torn file; the invariant would have to be re-implemented and tested.
- **In-memory dictionary only.** Loses the write-ahead attempt row on crash, which is the
  exact recovery path the guard depends on (`test_crash_after_commit_before_ledger_update`).
- **Redis or another embedded key-value store.** A separate service or dependency with its
  own persistence trade-offs; relational constraints fit the intent/attempt/effect model.

## Consequences

- Single-host concurrency works: two threads (10 rounds) and two OS processes (3 rounds)
  sharing a SQLite ledger and a key-deduping provider commit one effect per intent.
- SQLite is not a distributed ledger; multi-host write coordination is out of scope and
  would require a different design if the project ever leaves the local phase.
- WAL creates `-wal`/`-shm` files beside the database; local run artifacts live under
  `.effectonce/` (gitignored).
