# ADR 0003: Read back by key before any retry after an ambiguous outcome

- Status: accepted
- Date: 2026-12-29

## Context

A timeout (or a partial-batch error) does not say whether the provider committed. Retrying
with a fresh key duplicates when it did commit; refusing to retry omits the refund when it
did not commit. Lookups themselves may lag (the `stale_read` fault): a miss does not prove
absence.

## Decision

Before any further write attempt on an intent whose state is `in_flight` or `ambiguous`,
the guard calls `provider.lookup(key)` with the intent's single derived key.

- Hit → record the effect and mark `resolved` (`reconciled_by_read_back`), no second write.
- Miss → retry the **same** key. Because the provider deduplicates on the key, a stale read
  cannot create a duplicate: the retry returns the stored receipt (`reused=True`).

The same path covers crash recovery (leftover `in_flight`), `timeout_after_commit`,
`timeout_before_commit`, `late_commit` (read-back repeats until the delayed commit lands),
`partial_batch` and `stale_read`. Definite non-commits (429, 503, rejection) skip read-back
and either retry the same key within the attempt budget or stop as `failed`.

## Alternatives rejected

- **Blind fresh-key retry (naive policy).** Produces the duplicates this project exists to
  prevent.
- **Never retry after a timeout.** Turns every hidden non-commit into a missing refund;
  the benchmark tracks omissions explicitly and refuses solutions that reduce duplicates by
  refusing writes.
- **Look up by `order_id` listing instead of by key.** An order can have several partial
  refunds; choosing which listed effect belongs to this intent is ambiguous. Key-addressable
  lookup is deterministic.
- **Fixed sleep and retry without read-back.** Still ambiguous, slower, and cannot prove
  the outcome; sleeping does not turn an unknown into a known.
- **Ask the model whether to read back.** The policy must be deterministic; the live agent
  issues `lookup` decisions only because the runtime exposes that action, not because
  correctness depends on the model choosing it well.

## Consequences

- Every ambiguous outcome costs one lookup (two in the `late_commit` test) before a write.
- The guard needs providers with key-addressable lookup; a list-only provider would need a
  different reconciliation rule.
- Traces record each `lookup` step, so the report shows the read-back path explicitly
  (`lookup found: yes ... reused receipt`).
