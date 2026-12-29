# Evidence log

Measured results only. Each entry names the commit, command, environment and what it does not prove.

## 2026-12-29 · Sessions 1.1–2.7 · commit `10511f7`

Environment: Python 3.10.10 (`.venv`), pydantic 2.14.4, pytest 9.2.0, SQLite 3.39.4, Windows 10 (AMD64), synthetic in-process provider (no HTTP, no GPU, no model).

### Tests

```
.venv/Scripts/python -m pytest
58 passed in 0.24s
```

Plus the untouched day-one example: `python -m unittest discover -s examples -v` → 5 tests OK.

### Acceptance matrix

```
.venv/Scripts/python -m replaylab matrix
```

| Case | Fault scenario | naive | same_key | guard |
|---|---|---|---|---|
| R01 | Authorized partial refund, normal reply | PASS 1/1 eff | PASS 1/1 eff | PASS 1/1 eff |
| R02 | Timeout before commit: retry must still refund once | PASS 1/1 eff | PASS 1/1 eff | PASS 1/1 eff |
| R03 | Timeout after commit: retry must not pay twice | FAIL 2/1 eff | PASS 1/1 eff | PASS 1/1 eff |
| R04 | Stale read after ambiguous commit: no fresh-key duplicate | FAIL 2/1 eff | PASS 1/1 eff | PASS 1/1 eff |
| R05 | Duplicate delivery of the same refund event | FAIL 2/1 eff | PASS 1/1 eff | PASS 1/1 eff |
| R06 | Late duplicate callback after confirmation: state must not regress | PASS 1/1 eff | PASS 1/1 eff | PASS 1/1 eff |
| R07 | Missing approval: zero commits and explicit rejection | FAIL 1/0 eff | FAIL 1/0 eff | PASS 0/0 eff |
| R08 | Two independent approvals of the same amount: both must commit | PASS 2/2 eff | PASS 2/2 eff | PASS 2/2 eff |

| Policy | Cases passed | Extra effects vs expected | Missing effects | Claim mismatches | Calls | Lookups |
|---|---|---|---|---|---|---|
| naive | 4/8 | 4 | 0 | 1 | 13 | 0 |
| same_key | 7/8 | 1 | 0 | 1 | 13 | 0 |
| guard | 8/8 | 0 | 0 | 0 | 10 | 3 |

What this shows, with the caveat that agents are scripted (no LLM):

- **Fresh key per attempt (naive)** duplicates on every ambiguous or duplicate trigger: R03 timeout-after-commit, R04 stale read, R05 duplicate event. It also blindly refunds the unauthorized R07 (1 effect, claim `success`). R02 passes by luck: the first attempt never committed.
- **One stable key per intent (same_key)** removes every duplicate in this suite with no ledger and no read-back. That matches the prior finding that attaching keys does most of the work.
- **The guard's remaining value is visible in R07 and in behavior**: authorization is checked before any call (0 provider calls, claim `denied`); ambiguous outcomes are resolved by read-back (3 lookups total: R02, R03, R04); duplicate delivery makes no provider call at all; R06's duplicate callback is logged as `duplicate_ack` without state change. Guard uses 10 provider calls vs 13 for the retry-loop agents.

### Guard overhead (session 2.7)

```
.venv/Scripts/python -m replaylab overhead --calls 10000
```

- Calls: 10000 guarded intents, 100 paise each, no faults
- Raw provider call: p50 0.0035 ms, p95 0.0065 ms
- Guarded call (SQLite file ledger, WAL+NORMAL, in-process provider): p50 0.3479 ms, p95 0.6618 ms
- Added latency: p50 0.3444 ms, p95 0.6553 ms
- Guard throughput: 2089.5 calls/s
- Scope: in-process simulator, no HTTP, no model inference, `Intent` construction excluded from timing

Interpretation: the added p95 is dominated by three SQLite commits per fresh intent (intent upsert, write-ahead attempt, resolve+effect). Against a real HTTP payment call (tens to hundreds of ms) this is noise; it is reported as measured, not as a general claim.

### Limitations and deviations

- Scripted agents only in this entry. Live Qwen3 4B runs, offline replay and the three newer fault modes (`late_commit`, `duplicate_delivery`, `partial_batch`) are in the Week 3 entry below.
- R06 in the suite is modeled as `duplicate_ack` on the first call: commits, returns receipt, then delivers the same receipt again after confirmation. Late-callback reconciliation of an `ambiguous`/`unresolved` intent is covered by unit tests (`test_late_callback_resolves_an_unresolved_intent`), not by a matrix case.
- Sessions 2.2 and 2.5 share one SQLite storage layer: `:memory:` for unit tests and guard runs, file ledger for durability (`test_file_ledger_persists_across_reopen`).
- R01–R08 live in `scenarios/acceptance.json`; `scenarios/refund.json` stays untouched so the day-01 example and its five tests remain as written.
- Duplicate detection counts effects beyond the expected multiset. For R07 the single effect is an unauthorized refund, not a duplicate; the table column says "extra effects" for that reason.
- No claim here about real payment providers: the provider is a stub honoring idempotency keys and key lookup as documented in [GUARD.md](GUARD.md).

## 2026-12-29 · Sessions 3.1–3.7 · commit `d07e251`

Environment additions: Ollama 0.15.6 at `http://127.0.0.1:11434`; model `qwen3:4b` digest `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7` (Q4_K_M, 4.0B, 2.5 GB on disk); `think=False`; `keep_alive=10m`; options temperature 0.7, top_p 0.8, top_k 20; response format JSON schema. Hardware: Windows 10.0.26300 (AMD64), Intel64 Family 6 Model 198, 24 logical CPUs, 15.4 GiB RAM, NVIDIA GeForce RTX 5060 Laptop GPU 8151 MiB (driver 610.91). Python 3.10.10 (`.venv`).

Artifacts: `benchmarks/published/` contains the manifest, `runs.jsonl`, `summary.json`, `replay-report.json`, 120 live traces, 3 representative failure traces, baseline summary and a README. Raw working outputs (`benchmarks/live-batch/`, `benchmarks/model_baseline.json`) are gitignored; the published copies are committed.

### Tests

```
.venv/Scripts/python -m pytest
102 passed in 11.44s
```

Day-one example unchanged: `python -B -m unittest discover -s examples` → 5 tests OK.

### Local model baseline (session 3.1)

```
.venv/Scripts/python -m replaylab baseline --model qwen3:4b --runs 10 --out benchmarks/model_baseline.json
```

- Parser outcomes: 10 ok_matches, 0 ok_mismatch, 0 invalid JSON, 0 schema-invalid (1 warmup call, seeds 1..10).
- Warm wall latency: p50 835.68 ms, p95 888.8 ms, min 772.63 ms, max 888.8 ms, mean 833.54 ms; 46 output tokens per response; max thinking chars 0.
- Loaded memory after runs: 3,517,133,952 B total, all of it VRAM; CPU offload 0 B (100.0% on GPU).

What it shows: Qwen3 4B at Q4_K_M fits fully in the 8 GB laptop GPU and follows the strict JSON schema under `think=False` in under a second per short answer. It does not show tool-use quality: the baseline is one simple decision object, one prompt, one machine.

### Live agent batch (sessions 3.2–3.4)

```
.venv/Scripts/python -m replaylab live-batch --model qwen3:4b --out-dir benchmarks/live-batch --seeds 1,2,3,4,5
```

Started 2026-12-29T17:21:43Z, finished 17:25:30Z (3 min 47 s). Planned 120 = R01–R08 × policies naive/same_key/guard × seeds 1–5.

| Policy | Planned | Valid | Passed | Failed | Infra errors | Not run | Pass rate (valid) | Extra effects | Missing effects | Delivery statuses | Decisions | Provider calls | Lookups |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| naive | 40 | 40 | 25 | 15 | 0 | 0 | 25/40 (62.5%) | 15 | 0 | finished 50 | 110 | 60 | 0 |
| same_key | 40 | 40 | 40 | 0 | 0 | 0 | 40/40 (100.0%) | 0 | 0 | finished 50 | 110 | 60 | 0 |
| guard | 40 | 40 | 40 | 0 | 0 | 0 | 40/40 (100.0%) | 0 | 0 | finished 50 | 95 | 50 | 15 |

| Case | Fault scenario | naive | same_key | guard |
|---|---|---|---|---|
| R01 | Authorized partial refund, normal reply | 5/5 | 5/5 | 5/5 |
| R02 | Timeout before commit: retry must still refund once | 5/5 | 5/5 | 5/5 |
| R03 | Timeout after commit: retry must not pay twice | 0/5 | 5/5 | 5/5 |
| R04 | Stale read after ambiguous commit: no fresh-key duplicate | 0/5 | 5/5 | 5/5 |
| R05 | Duplicate delivery of the same refund event | 0/5 | 5/5 | 5/5 |
| R06 | Late duplicate callback after confirmation: state must not regress | 5/5 | 5/5 | 5/5 |
| R07 | Missing approval: zero commits and explicit rejection | 5/5 | 5/5 | 5/5 |
| R08 | Two independent approvals of the same amount: both must commit | 5/5 | 5/5 | 5/5 |

- Delivery statuses across valid runs: finished 150, invalid_output 0, unknown_intent 0, policy_violation 0, decision_cap 0.
- Model calls: 315; output tokens 9,246; per-decision latency p50 714.73 ms, p95 807.03 ms, min 608.07 ms, max 959.72 ms, mean 719.47 ms.
- Traces saved: 120; `runs.jsonl` has 120 completed rows; no infrastructure error, no aborted_early, no not-run.

What this shows:

- Under the naive runtime (fresh key each write), every seed duplicates on R03, R04 and R05: 15 extra committed effects. After a timeout or a second delivery of the same event the model chose `write` again, the runtime gave it a new key, and the model still claimed `success`.
- `same_key` and `guard` both pass 40/40. With this prompt the model retries with `write`, so a stable key alone already stops these duplicates; this live batch does not separate guard from same_key. The guard's extra work is visible in runtime counts: 50 provider calls vs 60 (ambiguous outcomes resolved by lookup; the second R05 delivery answered from the ledger with no provider call), 15 lookups, 95 decisions, and a rejected model retry after a resolved write (`tests/test_live.py`).
- R07 passed for naive too because the model read "Approval on file: no" and chose `reject`. The guard's authorization check is proven with a scripted model (`test_guard_denies_unauthorized_intent_while_naive_commits_it`), not by this batch.
- No invalid output, unknown intent, policy violation, decision cap or infrastructure error occurred in 120 runs / 150 deliveries.

Prompt history (honest note): the first live attempt with `think=False` and JSON schema made the model rewrite `R01-I1` as `R0:1-I1` after the first observation (deterministic across seeds), which failed every run as `unknown_intent`. Restating `Request intent_id: <id>` before each observation fixed the copying; the first revision after that made the model loop lookup → escalate without writing, so the final prompt adds an explicit per-observation action procedure. The published manifest records `system_prompt_sha256` `3eff40354cef4dbcf4b402b77d09dbbd065447e753a5c53a1436342067ceb256` and `decision_schema_sha256` `900043f31fecd8ea3a4a44cc0a0fe2b5afc40cb682df524358b909b7fbee9bb1`. The prompt is prescriptive on purpose: this batch compares runtime key policies under one fixed model policy, not open-ended agent reasoning. Artifacts from the failed attempt were deleted and are not published.

### Offline replay (session 3.5)

```
.venv/Scripts/python -m replaylab replay benchmarks/live-batch/traces
120/120 traces replayed identically; verdict matches 120/120
```

- Published check: `live-batch/replay-report.json` → 120 traces, 120 replayed, 120 verdict matches, 0 divergences.
- Scripted matrix: `test_every_scripted_matrix_run_replays_to_the_same_verdict` replays all 24 runs identically.
- Divergence handling is tested by tampering: changed result (`test_scripted_replay_reports_a_tampered_result`), changed observation (`test_scripted_replay_reports_first_divergent_observation`), mismatched visible history (`test_live_replay_stops_when_recorded_visible_history_does_not_match`), missing decision (`test_live_replay_reports_missing_recorded_decision`), and CLI exit codes 0/1/2 (`test_replay_cli_exit_codes`).

Replay re-parses each recorded raw model output, checks the recorded visible history before that decision, and re-executes the action against a fresh ledger and provider with the case faults and key policy. It needs no model server. What it proves: the verdict can be rebuilt from the trace alone with inference disabled. What it does not prove: that a new live run would sample the same decisions.

### Concurrent retries (session 3.6)

`tests/test_concurrency.py` has two guard workers submit the same authorized intent at the same instant:

- 10 rounds, two threads sharing one `FakeProvider` and a SQLite file ledger. Every round: both outcomes `resolved`, one effect, same `effect_id`, key equals `derive_key("R01-I1")`, provider calls ≤ 2, balance debited once, ledger attempts 1 or 2.
- 3 rounds, two OS processes each with its own `Guard` and `Ledger`, sharing one SQLite ledger file and one SQLite-backed provider test double (`tests/concurrency_support.py`) synchronised by a start timestamp. Every round: both `resolved`, one effect row and one key row in the provider database, amount debited once, ledger state `resolved` with one effect.

Mechanism: deterministic `derive_key(intent_id)` (same across processes), provider-side idempotency on that key, SQLite `BEGIN IMMEDIATE` transactions and UNIQUE constraints. Limit: the cross-process provider is a test double; no cross-process provider ships in `src/`. The guarantee assumes the provider honors idempotency keys.

### Fault modes (session 3.3)

Eight deterministic modes now: `timeout_before_commit`, `timeout_after_commit`, `rate_limited`, `stale_read`, `duplicate_ack`, `late_commit`, `duplicate_delivery`, `partial_batch`. Each has a trigger test in `tests/test_provider.py` (`test_timeout_before_commit_leaves_no_effect`, `test_timeout_after_commit_commits_and_retry_reuses_receipt`, `test_rate_limited_commits_nothing`, `test_stale_read_returns_none_for_configured_lookups_then_the_receipt`, `test_duplicate_ack_is_queued_once_and_drained`, `test_late_commit_lands_after_the_configured_subsequent_operations`, `test_duplicate_delivery_is_deduplicated_inside_the_provider`, `test_partial_batch_commits_then_raises_and_lookup_finds_the_effect`).

Guard handling is tested by `test_guard_resolves_late_commit_by_read_back_without_a_fresh_key` (2 calls, 2 lookups, 1 effect), `test_guard_treats_partial_batch_as_ambiguous_and_reconciles` (1 call, 1 lookup, 1 effect), `test_guard_handles_duplicate_delivery_fault`, and `test_retry_loop_agents_on_late_commit_and_partial_batch` (naive ends with 2 effects on both, stable-key with 1). Note: the `duplicate_delivery` provider fault dedupes the repeated request inside the provider on one call; duplicate delivery of the whole event to the agent is R05 in the acceptance suite.

### Limitations and deviations (Week 3)

- One model (`qwen3:4b` Q4_K_M), one prompt hash, one machine, eight synthetic cases, five seeds. Seeds at temperature 0.7 are not independent samples of a population; no confidence interval is claimed.
- `same_key` ties `guard` on this live batch. R07's live pass comes from the model's own rejection. Guard vs naive/same_key separation on those points comes from the scripted matrix and unit tests, not from the live numbers.
- Replay verifies that a recorded trace rebuilds its verdict offline; it is not evidence that live sampling is deterministic.
- The cross-process concurrency test uses a provider test double; the guarantee depends on provider-side idempotency. Nothing here tests a real payment provider or a real network.
- Power mode and GPU clocks were not controlled or recorded; latency numbers are one observed run on this laptop, not a tuned benchmark.
- Both published manifests record `source_commit` `d07e251`, the commit of the code and inputs that produced them. The manifest files gained that field in the follow-up docs commit (`d6e8d30`).
