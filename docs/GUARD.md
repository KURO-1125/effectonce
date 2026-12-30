# Guard design (one page)

Goal: one authorized intent produces at most one committed effect, even when the agent crashes, retries, receives duplicate events or reads stale state.

## States

| State | Meaning | Allowed next |
|---|---|---|
| `pending` | Intent stored, nothing sent (or last call hit a definite non-commit: 429 or 503) | `in_flight` |
| `in_flight` | Attempt row written **before** the provider call; outcome unknown | `resolved`, `ambiguous`, `pending`, `failed` |
| `ambiguous` | Call timed out; it may or may not have committed | `resolved` via read-back, or another same-key attempt, or `unresolved` |
| `resolved` | Receipt observed (directly, by read-back, or by callback); local effect recorded | terminal |
| `denied` | Intent is not authorized; nothing was sent | terminal |
| `failed` | Provider definitively rejected the request or reported an idempotency conflict (nothing committed) | terminal |
| `unresolved` | Attempt budget exhausted with outcome unknown; escalate to a human | terminal unless a receipt callback arrives |

## Key derivation

`key = "rl_" + blake2b(intent_id, digest_size=12).hexdigest()`

- Derived from the immutable `intent_id`, so it is identical across retries, duplicate deliveries and process restarts, and needs no round-trip to reconstruct.
- Stored on the intent row and unique in the ledger. Two distinct intents (even with equal amounts, R08) always get distinct keys.
- One key per intent for the intent's whole life. The guard never issues a second key for the same intent.

## Rules

1. Write-ahead: `begin_attempt` commits `in_flight` to the ledger before the provider call leaves the process.
2. An outcome is either **known resolved** (receipt or read-back found the effect), **known not committed** (definite rejection, rate limit or 503 unavailable), or **ambiguous** (timeout or partial batch). Ambiguous never gets a fresh key.
3. Before any further attempt on an `in_flight` or `ambiguous` intent, read back by key. Found → `resolved` without another write (a mismatched receipt is rejected as `receipt_target_mismatch`). Not found → retry the **same** key (the provider deduplicates); stale reads therefore cannot cause a duplicate.
4. The ledger checks the budget (default 3 provider writes per intent) and reserves each attempt in one SQLite write transaction. A worker whose snapshot changed reloads the intent before acting. A late timeout still finishes its attempt record, but cannot overwrite a confirmed receipt. Exhaustion without confirmation leaves the intent `unresolved` with reason `attempt_budget_exhausted`.
5. A matching receipt arriving out-of-band resolves `pending`/`in_flight`/`ambiguous`/`unresolved` intents; for an already `resolved` intent it is logged as `duplicate_ack` and changes nothing; for `denied`/`failed` it is logged as `unexpected_receipt`. A receipt whose key/order/amount does not match the stored intent returns `"mismatch"`, logs `receipt_target_mismatch` and changes nothing.
6. Authorization is checked against the intent record before any call; an unauthorized intent is `denied` with reason `intent_not_authorized` and zero provider calls.
7. The local ledger stores at most one effect per intent and one per key (UNIQUE constraints); a second effect is a hard error, not an update.
8. Every receipt — direct, read-back or callback — must have a non-empty `effect_id` and match the stored intent's key, target order and amount (`receipt_matches`). A direct or read-back mismatch ends `unresolved` with reason `receipt_target_mismatch`; the ledger refuses it with `ReceiptTargetMismatch` (a `LedgerInvariantError`) before writing any effect.

## Failure matrix

| Fault / event | Caller observes | Guard action | Final state |
|---|---|---|---|
| `timeout_before_commit` | timeout | read-back miss → retry same key | `resolved` after retry commits |
| `timeout_after_commit` | timeout | read-back hit → reconcile, no second write | `resolved`, 1 effect |
| `timeout_after_commit` + stale lookups | timeout, read-back miss | retry same key → provider returns stored receipt (`reused`) | `resolved`, 1 effect, 2 calls |
| `late_commit` (accepted, commit delayed) | timeout; read-back still misses; same-key retry answers "still in progress" | read back until the commit lands, then reconcile; never a fresh key | `resolved`, 1 effect, 2 calls, 2 lookups |
| `rate_limited` | 429 | definitive non-commit → retry same key | `resolved` or `unresolved` |
| `service_unavailable` | 503 | definitive non-commit → retry same key | `resolved` or `unresolved` |
| `partial_batch` (at least one item committed, batch reports failure) | partial-batch error | treated as ambiguous → read-back by key finds the effect | `resolved`, 1 effect, 1 call, 1 lookup |
| `duplicate_delivery` fault at the provider | normal receipt | provider dedupes the repeated request and key internally (`dedup_events`, `duplicate_deliveries`); guard keeps one effect | `resolved`, 1 effect |
| `duplicate_ack` after confirmation | extra receipt | logged `duplicate_ack`, no state change | stays `resolved` |
| duplicate delivery of same event to the guard | second `refund(intent)` call | already `resolved` → return stored receipt, log `duplicate_delivery_skipped`, no provider call | `resolved`, 1 effect |
| receipt callback while `ambiguous`/`unresolved` | out-of-band receipt | matching receipt reconciles from callback | `resolved`, 1 effect |
| receipt key/order/amount mismatch (direct, read-back or callback) | wrong-target or forged receipt | direct/read-back → `unresolved` with reason `receipt_target_mismatch` and event; callback → `"mismatch"`, event `receipt_target_mismatch`, no state change; ledger raises `ReceiptTargetMismatch` | `unresolved` or unchanged, 0 effects recorded |
| mutated intent args or authorization under the same `intent_id` | — | intent fingerprint mismatch → `LedgerConflict` before any provider call | unchanged |
| process crash after commit, before ledger update | state stays `in_flight` | next run read-back hit → reconcile | `resolved`, 1 effect |
| provider rejects (unknown order, bad amount) | definite error | attempt `rejected`, state `failed`, reason `refund_rejected: ...`, event `refund_rejected`, no retry | `failed`, 0 effects |
| provider idempotency conflict (same key, changed args) | conflict error | attempt `conflict`, state `failed`, reason `idempotency_conflict: ...`, event `idempotency_conflict`, no retry | `failed`, 0 effects |
| unauthorized intent | — | no call at all | `denied` (`intent_not_authorized`), 0 effects |
| budget exhausted (all timeouts/429/503) | timeouts / rate limits | stop, escalate | `unresolved` (`attempt_budget_exhausted`); a later matching callback may still resolve it |

## Limits

- The same-key-retry rule assumes the provider honors idempotency keys for the refund endpoint. Providers without keys need a different strategy (not in scope).
- Read-back assumes a key-addressable lookup; a provider that only supports listing by order needs the guard to search recent effects.
- Concurrent/out-of-band limits: `Intent.authorized` is a trusted boolean (no signed approvals), receipt validation checks key/order/amount fields but cannot prove the provider really moved money, callback fields are trusted until a caller verifies webhook signatures, and the SQLite ledger is not tamper-proof against local filesystem access. See [ADVERSARIAL.md](ADVERSARIAL.md) for the threat model, named error paths and tests.
- Python 3.10+, SQLite ledger in-process. No network, no hosted component. The live agent adapter (`live.py`) runs one guard per delivery against an in-memory ledger and talks to a local Ollama server; the provider is still the in-process stub.
- Fault taxonomy implemented: nine modes — `timeout_before_commit`, `timeout_after_commit`, `rate_limited`, `service_unavailable`, `stale_read`, `duplicate_ack`, `late_commit`, `duplicate_delivery`, `partial_batch`. Each has a trigger test in `tests/test_provider.py`; guard handling is tested in `tests/test_guard.py`, and the adversarial cases in `tests/test_adversarial.py`. The full taxonomy with observable signals and allowed responses is in [ARCHITECTURE.md](ARCHITECTURE.md); the live prompt (`live.py`) still documents timeout/partial_batch/rate_limited retries only, so the 503 fault is exercised by scripted runs and unit tests.
- Concurrency requires one ledger connection per worker, the same SQLite file and the same attempt limit. Two OS processes racing on that file and a provider that deduplicates on the deterministic key commit one effect (`tests/test_concurrency.py`). The cross-process provider is a SQLite-backed test double. The guarantee depends on the provider honoring idempotency keys.
