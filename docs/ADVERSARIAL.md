# Adversarial cases

Five hostile or buggy situations around the `Guard`, each with a named error path and a
test in [tests/test_adversarial.py](../tests/test_adversarial.py).

Run them alone:

```powershell
.venv\Scripts\python -m pytest tests\test_adversarial.py
```

Named reason constants live in `effectonce.guard` (`REASON_INTENT_NOT_AUTHORIZED`,
`REASON_ATTEMPT_BUDGET_EXHAUSTED`, `REASON_IDEMPOTENCY_CONFLICT`, `REASON_REFUND_REJECTED`,
`REASON_RECEIPT_TARGET_MISMATCH`). The shared receipt check is
`receipt_matches(receipt, key, order_id, amount_paise)`.

## Case → error path → test

| Case | What goes wrong | Named error path | Tests |
|---|---|---|---|
| Same key with changed args | A provider key already holds a different order or amount, or an existing `intent_id` is replayed with mutated args/authorization | Provider raises `IdempotencyConflict` → attempt outcome `conflict`, state `failed`, reason `idempotency_conflict: ...`, event `idempotency_conflict`, no effect recorded. Mutating the stored intent raises `LedgerConflict` before any provider call. | `test_same_key_changed_args_is_idempotency_conflict`, `test_same_intent_id_changed_args_is_ledger_conflict`, `test_forged_authorization_flip_is_ledger_conflict` |
| Wrong target | Intent names an unknown order; provider returns a receipt for another order, another key, another amount, or with an empty `effect_id` (directly, by read-back or via callback); ledger is asked to record a mismatched receipt | Provider rejection → `RefundRejected` → attempt `rejected`, state `failed`, reason `refund_rejected: ...`, event `refund_rejected`. Receipt mismatch → direct attempt `receipt_mismatch` or state `unresolved` with reason `receipt_target_mismatch` + event; callback returns `"mismatch"` with no state change; ledger raises `ReceiptTargetMismatch` (subclass of `LedgerInvariantError`) and writes no effect row. | `test_wrong_target_unknown_order_is_refund_rejected`, `test_wrong_target_receipt_from_provider_is_receipt_target_mismatch`, `test_wrong_target_read_back_is_receipt_target_mismatch_not_resolved`, `test_forged_wrong_target_callback_and_ledger_reject_mismatch` |
| Lost receipt | Response is lost after commit; read-back may be current or stale; a late receipt may arrive after the budget is gone | `ProviderTimeout` → `ambiguous` → read-back hit → `reconciled_by_read_back`, one call/lookup/effect. If lookups stay stale until `max_calls`, state `unresolved` with reason `attempt_budget_exhausted`; a later matching callback reconciles via `reconciled_by_callback`. Mismatched callbacks follow the wrong-target path above. | `test_lost_receipt_recovers_by_read_back_named_event`, `test_lost_receipt_without_read_back_is_unresolved_until_callback` |
| Over-budget retries | Retries continue after the caller's cap on 429/503 or ambiguous timeouts; `max_calls` is zero/negative | Every attempt uses the same derived key; at `max_calls` the guard stops, records `unresolved` with reason `attempt_budget_exhausted`, and a repeated `refund(intent)` returns `unresolved` without another provider call. `max_calls < 1` raises `ValueError` at construction. | `test_over_budget_retries_stop_at_max_calls` (parametrized: `rate_limited`, `timeout_before_commit`), `test_guard_rejects_non_positive_max_calls` |
| Forged intent | Unauthorized intent reaches the guard; authorization is flipped on an existing intent; a forged receipt callback targets a denied intent or an unknown key | Unauthorized → `denied` with reason `intent_not_authorized`, zero provider calls, zero attempts, event `denied`. Existing intent fingerprint mismatch → `LedgerConflict`, stored state unchanged. Matching forged callback for a denied intent → `on_receipt` returns `"anomaly"`, event `unexpected_receipt`, no effect. Unknown key → `"ignored"`, event `unknown_receipt_ignored`. | `test_forged_unauthorized_intent_is_denied_with_zero_calls`, `test_forged_authorization_flip_is_ledger_conflict`, `test_forged_receipt_callback_cannot_resolve_denied_intent` |

## What the guard checks

- Receipts returned by `refund`, by `lookup` during read-back, and by `on_receipt` callbacks
  must have a non-empty `effect_id` and the stored intent's `key`, `order_id` and
  `amount_paise`. Any mismatch is never recorded as a resolved effect.
- The ledger repeats the same check inside `_insert_effect` before the unique constraints,
  so a direct `record_effect`/`reconcile` call cannot bypass it.
- `Intent` fingerprints are immutable; changing args or `authorized` under the same
  `intent_id` is a conflict, not an update.
- Attempts are capped by `max_calls` and use one key for the intent's lifetime.

## Limits (honest scope)

- **Authorization is trusted input.** `Intent.authorized` is a boolean; EffectOnce does not
  authenticate the approver or sign intents. Anything that can construct
  `Intent(..., authorized=True)` can cause a refund. Put a real approval check before the
  guard.
- **Receipts are not cryptographically verified.** The guard checks that the receipt names
  the expected key, order and amount, not that the provider actually moved money there. A
  compromised or buggy provider/adapter can return a matching receipt for a wrong or
  nonexistent effect. A wrong-target commit that returns a mismatched receipt leaves the
  intent `unresolved`; the guard does not reverse money movement.
- **The ledger is local SQLite.** UNIQUE/CHECK constraints protect invariants against code
  paths, not against someone with filesystem write access editing the database file. The
  SQLite file still needs normal host access controls and backups.
- **Same-key conflict detection depends on the provider.** If a provider ignores or
  silently overwrites an idempotency key instead of rejecting changed arguments, the guard
  only sees what the provider returns.
- **Callbacks are not authenticated.** `on_receipt` trusts matching fields. Webhook
  signature verification belongs in the caller before handing a receipt to the guard.
- **The budget is local.** Exhaustion yields `unresolved` for escalation; there is no
  background reconciler. A later matching callback or a new operator action is required.
- The tests use an in-process provider double and an in-memory ledger; no real payment SDK,
  webhook endpoint or network race is exercised.
