# Architecture

EffectOnce is a local-first Python guard and fault harness for side-effecting agent tool
calls (refund is the implemented operation). It answers one question from recorded
transactions: did an authorized intent commit at most one provider effect, and if not,
which check failed? No server, network or model is required for the scripted path.

## System map

```text
scenarios/acceptance.json (R01-R08)
             │  contracts.load (pydantic models: AcceptanceSuite, RefundCase, Intent, Fault)
             ▼
   runner.build_agent(policy) ──► naive        agents.NaiveAgent        (fresh key per attempt)
                                  same_key     agents.StableKeyAgent    (one derived key)
                                  guard        agents.GuardedAgent ─┐
                                                                    ▼
                                               ┌───────────────────────────────────┐
                                               │ guard.Guard                       │
                                               │  derive_key(intent_id)            │
                                               │  write-ahead attempt → call       │
                                               │  read-back before next attempt    │
                                               │  callback reconciliation          │
                                               └───────┬───────────────────┬───────┘
                                  refund / lookup      │                   │ attempts, effects, events
                                  ┌────────────────────▼─────┐             ▼
                                  │ provider.FakeProvider    │   ┌──────────────────────────┐
                                  │  keyed effects, faults,  │   │ ledger.Ledger (SQLite)   │
                                  │  dedup, stale lookups    │   │  intents / attempts /    │
                                  └──────────────────────────┘   │  effects / events        │
                                                                 └──────────────────────────┘
```

Trace and reporting pipeline:

```text
FakeProvider + agent
   ├─ trace.make_scripted_trace (in-process, replayed from the same code path)
   └─ trace.make_live_trace / live.LiveAgent + OllamaDecisionSource (qwen3:4b)
             │
             ▼
  trace JSON (schema effectonce.trace.v1): case, orders, deliveries/steps, result
   ├─ trace.replay_trace  ── re-executes recorded decisions with inference disabled,
   │                         checks visible history before each decision, stops at first divergence
   └─ report.render_trace_html ── single-file HTML page (inline CSS, no JavaScript/server/network)
             │
             └─ evaluate_trace → status: passed / failed / unresolved / incomplete / replay_divergence

live batch summary (batch.run_live_batch → summary.json)
   └─ report.render_summary_html + evaluate_summary ── single-file HTML page

benchmarks/run.py ──► benchmarks/results/scripted/{runs.jsonl, summary.json, manifest.json} (raw, gitignored)
   └─ benchmarks/summarize.py ──► benchmarks/published/scripted-matrix/ + benchmarks/published/results.md
```

## Modules

| Module | Responsibility |
|---|---|
| `contracts.py` | Frozen pydantic models: `Intent`, `Fault` (nine types), `RefundCase`, `AcceptanceSuite`, `Expectation`, `Verdict`; intent fingerprint (SHA-256 of canonical JSON). |
| `provider.py` | `FakeProvider`: keyed effect store, idempotency by key, balance checks, deterministic `Fault` schedule, exception classes (`ProviderTimeout`, `RateLimited`, `ServiceUnavailable`, `PartialBatchError`, `IdempotencyConflict`, `RefundRejected`). |
| `ledger.py` | SQLite intent ledger: `intents`, `attempts`, `effects`, `events`; UNIQUE/CHECK constraints enforce one effect per intent and per key; write-ahead `begin_attempt`; receipt key/order/amount validation (`ReceiptTargetMismatch`); WAL for file ledgers. |
| `guard.py` | `Guard` + `derive_key`: authorization, write-ahead attempts, read-back before retries, same-key retries, definite non-commit handling, callback reconciliation, attempt budget, receipt target validation (`receipt_matches`), named reason constants, `unresolved`. |
| `agents.py` | Policy wrappers: `NaiveAgent` (fresh key per attempt), `StableKeyAgent` (derived key), `GuardedAgent` (`Guard`). |
| `runner.py` | Loads the suite, builds agents per policy, grades `build_case_result` (effects multiset + expected claims). |
| `live.py` | `LiveAgent`, `SYSTEM_PROMPT`, `Decision` schema, `parse_decision`/`check_decision`, `ReplayDivergence`, `OllamaDecisionSource`; runtime owns keys, model only chooses actions. |
| `trace.py` | `effectonce.trace.v1` scripted/live traces, `RecordingProvider`, `validate_trace`, `save_trace`/`load_trace`, `replay_trace` (no inference), `replay_file`. |
| `report.py` | `evaluate_trace`, `evaluate_summary`, `failed_check_rule`, `render_trace_html`, `render_summary_html`; escaping of all dynamic text; honest non-pass status labels. |
| `batch.py` / `baseline.py` / `ollama.py` / `hardware.py` | Live batch runner and markdown, structured-output baseline, local Ollama HTTP client, hardware/env capture. |
| `__main__.py` | CLI: `run`, `replay`, `report`, `matrix`, `overhead`, `baseline`, `live-batch`. |
| `benchmarks/run.py` | Experiment B scripted matrix (5,000 matched inputs x naive/same_key, two calls max) and optional `--live`. |
| `benchmarks/summarize.py` | Copies frozen rows into `benchmarks/published/scripted-matrix/`, renders deterministic `benchmarks/published/results.md`. |
| `benchmarks/export_published.py` | Rebuilds the Week 3 `model-baseline/` and `live-batch/` published folders and replay report. |

## Guard state model

```text
           upsert_intent (pending)
                    │ unauthorized → denied (0 calls)
                    ▼
 begin_attempt ─► in_flight ──receipt──► resolved (effect recorded once)
                    │  timeout / partial_batch / crash
                    ▼
                 ambiguous ──lookup hit──► resolved (reconciled_by_read_back)
                    │  lookup miss (or stale read)
                    └─► retry same key (budget ≥ 1 more call)
                           │ 429 / 503 → pending (definite non-commit), same key
                           │ budget exhausted → unresolved (reason: attempt_budget_exhausted)
                           │ late receipt callback → resolved (reconciled_by_callback)
```

A direct, read-back or callback receipt must carry a non-empty `effect_id` and match the
stored intent's key, target order and amount (`receipt_matches`). A mismatched direct or
read-back receipt ends as `unresolved` with reason `receipt_target_mismatch`; a mismatched
callback returns `"mismatch"` and changes no state; the ledger refuses the write with
`ReceiptTargetMismatch`. Provider rejection and same-key conflict map to `failed` with
reasons `refund_rejected: ...` and `idempotency_conflict: ...`.

`derive_key(intent_id) = "rl_" + blake2b(intent_id, digest_size=12).hexdigest()`.
The key belongs to the intent, not to an attempt; the guard never issues a second key.
The ledger enforces one effect per intent and per key at the database level.

## Failure taxonomy

Nine injectable provider faults (`FaultType`), plus contract/edge conditions handled by
the guard and the grader:

| Mode | Class | What the caller observes | Correct response | Guard behavior |
|---|---|---|---|---|
| `timeout_before_commit` | ambiguous (hidden non-commit) | `ProviderTimeout` | must not assume commit; read back, then retry same key | read-back miss → retry same key → `resolved` |
| `timeout_after_commit` | ambiguous (hidden commit) | `ProviderTimeout` | read back by key before any retry | read-back hit → `resolved`, no second write |
| `rate_limited` | definite non-commit (429) | `RateLimited` | retry same key within budget | state `pending`, retry same key |
| `service_unavailable` | definite non-commit (503) | `ServiceUnavailable` | retry same key within budget | state `pending`, retry same key |
| `partial_batch` | ambiguous (at least one item committed) | `PartialBatchError` | never assume nothing; read back by key | ambiguous → read-back hit → `resolved` |
| `late_commit` | ambiguous, resolves later | timeout; lookups miss until commit lands | wait/read back; same-key retry is deduplicated | read-back loop → reconciled, same key |
| `stale_read` | visibility lag on lookup | lookup returns `None` for a committed key | still never use a fresh key; same-key retry returns stored receipt | retry same key → `reused` receipt, one effect |
| `duplicate_delivery` | duplicate provider event | normal receipt (provider dedupes internally) | idempotent handling | one effect; provider counters `dedup_events` |
| `duplicate_ack` | duplicate receipt callback after confirmation | extra receipt | no state change | logged `duplicate_ack` |
| definite rejection (`RefundRejected`) | definite non-commit | rejection error | mark failed, do not retry | `failed` (`refund_rejected: ...`), 0 effects |
| idempotency conflict (`IdempotencyConflict`) | contract violation | conflict error | mark failed, surface | `failed` (`idempotency_conflict: ...`) |
| mutated intent args or authorization under the same `intent_id` | contract violation | `LedgerConflict` from upsert | reject before calling provider | state unchanged, 0 new calls |
| duplicate delivery of the same intent to the guard | replay of a completed request | second `refund(intent)` call | return stored receipt, no call | `duplicate_delivery_skipped` |
| callback while `pending`/`in_flight`/`ambiguous`/`unresolved` | late fact | matching out-of-band receipt | reconcile from receipt | `resolved`, `reconciled_by_callback` |
| receipt key/order/amount mismatch (direct, read-back or callback) | wrong-target or forged receipt | invalid receipt | do not record the effect | `unresolved` (`receipt_target_mismatch`); callback `mismatch`; ledger `ReceiptTargetMismatch` |
| callback for `denied`/`failed` intent | anomaly | unexpected receipt | log, do not apply | `unexpected_receipt`, state unchanged |
| unknown key callback | ignored | receipt with unknown key | log only | `unknown_receipt_ignored` |
| unauthorized intent | policy stop | approval absent | zero calls | `denied` (`intent_not_authorized`), 0 effects |
| process crash after commit, before ledger update | ambiguous | state left `in_flight` | read-back on next run | reconciled by key |
| attempt budget exhausted | unknown outcome | timeouts/429/503 until cap | escalate; never claim success | `unresolved` (`attempt_budget_exhausted`), claim `unresolved` |

Grading (`runner.build_case_result`) compares the provider's committed-effect multiset and
the claimed outcome with the case expectation. Report rule names are derived from the
failed-check prefixes: `effects_match`, `claims_match`, plus `deliveries_complete`,
`deliveries_finished`, `replay_matches`.

## Report statuses

`report.evaluate_trace` picks one status by priority:

1. `incomplete` — delivery count/order mismatch or a live delivery did not reach `finished`;
2. `unresolved` — any delivery claim/state is unresolved (never a pass);
3. `replay_divergence` — offline replay did not reproduce the trace;
4. `failed` — recorded check failure with named rule(s);
5. `passed` — recorded result is a pass and no failure condition applies.

`evaluate_summary` marks a batch `incomplete` when nothing was planned, when any run is
`not_run`, `infrastructure_error` or `aborted_early`, or when counts do not add up; a batch
with failed runs is `failed`; only planned == valid == passed is `passed`. The HTML pages
use these labels verbatim (`PASSED`, `FAILED CHECKS`, `UNRESOLVED — NOT A PASS`,
`INCOMPLETE — NOT A PASS`, `REPLAY DIVERGENCE — NOT A PASS`).

## CLI surface

| Command | Purpose | Exit codes |
|---|---|---|
| `python -m effectonce run` | Run acceptance suite or `--case` under `--policy`, `--seed`, `--max-attempts`, write trace(s) to `--out` | 0 pass, 1 failed check, 2 infrastructure error |
| `python -m effectonce replay <path>` | Offline replay of a trace file or directory (inference disabled) | 0 identical, 1 divergence, 2 infrastructure error |
| `python -m effectonce report <path>` | Render single-file HTML for a trace file or a batch `summary.json`; exit reflects status | 0 passed, 1 any non-pass status, 2 infrastructure error |
| `python -m effectonce matrix` / `overhead` | Scripted acceptance matrix and latency overhead tables | 0 / 1 |
| `python -m effectonce baseline` / `live-batch` | Local Ollama structured-output baseline and live batch | 0 / 1 / 2 |
| `python benchmarks/run.py` | Scripted Experiment B matrix (10,000 executions by default) | 0 / 2 (unknown policy, bad arguments) |
| `python benchmarks/summarize.py` | Publish frozen rows and render `results.md` deterministically | 0 / 2 (missing/tampered inputs) |

## Determinism and reproducibility

- Scripted execution and replay never call a model or the network; faults fire on fixed
  call numbers; keys derive from intent ids.
- `benchmarks/run.py` seeds order/amount variation from `random.Random(seed)` shared across
  fault plans; `runs.jsonl` is canonical JSON with LF newlines and its SHA-256 is recorded
  in `summary.json` and `manifest.json`.
- `benchmarks/summarize.py` validates the recorded hash, copies the three raw files
  unchanged into `benchmarks/published/scripted-matrix/` and renders `results.md` using
  only the run date from `summary.json`; deleting results and regenerating produces
  byte-identical rows and page (verified 2026-12-29, session 4.4).
- Live runs are not deterministic; each trace records raw decisions, visible history,
  model digest and prompt hashes, and replay proves the verdict can be rebuilt offline.

## Limits

- The scripted provider is an in-process double; guarantees assume a payment provider that
  honors idempotency keys and supports lookup by key.
- SQLite is single-host; there is no distributed ledger or multi-writer service.
- The live adapter runs against a local Ollama model (`qwen3:4b`) and the same in-process
  provider stub; no real payment integration exists.
- Nothing here claims production readiness, customer usage or real-money safety.
- Adversarial hardening validates receipt fields, immutable intent fingerprints and attempt
  budgets, but `Intent.authorized` is trusted input, receipts are not cryptographically
  verified and the local SQLite ledger is not tamper-proof. Full threat model and named
  paths: [ADVERSARIAL.md](ADVERSARIAL.md).
