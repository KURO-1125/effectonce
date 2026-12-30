# Evidence log

Measured results only. Each entry names the commit, command, environment and what it does not prove.

Naming note: entries before session 5.1 record the working package name `replaylab` because
that is what was run at those commits. Session 5.1 renamed the package, CLI, schemas and
paths to `effectonce`; those historical commands and outputs are kept as recorded.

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

## 2026-12-29 · Sessions 4.1–4.7 · commit `c65495c`

Environment: same laptop as Week 3 (Windows 10.0.26300 AMD64, 24 logical CPUs, 15.4 GiB RAM, Python 3.10.10 `.venv`, pytest 9.2.0). No model or network is used for any number below; the Week 3 live batch appears in `results.md` as previously published. The only code change after the Week 3 commit is the Week 4 CLI/report/benchmark work plus the ninth fault (`service_unavailable`, HTTP-like 503), whose JSON schema string changes nothing in the live prompt.

### Tests

```
.venv/Scripts/python -m pytest
124 passed in 12.07s
```

`tests/test_report.py` alone: 12 passed in 0.65s. Day-one example unchanged.

### CLI exit codes (session 4.1)

```
.venv/Scripts/python -m replaylab run --case R03 --policy naive --seed 7
R03 naive: FAILED CHECKS (effects_match)
  rule effects_match: actual=[('order-7', 500000), ('order-7', 500000)] expected=[('order-7', 500000)]
  trace: .replaylab\runs\R03-naive-s7.json
exit 1

.venv/Scripts/python -m replaylab run --case R03 --policy guard --seed 7
R03 guard: PASS (1/1 effects)
  trace: .replaylab\runs\R03-guard-s7.json
exit 0

.venv/Scripts/python -m replaylab run --case R99 --policy guard --seed 7
infrastructure error: case 'R99' is not in the suite
exit 2

.venv/Scripts/python -m replaylab report .replaylab/runs/nope.json
infrastructure error: no such file: .replaylab\runs\nope.json
exit 2
```

- Exit 0 = all checks pass; 1 = at least one failed check; 2 = infrastructure error (unknown case, missing file, bad arguments). Replay exit codes 0/1/2 are covered by `test_replay_cli_exit_codes`.
- `run` writes the trace under `.replaylab/runs/<case>-<policy>-s<seed>.json` unless `--out` is given; `--max-attempts` overrides the provider-call budget.

### Single-file report (session 4.2)

```
.venv/Scripts/python -m replaylab report .replaylab/runs/R03-naive-s7.json
report: .replaylab\runs\R03-naive-s7.html (FAILED CHECKS)
exit 1

.venv/Scripts/python -m replaylab report .replaylab/runs/R03-guard-s7.json
report: .replaylab\runs\R03-guard-s7.html (PASSED)
exit 0
```

- Naive page (9,530 bytes, inline CSS, no JavaScript/server/network): status banner `FAILED CHECKS`, one `Duplicate effect:` callout under `Fault markers` with `timeout_after_commit`, and both attempt keys `R03-I1-k1` and `R03-I1-k2` with their write rows — the second write and the changed key are visible without narration.
- Guard page (8,688 bytes): `PASSED`, one write, read-back hit, same derived key.
- `report` also accepts a live-batch `summary.json`: `report benchmarks/published/live-batch/summary.json --out .replaylab/live-summary.html` → `(FAILED CHECKS)`, exit 1, because that batch contains the 15 naive duplicate runs.

### Honest report states (session 4.3)

- Rule naming: failed checks render the rule prefix (`effects_match`, `claims_match`, `deliveries_complete`, `deliveries_finished`, `replay_matches`).
- Status priority in `evaluate_trace`: `incomplete` > `unresolved` > `replay_divergence` > `failed` > `passed`; labels `UNRESOLVED — NOT A PASS`, `INCOMPLETE — NOT A PASS`, `REPLAY DIVERGENCE — NOT A PASS`.
- `tests/test_report.py` (12 tests) covers: scripted naive report shows second write, changed key and `rule effects_match`; guard report shows read-back and passes; unresolved outcome never rendered as pass; incomplete trace never rendered as pass; replay divergence not green; live unfinished delivery marked incomplete; summary incomplete cannot render green; summary passed/failed states; HTML escaping; run/report CLI exit codes and default output paths.
- Limit: the pages display the recorded verdict; they do not independently re-run the agent, and a report is only as honest as the trace passed to it (tampered traces are a replay test concern, not a report concern).

### Scripted Experiment B matrix (session 4.4)

```
.venv/Scripts/python benchmarks/run.py --commit c65495c
.venv/Scripts/python benchmarks/summarize.py
```

Design: 5,000 matched single-refund inputs (1,000 each: clean, timeout before commit, timeout after commit, 429, 503; fault on call 1 only) × 2 policies (`naive`, `same_key`, max 2 provider calls) = 10,000 executions. 20 submissions × 250 seeds × 2 strategies with unique submission keys; order and amount vary by `random.Random(seed)` shared across plans. Generator revision `exp-b-v1`, inputs digest `662d8c66d19086b7…`.

| Policy | Exact success | Duplicate | Missing | Unresolved | Infra errors |
|---|---|---|---|---|---|
| naive | 4,000/5,000 (80.00%) | 1,000/5,000 (20.00%) | 0 | 0 | 0 |
| same_key | 5,000/5,000 (100.00%) | 0 | 0 | 0 | 0 |

- 10,000 submitted, 10,000 completed, 0 infrastructure errors. Paired comparison on (fault plan, seed): 5,000 pairs, 0 missing pairs. Duplicate-rate relative reduction 100.00% (−20.00 pp); exact-success +20.00 pp (relative change −25.00%, i.e. an increase, since `naive` failed 20%).
- Stretch target (≥ 95% relative duplicate reduction with no increase in omissions): met. Caveat printed in `results.md`: a stable key removes matching duplicates by construction in a provider that honors idempotency keys, so this measures the harness and the policy effect, not an emergent model property; the inputs are templates, not 5,000 distinct business scenarios; refusing writes would show up as missing and `same_key` does not refuse them.
- Artifacts: `runs.jsonl` SHA-256 `dc200bbe5f8fdac5ce747a828bdef9332c20bc2b2c0bea865e3df75419fb9dea`, 10,000 rows; runner-reported `elapsed_seconds` 0.315; 0 infra. `summary.json` and `manifest.json` record the same row hash and `source_commit` `c65495c`.
- Delete-and-regenerate proof: deleting `benchmarks/results/scripted`, `benchmarks/published/scripted-matrix` and `benchmarks/published/results.md`, then re-running `run.py --commit c65495c` and `summarize.py`, reproduced byte-identical `runs.jsonl` (same SHA-256) and byte-identical `results.md` (SHA-256 `1bb86c26764cf383b092b296b02b8ace33fd1eda8d6df5c8a7dda911c1f8b89c`).
- Limitation fixed during the session: on Windows `Path.write_text` wrote CRLF while reads normalized to LF, so the recorded hash initially did not match the file bytes. `run.py` now writes LF and hashes the exact text written; `summarize.py` verifies raw bytes via SHA-256 before publishing. This is why rows hash is `dc200b…` and not the first-run value.

### README and tutorial timing (session 4.5)

Clean local clone of commit `c65495c` into a fresh directory on the same laptop (`docs/TUTORIAL.md` commands run verbatim):

| Step | Time |
|---|---|
| clone | 1 s |
| venv | 17 s |
| `pip install -e ".[dev]"` | 17 s |
| naive R03 run | 1 s |
| guard R03 run | 1 s |
| report | 1 s |
| **total clone → first report** | **38 s (0.6 min)** |
| install start → first report | 20 s |

- Target "recorded minutes from install to first interpreted report, ten or less": met (0.3 min from install start; 0.6 min from clone start).
- Slowest steps (`venv` and install, 17 s each) are normal Windows Python/pip overhead; no change made. Later `pip install -e ".[dev]"` into an existing venv ran in 21 s; pytest 124 passed in 13.21 s in the clean clone.
- Optional checks in the clean clone: `run --policy guard` (full R01–R08 suite) → 8/8 cases passed (R07 0/0 effects); report files written beside traces.
- Limit: timings are one run on this laptop, network time for pip included; not a benchmark of Python tooling.

### Docs and ADRs (session 4.6)

- `docs/ARCHITECTURE.md`: system map, module table, guard state model, failure taxonomy (nine injectable faults plus contract/edge conditions), report status priority, CLI table, determinism notes, limits.
- `docs/adr/0001-intent-vs-key.md`, `0002-effects-separate-from-ledger.md`, `0003-read-back.md`, `0004-unresolved-semantics.md`, `0005-sqlite-default.md`: each states context, decision, at least three concrete rejected alternatives, and consequences.
- `docs/GUARD.md` updated for the ninth fault (`service_unavailable`), the 429/503 pending semantics and the live-prompt note: the live prompt still documents timeout/partial_batch/rate_limited retries only; 503 is exercised by the scripted matrix and unit tests, not by live runs.

### Name gate (session 4.7)

- Shortlist: `EffectOnce` (`effectonce`), `IdemGuard` (`idemguard`), `RetryProof` (`retryproof`).
- Checked on 2026-12-29: PyPI JSON API 404 for all three and hyphen/underscore/`-py` variants; `github.com/<name>` handle pages 404 for all three; GitHub search API returned HTTP 403 rate-limit for this shared IP (no `gh` CLI installed), so web search plus handle-page checks were used instead; registry RDAP + DNS: `effectonce.com/.dev/.io` unregistered, `retryproof.com/.dev/.io` unregistered, `idemguard.com` registered 2025-12-03 (expires 2027-12-03, resolves to 5.135.44.33), `idemguard.dev/.io` unregistered.
- Decision: **EffectOnce** (`effectonce`), package/import/CLI to change together in session 5.1. `RetryProof` rejected as vague and colliding in search with generic retry libraries; `IdemGuard` rejected because `idemguard.com` is taken and "idem" is jargon for the support-ops audience.
- Full file-by-file rename checklist is in [NAME.md](NAME.md); it was built from `git grep -i replaylab` and covers packaging, imports, CLI/paths/schemas, published artifacts (regenerate, do not hand-edit), docs and untracked kit files.
- No push: the repository still has no remote. Availability signals are not reservations or trademark clearance; re-check before the first push. The GitHub search-API check was not completed because of the rate limit — that gap is recorded rather than hidden.

## 2026-12-29 · Session 5.1 · commit `b1909fd`

Environment: same laptop and `.venv` (Python 3.10.10, pytest 9.2.0); no model or network used. The editable package was uninstalled (`pip uninstall -y replaylab`) and reinstalled as `effectonce`; `importlib.util.find_spec("replaylab")` then returned `None` and `effectonce.__file__` resolved to `src/effectonce/__init__.py`.

### Rename applied

- `src/replaylab/` → `src/effectonce/` (16 modules, `git mv`); every import in source, tests and benchmark scripts updated.
- Schema strings: `effectonce.trace.v1`, `effectonce.live_batch.v1`, `effectonce.model_baseline.v1`, `effectonce.scripted_benchmark.v1`, `effectonce.published_manifest.v1`, `effectonce.replay_report.v1`.
- CLI: module docstring, `prog="effectonce"`, argparse description, report hint and `--out` help updated; default trace directory `.effectonce/runs`; `.gitignore` `.effectonce/`; console script `effectonce = "effectonce.__main__:main"` added in `pyproject.toml`.
- Packaging: `name = "effectonce"`, description without "(working name)", `license = { text = "MIT" }`, keywords, classifiers (MIT, Python 3.10/3.11/3.12, testing topic), root `LICENSE` (MIT, holder "The EffectOnce Authors").
- Deliberately kept: `derive_key` prefix `rl_` (keys are stored in traces, ledgers and recorded results; changing it would invalidate the published Week 3 traces for no public-facing gain); the local checkout folder name `ReplayLab` (renamed at push time); untracked kit files.

### License choice

MIT was chosen over Apache-2.0: the roadmap allowed either, and MIT is the shortest permissive license for a small local harness with no patent portfolio or corporate contribution process to administer. Apache-2.0's express patent grant and notice obligations are the trade-off not taken; the license can still be switched before the first public push. This is not legal advice; the copyright holder string is a placeholder ("The EffectOnce Authors") the owner may replace.

### Tests and CLI after rename

```
.venv/Scripts/python -m pytest
124 passed in 12.37s

.venv/Scripts/python -m effectonce run --case R03 --policy naive --seed 7
R03 naive: FAILED CHECKS (effects_match)
  rule effects_match: actual=[('order-7', 500000), ('order-7', 500000)] expected=[('order-7', 500000)]
  trace: .effectonce\runs\R03-naive-s7.json
exit 1

.venv/Scripts/python -m effectonce run --case R03 --policy guard --seed 7
R03 guard: PASS (1/1 effects)
  trace: .effectonce\runs\R03-guard-s7.json
exit 0

.venv/Scripts/python -m effectonce report .effectonce/runs/R03-naive-s7.json
report: .effectonce\runs\R03-naive-s7.html (FAILED CHECKS)
exit 1
```

- `.venv/Scripts/effectonce.exe --help` shows `usage: effectonce ...`; `pip show effectonce` reports Name `effectonce`, Summary "Local-first guard and fault harness for side-effecting Python agent tool calls".
- Old `.replaylab/` local run directory was removed before the rename; stale `src/replaylab.egg-info` was removed.

### Published artifacts regenerated (source commit `b1909fd`)

- The 122 gitignored raw Week 3 files (`benchmarks/live-batch/summary.json`, 120 traces, `benchmarks/model_baseline.json`) had only their schema string rewritten; no measured value changed.
- `.venv/Scripts/python benchmarks/export_published.py --commit b1909fd` → `published 120 live traces; replayed 120/120; verdict matches 120/120`. Published traces, failures, summaries, replay report and both manifest schemas now use `effectonce.*`; `source_commit` is `b1909fd` (the live decisions were recorded under `d07e251`; they were republished, not re-inferred — model digest, prompt hashes `3eff4035…`/`900043f3…`, counts and per-run results are unchanged).
- `.venv/Scripts/python benchmarks/run.py --commit b1909fd` → `5000 inputs x 2 policies = 10000 executions (10000 completed, 0 infrastructure errors) in 0.303 s`; naive exact 4,000/5,000 (80.00%), duplicate 1,000/5,000 (20.00%); same_key exact 5,000/5,000 (100.00%), duplicate 0/5,000; missing 0; unresolved 0.
- `.venv/Scripts/python benchmarks/summarize.py` → 10,000 rows; `runs.jsonl` SHA-256 `dc200bbe5f8fdac5ce747a828bdef9332c20bc2b2c0bea865e3df75419fb9dea` (unchanged: the row content did not depend on the package name); regenerated `results.md` SHA-256 `ea081e510080cd80ecc5edbff7b72075974818b572b06601003943d9fb68f10c` (changed because the environment line now reads `effectonce 0.0.1` and the source commit is `b1909fd`); `scripted-matrix/summary.json` SHA-256 `3b03ce669194631b8ce34afd95687960cff245e861f7963926fc0c2bc275f46a`; `scripted-matrix/manifest.json` SHA-256 `1c67215da71653ddafd63d9a490990e0db25ba0f7a91e1c0573a3ada06f84050`; `published/README.md` SHA-256 `6c83c3f8e91738e419c4021de9f6affb47ea2ba6ce5d63a99bf729862ec6082f`.
- `.venv/Scripts/python -m effectonce replay benchmarks/published/live-batch/traces` → `120/120 traces replayed identically; verdict matches 120/120.`

### Grep sweep and limits

- `git grep -i replaylab -- ':!benchmarks/published'` leaves only: ROADMAP references to the other ReplayLab product and the retained local folder/legacy tracker name, the local clone source path in `README.md`/`docs/TUTORIAL.md` (the folder keeps its old name until the public push), the historical entries in this log, and `docs/NAME.md` itself. No package file, test, benchmark script, schema string, CLI string or published artifact contains the old name.
- No legacy alias for `replaylab.trace.v1` is accepted; nothing was public, and all published traces were regenerated. A trace produced by a pre-5.1 local run would need the schema string updated or a fresh `run`.
- The Week 4 `results.md` hash `1bb86c…` and manifest commit `d07e251` in the Week 3/4 entries above describe the pre-rename publications; the current published files are the `b1909fd` ones listed here.
- No push: repository still has no remote. Name availability was not rechecked in this session; re-check before the first push.

## 2026-12-29 · Session 5.2 · commit `0464412`

Environment: same laptop and Python 3.10.10; network/index used only to install `pydantic` into a fresh venv. Code in the wheel is the `b1909fd` rename (working tree at `0464412`, docs-only changes after it).

### Wheel build

```
.venv/Scripts/python -m pip wheel . --no-deps -w dist
```

- `dist/effectonce-0.0.1-py3-none-any.whl`, 51,007 bytes, SHA-256 `fa7c9178457cb353e11e7e8c7f43bd26a106c02e078c35b5b8f468f7bc7e9b0e`.
- Contents: 16 modules under `effectonce/`, `effectonce-0.0.1.dist-info/{METADATA,entry_points.txt,licenses/LICENSE}`. Metadata: Name `effectonce`, Version `0.0.1`, License `MIT`, License-File `LICENSE`, Requires-Python `>=3.10`, `Requires-Dist: pydantic>=2.5`, extra `dev` → `pytest>=8`, classifiers including MIT and Python 3.10/3.11/3.12; console script `effectonce = effectonce.__main__:main`.

### Fresh venv, not editable

- Cloned the local repository to a scratch directory (`HEAD 0464412`), created `python -m venv .venv`, ran `pip install <wheel>`: `Successfully installed annotated-types-0.8.0 effectonce-0.0.1 pydantic-2.14.4 pydantic-core-2.50.5 typing-extensions-4.16.0 typing-inspection-0.4.5`, 6 s.
- `effectonce.__file__` → `...\repo\.venv\lib\site-packages\effectonce\__init__.py`; no `/src` entry in `sys.path` (no editable finder).
- Tutorial commands in that clone: R03 naive exit 1 (`FAILED CHECKS (effects_match)`, trace `.effectonce\runs\R03-naive-s7.json`), R03 guard exit 0 (`PASS (1/1 effects)`), report naive exit 1 (`FAILED CHECKS`), report guard exit 0 (`PASSED`), full `run --policy guard` 8/8 cases passed exit 0; `.venv\Scripts\effectonce.exe --help` prints `usage: effectonce ...`; trace schema is `effectonce.trace.v1`.
- No-repo check: copied only `scenarios/acceptance.json` into an empty directory (no checkout, no source) and ran `python -I -m effectonce ...` with that venv: naive exit 1, guard exit 0, report exit 1; module still loaded from site-packages.

### Timed wheel flow

Fresh clone of `0464412` into a new directory on the same laptop:

| Step | Time |
|---|---|
| clone | 1 s |
| `python -m venv .venv` | 14 s |
| `pip install dist\effectonce-0.0.1-py3-none-any.whl` (incl. pydantic) | 6 s |
| naive run | 1 s |
| guard run | <1 s (0 in integer seconds) |
| report | 1 s |
| **total clone → first report** | **23 s (0.4 min)** |

Exit codes 1, 0, 1. Scratch directories were removed after the checks; the wheel remains in gitignored `dist/` locally.

### Limits

- The wheel does not bundle `scenarios/acceptance.json`; `run`/`matrix` find it from the current directory (`scenarios/acceptance.json`) or `--suite <path>`. The tutorial clones the repository, which supplies the suite. A future PyPI-only user would pass `--suite` or use the library API.
- The clean wheel venv did not run the pytest suite (`pytest` is the `dev` extra, and the repository's pytest config sets `pythonpath = ["src"]`, which would test source instead of the wheel); the 124-test suite was run in the editable environment.
- Install time assumes a warm pip cache and working index access for `pydantic`; a cold cache or slow network adds time.

## 2026-12-29 · Session 5.3 · commit `31090d7`

Environment: same laptop and editable `.venv` (Python 3.10.10). Nothing was downloaded or installed in this session; no external network was used.

### What was added

- `examples/provider_shape.py`: stdlib-only local HTTP stub (`PaymentStub`, `ThreadingHTTPServer` on `127.0.0.1:0`) plus `HttpRefundProvider` implementing the `RefundProvider` protocol (`refund` and `lookup`) with `urllib` and `ProxyHandler({})` so localhost requests cannot go through a system proxy.
- The stub mimics common payment-API behavior: `POST /v1/refunds` requires `Idempotency-Key`; same key + same body returns the stored receipt with `Idempotent-Replayed: true`; same key + different body returns `409` JSON error `{"error": {"type": "idempotency_error", "code": "idempotency_key_in_use", "message": ...}}`; `GET /v1/refunds?idempotency_key=...` returns the receipt or `404 refund_not_found`; `400`/`402`/`429`/`503` use the same error envelope; extra request fields (for example `card_number`) are rejected with `unsupported_parameters`; injected faults are `lost_after_commit`, `rate_limited`, `service_unavailable` and `rejected`.
- `HttpRefundProvider` maps provider results to EffectOnce: `409 idempotency_error` → `IdempotencyConflict`, `429 rate_limit_error` → `RateLimited`, `503 service_unavailable` → `ServiceUnavailable`, `408`/other `5xx`/connection errors/malformed success body → `ProviderTimeout`, other write `4xx` → `RefundRejected`, lookup `404` → `None`. Error exceptions carry only `type/code`, not raw provider messages.
- `SafeLog` and `redact_text`: request logs record method, path, status and error code only (never headers or bodies); query keys are masked; free text masks explicit secrets, `Bearer` tokens, `sk_`/`pk_`/`rk_` live/test tokens, `rl_` derived keys and 13–19 digit PAN-like runs (optional spaces/hyphens).
- `docs/PROVIDER_EXAMPLE.md`: wire contract, adapter mapping, steps for adapting a real SDK, trace/secrets guidance and limits. README, TUTORIAL and ROADMAP updated; session 5.3 marked `[x]`.
- `tests/test_provider_example.py`: 11 tests covering the example run, raw wire header/replay/conflict/error envelopes, error-body mapping, Guard recovery from a lost response, Guard same-key retry after 429, lookup misses/hits, card-field rejection with PAN log scan, connection-failure ambiguity, and redaction helpers.

### Example output (offline, exit 0)

```
.venv/Scripts/python examples/provider_shape.py
intent R03-I1: resolved
receipt: re_0001 order=order-7 paise=500000 reused=True
stub: calls=1 lookups=1 effects=1
logs (no idempotency keys or PAN-like digits):
  provider POST /v1/refunds -> no-response lost_after_commit
  provider GET /v1/refunds -> 200 found
  client POST /v1/refunds -> no-response RemoteDisconnected
  client GET /v1/refunds?idempotency_key=[REDACTED_KEY] -> 200 found
redaction check: passed
```

- The run binds `127.0.0.1` only; the process used no API key, model or external request. `Guard` made one write (`stub.calls=1`), saw `ProviderTimeout` from the dropped response, read back once (`lookups=1`) and resolved with the stored receipt (`re_0001`) and exactly one provider effect.
- Log redaction proof is both the printed `redaction check: passed` (the example asserts the derived key string is absent and `PAN_RE` matches nothing) and the test suite scanning stub/client logs for a raw derived key, `rl_...` pattern, and PAN-like digit runs. Neither log contains request headers or request bodies.

### Tests

```
.venv/Scripts/python -m pytest
135 passed in 13.38s
```

- 124 prior tests + 11 new tests; no package module changed in this session. An earlier run before lowering `serve_forever` poll interval took 17.95 s; shutdown latency, not code under test, accounted for the difference.

### Limits

- The stub has two endpoints and in-memory state only: no auth, TLS, webhooks, retry headers beyond `Retry-After`, batch/partial-batch endpoints or persistence. It is a teaching double, not a payment provider.
- Lookup by idempotency key is a simplified stand-in; real APIs differ and an adapter may need to persist the provider refund ID. The example tests run offline only; no real payment SDK or network endpoint was exercised.
- `Guard.refund` calls `provider.lookup` without catching transport exceptions; the docs state this and require a real adapter to handle/retry lookup or catch around `Guard.refund` without converting lookup failures into `None`.
- Redaction is pattern-based defense in depth, not a guarantee for arbitrary secret formats; the primary rule is not to log or trace secrets, headers, bodies or PANs.
- The wheel from session 5.2 was not rebuilt because no package source changed; 5.7 will rebuild/check from a clean clone. No push was made; repository still has no remote.

## 2026-12-29 · Session 5.4 · commit `af24850`

Environment: same laptop and editable `.venv` (Python 3.10.10). Nothing was downloaded or installed in this session; no external network was used.

### What was added

- `src/effectonce/guard.py`: named reason constants (`REASON_INTENT_NOT_AUTHORIZED = "intent_not_authorized"`, `REASON_ATTEMPT_BUDGET_EXHAUSTED = "attempt_budget_exhausted"`, `REASON_IDEMPOTENCY_CONFLICT = "idempotency_conflict"`, `REASON_REFUND_REJECTED = "refund_rejected"`, `REASON_RECEIPT_TARGET_MISMATCH = "receipt_target_mismatch"`) and `receipt_matches(receipt, key, order_id, amount_paise)`.
- Guard hardening: read-back, direct-provider and callback receipts must have a non-empty `effect_id` and match the stored intent's key, target order and amount. A direct or read-back mismatch ends `unresolved` with reason `receipt_target_mismatch` (direct attempt outcome `receipt_mismatch`, event `receipt_target_mismatch`); a mismatched callback returns `"mismatch"` and logs `receipt_target_mismatch` without changing state. `IdempotencyConflict` and `RefundRejected` now produce distinct `failed` reasons (`idempotency_conflict: ...`, `refund_rejected: ...`), attempt outcomes (`conflict`, `rejected`) and events. `Guard(..., max_calls=0)` raises `ValueError`.
- `src/effectonce/ledger.py`: new `ReceiptTargetMismatch(LedgerInvariantError)`; `_insert_effect` validates the receipt against the stored intent before the existing-effect/unique checks, so `record_effect`, `complete_resolved` and `reconcile` cannot write a mismatched or empty-effect receipt.
- `tests/test_adversarial.py`: 14 tests covering the five roadmap cases (13 test functions, one parametrized over `rate_limited` and `timeout_before_commit`).
- `docs/ADVERSARIAL.md`: case → named error path → test table, what the guard checks, and honest limits. `docs/GUARD.md` and `docs/ARCHITECTURE.md` updated with rule 8, new failure-matrix rows and `ReceiptTargetMismatch`; `README.md` updated; `ROADMAP.md` 5.4 marked `[x]`.

### Roadmap case → named path → test

| Case | Named error path | Tests |
|---|---|---|
| Same key with changed args | `IdempotencyConflict` → `failed`, reason `idempotency_conflict: ...`, attempt `conflict`, event `idempotency_conflict`; mutated intent → `LedgerConflict` before provider call | `test_same_key_changed_args_is_idempotency_conflict`, `test_same_intent_id_changed_args_is_ledger_conflict`, `test_forged_authorization_flip_is_ledger_conflict` |
| Wrong target | `RefundRejected` → `failed`, reason `refund_rejected: ...`, attempt `rejected`, event `refund_rejected`; mismatched receipt → `unresolved` `receipt_target_mismatch` / callback `"mismatch"` / ledger `ReceiptTargetMismatch` | `test_wrong_target_unknown_order_is_refund_rejected`, `test_wrong_target_receipt_from_provider_is_receipt_target_mismatch`, `test_wrong_target_read_back_is_receipt_target_mismatch_not_resolved`, `test_forged_wrong_target_callback_and_ledger_reject_mismatch` |
| Lost receipt | Timeout → read-back → `reconciled_by_read_back`; stale lookup until cap → `unresolved` `attempt_budget_exhausted`, late matching callback → `reconciled_by_callback` | `test_lost_receipt_recovers_by_read_back_named_event`, `test_lost_receipt_without_read_back_is_unresolved_until_callback` |
| Over-budget retries | Same key on every attempt; at `max_calls` stop as `unresolved` `attempt_budget_exhausted`, no further calls on repeat; `max_calls < 1` raises `ValueError` | `test_over_budget_retries_stop_at_max_calls`, `test_guard_rejects_non_positive_max_calls` |
| Forged intent | Unauthorized → `denied` `intent_not_authorized`, zero calls/attempts; auth flip on existing id → `LedgerConflict`; forged callback for denied intent → `"anomaly"` / `unexpected_receipt`; unknown key → `"ignored"` / `unknown_receipt_ignored` | `test_forged_unauthorized_intent_is_denied_with_zero_calls`, `test_forged_authorization_flip_is_ledger_conflict`, `test_forged_receipt_callback_cannot_resolve_denied_intent` |

### Tests and regression checks

```
.venv/Scripts/python -m pytest
149 passed in 13.53s
```

- 135 prior tests + 14 new adversarial tests, all passing. No existing test changed.
- Published live traces still replay offline under the hardened guard:
  `.venv/Scripts/python -m effectonce replay benchmarks/published/live-batch/traces` →
  `120/120 traces replayed identically; verdict matches 120/120.`

### Limits

- `Intent.authorized` is a trusted boolean: EffectOnce does not authenticate the approver or sign intents. Anything that can construct an authorized `Intent` can request a refund; real approval checks belong before the guard.
- Receipt validation checks key, target order, amount and non-empty `effect_id`; it cannot prove the provider actually moved money or that a receipt is authentic. A wrong-target commit with a mismatched receipt is left `unresolved`, not reversed.
- Same-key changed-args detection relies on the provider enforcing key + payload binding; a provider that silently overwrites a key defeats it.
- Callbacks are unauthenticated in `on_receipt`; webhook signature verification belongs in the caller.
- The SQLite ledger is local and not tamper-proof against filesystem write access; UNIQUE/CHECK constraints protect against code paths, not local edit.
- Tests use in-process doubles and an in-memory ledger; no real payment SDK, webhook endpoint or network race was exercised.
- The wheel from session 5.2 predates this package-source change and was not rebuilt here; 5.7 rebuilds and checks from a clean clone. No push was made; the repository still has no remote.

## 2026-12-29 · Session 5.6 (prep only) · commit `abd20a4`

Environment: same laptop and editable `.venv` (Python 3.10.10; local Python 3.14 is outside the 3.10–3.12 matrix). Public web pages were fetched on 2026-12-29. No external tool was installed or run. Repository still has no remote and no push.

### What was added

- `docs/DIFFERENTIATION.md`: comparison of EffectOnce with existing ReplayLab (`replaylab.symblee.io`), LIMBO (arXiv 2609.29095), RecoveryBench (PyPI 0.1.0) and a plain pytest fixture: setup minutes, dependencies, what each catches, honest position and sources. External tools are explicitly marked **untested**; no head-to-head claim is made.
- `examples/plain_pytest_fixture.py`: ~50-line runnable baseline fake gateway and two assertions (naive retry leaves two effects, stable key leaves one); no extra dependencies beyond pytest.
- `.github/workflows/ci.yml`: GitHub Actions matrix for Python 3.10, 3.11 and 3.12 on `ubuntu-latest` and `windows-latest`, running pytest, the plain-pytest example, guard acceptance suite, offline replay of published live traces and the provider-shaped example.
- `README.md` links the comparison, CI workflow and example.

### Local equivalents of CI (Windows, Python 3.10.10)

```
.venv/Scripts/python -m pytest
149 passed in 13.51s

.venv/Scripts/python -m pytest examples/plain_pytest_fixture.py
2 passed in 0.03s

.venv/Scripts/python -m effectonce run --policy guard
8/8 cases passed under policy guard.

.venv/Scripts/python -m effectonce replay benchmarks/published/live-batch/traces
120/120 traces replayed identically; verdict matches 120/120.

.venv/Scripts/python examples/provider_shape.py
... redaction check: passed  (exit 0)
```

### Not proven yet / limits

- The GitHub Actions matrix is **not green** and was not executed: the repository has no remote and nothing was pushed. Matrix green remains pending until Week 6; `ROADMAP.md` 5.6 stays unchecked (`[ ]`).
- Existing ReplayLab, LIMBO and RecoveryBench were not installed or timed; their rows come only from fetched public pages (ReplayLab homepage, RecoveryBench PyPI page, LIMBO arXiv abstract), and dependencies/setup minutes are marked untested. LIMBO's abstract page did not list an installable artifact.
- Local validation covers Python 3.10 only; Python 3.11/3.12 behavior is unverified until CI runs.
- Plain pytest fixture timing reflects running the ~50-line demo after pytest is installed; authoring/adapting it to a real provider was not timed.
- The wheel from 5.2 was not rebuilt; 5.7 rebuilds/checks from a clean clone. No push was made.

## 2026-12-29 · Session 5.7 · clean-clone verification at commit `41c5364` · tag `v0.1.0-rc`

Environment: same laptop, Windows 10.0.26300, Python 3.10.10, local clone into a fresh
temporary directory. No remote, no push, no package publish, no external network except
`curl` HTTP checks of the four cited public URLs.

### What was added

- Package version set to `0.1.0` in `pyproject.toml` and `src/effectonce/__init__.py`;
  `docs/TUTORIAL.md` wheel command updated to `effectonce-0.1.0-py3-none-any.whl` (historical
  5.2 wheel remains noted as `0.0.1`). No package logic changed; published artifacts under
  `benchmarks/published/` are unchanged (`git diff --name-only 26cbdc2..41c5364 --
  benchmarks/published` = 0 files) and still record source commit `b1909fd` and environment
  `effectonce 0.0.1`.
- `CHANGELOG.md`; `docs/RELEASE_CHECKLIST.md` (signed local RC checklist);
  `CONTRIBUTING.md`; `SECURITY.md`; `.github/ISSUE_TEMPLATE/{bug_report,feature_request,config}.yml`;
  `.github/PULL_REQUEST_TEMPLATE.md`; `docs/PUBLISHING.md` (not executed); `docs/DEMO.md`
  (not recorded); `docs/ARTICLE.md` (draft); `docs/CLAIMS.md` (claim-to-evidence table);
  `docs/RETROSPECTIVE.md` (draft).
- `ROADMAP.md`: replaced links to untracked local planning-kit files with plain references
  (clean-clone link check), pointed the demo step to `docs/DEMO.md`, marked 5.7, 6.4 and 6.6
  done locally, left 5.5, 5.6 and Week 6 external items unchecked. `README.md` updated to
  link release docs and state accurate remaining work.

### Clean-clone verification (tracked files only, commit `41c5364`)

```
git clone local repo -> exit 0, 1 s; untracked_kit_present=0
python -m venv .venv -> exit 0, 13 s
pip install -e ".[dev]" -> exit 0, 24 s
effectonce run --case R03 --policy naive --seed 7 -> exit 1, 1 s, FAILED CHECKS (effects_match)
effectonce run --case R03 --policy guard --seed 7 -> exit 0, 1 s, PASS (1/1 effects)
effectonce report .effectonce/runs/R03-naive-s7.json -> exit 1, 0 s, 9,531-byte HTML
python -m pytest -> exit 0, 15 s, 149 passed in 14.27s
python -m pytest examples/plain_pytest_fixture.py -> exit 0, 1 s, 2 passed in 0.03s
effectonce run --policy guard -> exit 0, 1 s, 8/8 cases passed under policy guard.
effectonce replay benchmarks/published/live-batch/traces -> exit 0, 1 s, 120/120 traces replayed identically; verdict matches 120/120.
python examples/provider_shape.py -> exit 0, 1 s, redaction check: passed
git status --short after checks -> empty
```

### Wheel verification (fresh isolated env)

```
pip wheel . --no-deps -w dist -> exit 0, 9 s, effectonce-0.1.0-py3-none-any.whl, 51,915 bytes
fresh venv -> exit 0, 14 s
pip install wheel -> exit 0, 6 s
python -I import: module from ...\wheelrun\.venv\lib\site-packages\effectonce\__init__.py; version 0.1.0
python -I -m effectonce run R03 naive -> exit 1; guard -> exit 0; report -> exit 1; console script --help -> exit 0
```

The wheel environment ran from a separate directory containing only
`scenarios/acceptance.json`, with `-I` (no repository checkout on `sys.path`).

### Hygiene and links

- Credential-pattern scan of 208 tracked files: 2 hits, both the documented synthetic
  `sk_live_abc123` literal in `tests/test_provider_example.py` lines 209 and 215 (redaction
  test); no real secret found.
- PAN-like digit scan: 6 hits — 2 synthetic test PANs in `tests/test_provider_example.py`
  and 4 digit-only substrings inside SHA-256 digests in
  `benchmarks/published/live-batch/manifest.json`; 120 live traces + 3 failure traces had
  0 credential and 0 PAN-like hits.
- Local absolute path/username: 5 lines in 4 files, all documented local-clone instructions
  for the pre-push folder name (`README.md` x2, `docs/RELEASE_CHECKLIST.md`, `docs/TESTERS.md`,
  `docs/TUTORIAL.md`); no private machine paths in code/data.
- Relative Markdown links: 30 tracked `.md` files, 94 links checked, 0 broken. External
  links (4 unique): HTTP 200 on 2026-12-29 for arxiv 2609.29095, RecoveryBench PyPI and
  GitHub, and replaylab.symblee.io; external tools remain untested.
- Clean clone contained none of `BENCHMARKS.md`, `DESIGN.md`, `ReplayLab-Guide.html`,
  `business/`, `cloud/`, `compose.yaml`, `db/`, `engineering/`, `internship/`,
  `market-research/`, `product/`, `scenarios/refund.json`, `examples/day01.py`,
  `examples/test_day01.py`.

### Limits and open gates

- Repository still has **no remote and no push**; tag `v0.1.0-rc` is local only. TestPyPI/
  PyPI publishing (6.2), public repo metadata/issues (6.1), recorded demo/GIF (6.3), launch
  (6.5) and real-user feedback / GitHub `v0.2` milestone (6.7) are not done.
- Roadmap 5.5 remains unchecked: 0 external tester sessions recorded (protocol is prepared).
- Roadmap 5.6 remains unchecked: the GitHub Actions matrix has not run; only local Python
  3.10.10 equivalents were tested (3.11/3.12 unverified). `docs/PUBLISHING.md` steps were
  not executed; `dist/` is gitignored.
- External comparison tools remain untested; HTTP 200 only confirms the cited URL resolves.
- Local clone path mentions and the pre-push folder name `ReplayLab` remain intentionally
  until the public push; update the quickstart clone URL after Week 6 push.
- `docs/RELEASE_CHECKLIST.md` records the full local RC evidence; tag `v0.1.0-rc` points to
  the commit that records this log and the checklist (verify with `git show v0.1.0-rc`).

## 2026-12-30 · Sessions 6.1 + 5.6 · public repository, metadata and CI matrix (main `8cac574`)

Environment: GitHub public repository `KURO-1125/effectonce`; GitHub Actions hosted runners
(`ubuntu-latest`, `windows-latest`; Python 3.10, 3.11, 3.12); local reruns on the same
Windows 10.0.26300 laptop with Python 3.10.10.

### Public repository state (6.1 setup)

- Pushed `main` and annotated tag `v0.1.0-rc` to `https://github.com/KURO-1125/effectonce`
  on 2026-12-30 after explicit confirmation. At push, remote HEAD/main was `fca7e46`
  (`v0.1.0-rc` dereferences to `fca7e46`).
- Repository API check: `private=false`, `visibility=public`, default branch `main`, MIT
  license, issues enabled. Description set to `Local-first Python guard and fault harness
  for side-effecting agent tool calls`; topics set to
  `ai-agents`, `fault-injection`, `idempotency`, `python`, `refunds`, `testing`.
- Public-readiness files already tracked before the push: `CONTRIBUTING.md`, `SECURITY.md`,
  issue forms and PR template under `.github/`. `docs/TUTORIAL.md`, `README.md`,
  `CONTRIBUTING.md` and `docs/TESTERS.md` now use the public clone URL
  `https://github.com/KURO-1125/effectonce.git` (clone destination `effectonce`); the local
  checkout folder on the build machine is still named `ReplayLab`.

### First CI runs on `fca7e46` (failed one job each)

- Run [52714423322](https://github.com/KURO-1125/effectonce/actions/runs/52714423322)
  (push/tag sync, `fca7e46`): `completed failure`; 5/6 jobs passed, `ubuntu-latest /
  Python 3.12` failed `tests/test_concurrency.py::test_two_processes_submitting_the_same_intent_commit_exactly_one_effect`
  with `1 failed, 148 passed in 5.73s`. Traceback came from
  `tests/concurrency_support.py` `SqliteProvider.__init__`:
  `sqlite3.OperationalError: database is locked` at `PRAGMA journal_mode = WAL`.
- Run [52714421667](https://github.com/KURO-1125/effectonce/actions/runs/52714421667)
  (push `main` sync, `fca7e46`): `completed failure`; 5/6 jobs passed, `windows-latest /
  Python 3.10` failed the same concurrency test with the same `database is locked` error
  during SQLite startup (`1 failed, 148 passed in 9.29s`).
- Diagnosis: two worker processes opened a brand-new SQLite database at the same moment and
  raced on switching it to WAL mode; SQLite can return `SQLITE_BUSY` for that operation
  without waiting for `busy_timeout`. This was test-setup startup contention, not a failed
  guard invariant.

### Fix `8cac574` and local verification

- `git show --stat 8cac574`: `src/effectonce/ledger.py` (locked-retry around WAL/synchronous
  setup and schema creation), `tests/concurrency_support.py` (same retry for the test
  provider) and `CHANGELOG.md` (Unreleased fixed entry). No guard, provider or benchmark
  logic changed.
- Local reruns (Windows 10.0.26300, Python 3.10.10, editable `.venv`):
  - `python -m pytest` → exit 0, `149 passed in 13.68s`
  - `python -m pytest tests/test_concurrency.py` → exit 0, `2 passed in 5.39s`; repeated
    3 more times, exit 0 each
  - `python -m pytest examples/plain_pytest_fixture.py` → exit 0, `2 passed in 0.05s`
  - `python -m effectonce run --policy guard` → exit 0, `8/8 cases passed under policy guard.`
  - `python -m effectonce replay benchmarks/published/live-batch/traces` → exit 0,
    `120/120 traces replayed identically; verdict matches 120/120.`
  - `python examples/provider_shape.py` → exit 0, `redaction check: passed`

### Rerun on `8cac574` (green)

- Run [52714995027](https://github.com/KURO-1125/effectonce/actions/runs/52714995027)
  on `8cac5747404960ebb34306b24e8d5458e34d504d`: API run status `completed`, conclusion
  `success` (created 2026-12-30T08:48:19Z, updated 08:49:41Z). All six commit check runs
  completed `success`: `ubuntu-latest / Python 3.10`, `3.11`, `3.12` and `windows-latest /
  Python 3.10`, `3.11`, `3.12`.
- Tag `v0.1.0-rc` was not moved: it still points to `fca7e46`; `main` adds `8cac574` and
  the following documentation commit that records these results. Package version remains
  `0.1.0`; published benchmark artifacts were not regenerated or modified.

### Limits and open gates

- 5.6 marked `[x]`: matrix green at `8cac574`; comparison still marks existing ReplayLab,
  LIMBO and RecoveryBench **untested**.
- 6.1 stays `[ ]`: public repo, description, topics, issue/PR templates, contributing and
  security docs are in place, but no stranger has been timed opening a useful issue.
- 5.5 (observed testers) still 0 sessions; 6.2 (TestPyPI/PyPI) not started; 6.3 (demo
  video/GIF) not recorded; 6.5 (launch) not posted; 6.7 (retrospective with real-user
  feedback and GitHub `v0.2` milestone) not complete. No external comparison tool was
  installed or timed.

## 2026-12-30 · Session 6.2 + 5.5/6.3/6.5 prep · packaging and manual-gate preparation (packaging commit `e85ee60`)

Environment: Windows 10.0.26300, Python 3.10.10, local clean clone of `e85ee60`; fresh
temporary venvs outside the repository. No package index upload, tester session, recording
or launch post was performed.

### Packaging changes (`e85ee60`)

- `pyproject.toml`: added `readme = "README.md"`, replaced the deprecated license table and
  classifier with PEP 639 `license = "MIT"`, raised the build requirement to
  `setuptools>=77`, and added project URLs (Homepage/Repository/Issues/Changelog/
  Documentation). No runtime dependency or package code changed.
- `MANIFEST.in`: includes `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`,
  `scenarios/acceptance.json`, both example scripts, all tracked test Python files
  (including `tests/concurrency_support.py`) and the three benchmark scripts. Local kit
  files remain untracked and excluded.
- `README.md`: all 33 relative links converted to absolute
  `https://github.com/KURO-1125/effectonce/...` URLs so the README renders on PyPI.
  `docs/ARTICLE.md` links were converted the same way and the draft note now names the
  public repository.

### Build and artifact checks at `e85ee60`

- `python -m build` from a clean clone: exit 0, **17 s**, 0 warnings.
- Artifacts: `effectonce-0.1.0-py3-none-any.whl` **56,628 bytes**;
  `effectonce-0.1.0.tar.gz` **105,318 bytes**.
- `.venv/Scripts/python -m twine check dist/*`: exit 0; both artifacts **PASSED**.
- Wheel metadata: `Metadata-Version: 2.4`, `License-Expression: MIT`,
  `Description-Content-Type: text/markdown`, README long description present (absolute
  public links present), project URLs present; `Requires-Python >=3.10`,
  `Requires-Dist: pydantic>=2.5`, dev extra `pytest>=8`.
- Sdist contents checked: package modules plus `tests/` (16 files including
  `concurrency_support.py`), `examples/plain_pytest_fixture.py`,
  `examples/provider_shape.py`, `benchmarks/run.py`, `benchmarks/summarize.py`,
  `benchmarks/export_published.py`, `scenarios/acceptance.json`, `CHANGELOG.md`,
  `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, `README.md`, `PKG-INFO`, `pyproject.toml`,
  `MANIFEST.in`, `setup.cfg`; no local kit, private traces or `.venv` files.
- Fresh wheel venv (24 s phase): `pip install` from the built wheel exit 0; `-I` import
  resolved from `site-packages\effectonce\__init__.py`, version `0.1.0`; R03 naive exit 1,
  R03 guard exit 0, naive report exit 1 (scenario copied to temp workdir),
  `effectonce.exe --help` exit 0.
- Fresh sdist unpack + venv (57 s phase): `pip install ".[dev]"` exit 0; import resolved
  from `site-packages`, version `0.1.0`; `python -m pytest` → `149 passed in 14.56s`;
  `pytest examples/plain_pytest_fixture.py` → 2 passed; `effectonce run --policy guard` →
  `8/8 cases passed under policy guard.`; `python examples/provider_shape.py` → exit 0
  (`redaction check: passed`). The published live traces are not bundled in the sdist, so
  the replay command is a repository-clone check, not an sdist check.

### Documentation and manual-gate prep

- `docs/PUBLISHING.md` now records the verified build/twine/wheel/sdist results and the
  corrected TestPyPI/PyPI smoke procedure (copy `scenarios/acceptance.json` into the temp
  workdir because the wheel does not bundle it; expected exits 0/1; token/TOTP handling).
- `docs/DEMO.md`: beat commands re-verified at `f4021aa` (package code unchanged by
  `e85ee60`): R03 naive exit 1 with two `order-7` 500000 effects and a 9,531-byte report
  containing `Duplicate effect` / `Key changed across writes`; R03 guard exit 0 with report
  `PASSED` and `reused receipt`; R08 guard exit 0 (`PASS (2/2 effects)`); replay exit 0
  with `120/120 traces replayed identically; verdict matches 120/120.` Recording remains
  undone.
- `docs/TESTERS.md`: added copy-paste invitation and anonymized session note template;
  `docs/findings/5.5-observed-testers.md` links them and still records **0 sessions**.
- `docs/ARTICLE.md`: made publication-ready links absolute/public; still marked draft and
  unpublished.
- `docs/LAUNCH.md` and `docs/findings/6.5-launch.md`: added claim-safe Show HN, r/Python,
  community and article-share drafts, preconditions, and an empty response/issues log.
  Nothing was posted; 0 responses.
- Updated `README.md`, `ROADMAP.md`, `CHANGELOG.md`, `docs/RETROSPECTIVE.md` and
  `docs/CLAIMS.md` (rows 13 and 17, launch-draft check) to separate prep from completed
  external gates.

### Limits and open gates

- 5.5 remains `[ ]` (0 external testers); 6.1 stranger timing remains unverified; 6.2
  remains `[ ]` (no TestPyPI/PyPI upload; no PyPI token configured in workspace); 6.3
  remains `[ ]` (no video/GIF); 6.5 remains `[ ]` (nothing posted); 6.7 remains `[ ]` (no
  real-user feedback, no GitHub `v0.2` milestone).
- Tag `v0.1.0-rc` stays on `fca7e46`; `main` adds the post-RC SQLite startup fix
  (`8cac574`), packaging prep (`e85ee60`) and documentation prep. Published benchmark
  artifacts and package runtime behavior were not changed.
- GitHub Actions status for the docs-prep commit was recorded after it was pushed (below);
  the local checks above do not replace the hosted matrix.

### Final prep HEAD build and hosted CI (`d316897`)

- Rebuilt from a clean clone at `d316897` (after docs/README edits): `python -m build`
  exit 0, **16 s**, 0 warnings; wheel **56,822 bytes**, sdist **105,933 bytes**;
  `twine check dist/*` both **PASSED**; `git status --short` clean. Package code,
  dependencies and `scenarios/acceptance.json` are unchanged from `e85ee60`, so the fresh
  wheel/sdist install runs above remain valid; README text in the artifact is the newer
  one.
- GitHub Actions run [52719378173](https://github.com/KURO-1125/effectonce/actions/runs/52719378173)
  on `d316897` completed `success` at 2026-12-30T09:17:29Z; commit check-runs show all
  6 jobs completed `success` (`ubuntu-latest` and `windows-latest`, Python 3.10/3.11/3.12).
  The earlier docs-prep commit `3d0e6fa` run
  [52719269076](https://github.com/KURO-1125/effectonce/actions/runs/52719269076) also
  completed `success` 6/6.
- A docs-only commit records these results after the build; it does not change package
  inputs, benchmarks or the `v0.1.0-rc` tag.

## 2026-12-30 · Pre-publication hardening at `4fc7e8f`

Windows, Python 3.10.10. The development environment was recreated after a directory
rename left an editable install pointing at the old source tree. The following results
refer to the implementation commit, before changes to the release instructions.

- `python -m pytest` → **156 passed in 14.26s**. Added checks for a confirmed receipt
  followed by a timeout, concurrent one-call reservations, stale state changes, trace
  identity, missing and invalid policies, truncated JSON and scenario precedence.
- `python -m pytest examples/plain_pytest_fixture.py` → **2 passed**.
  `python -m effectonce run --policy guard --out .effectonce/release-check/guard` →
  **8/8**. `python examples/provider_shape.py` → redaction check passed.
  `python -m pip check` → no broken requirements.
- `python -m effectonce matrix` → naive 4/8, same_key 7/8, guard 8/8.
  `python -m effectonce replay benchmarks/published/live-batch/traces` →
  **120/120 identical, 120/120 verdict matches**. This used the recorded model decisions
  from the original batch. No new model inference or customer data was involved.
- `python benchmarks/run.py --out .effectonce/release-check/scripted` → 10,000/10,000
  executions, zero infrastructure errors. Duplicate counts were 1,000/5,000 naive and
  0/5,000 same_key with zero omissions. The regenerated rows matched the published
  SHA-256 `dc200bbe5f8fdac5ce747a828bdef9332c20bc2b2c0bea865e3df75419fb9dea`.
- In a clean local clone, `python -m build` and `python -m twine check --strict dist/*`
  passed. The wheel included `effectonce/scenarios/acceptance.json`. These are
  **verification builds only**. Rebuild and record new hashes for the release commit.

| File at 4fc7e8f | Bytes | SHA-256 |
|---|---:|---|
| `effectonce-0.1.0-py3-none-any.whl` | 58,240 | `bea920a32825ef63bed87fe6f4907d48353d0693ac756ff75f2130eaeaa60e1b` |
| `effectonce-0.1.0.tar.gz` | 108,290 | `a198304c87e241b071b5f90a71b2065ec7252bbb1c7af57feadc242b873a81c9` |

- In separate fresh venvs, installed the wheel with `python -m pip install dist/effectonce-0.1.0-py3-none-any.whl`
  and the unpacked sdist with `python -m pip install ".[dev]"`. Both passed
  `python -I tests/smoke_install.py` from site-packages. Empty-directory CLI results
  were help 0, R03 guard run/report 0/0, R03 naive run/report 1/1 with the expected
  duplicate, R08 guard 0 with 2/2 effects. No suite was copied.
- Unpacked sdist verification also passed `python -m pytest` (156 in 14.72s), plain
  fixture (2), guard (8/8) and the provider redaction check.
- No upload, final tag, demo recording, tester observation or public launch is claimed.
  The RC tag remains on `fca7e46`. Hosted CI for the final release SHA must be verified
  before publishing.

## 2026-12-30 · 6.2 published and verified · EffectOnce 0.1.0

The [GitHub release](https://github.com/KURO-1125/effectonce/releases/tag/v0.1.0)
uses the annotated tag `v0.1.0` at [8d948f4](https://github.com/KURO-1125/effectonce/commit/8d948f45529594b3b6ccf35d0e90a58c7455095a).
The [six CI jobs](https://github.com/KURO-1125/effectonce/actions/runs/52728279898)
passed on Windows and Ubuntu with Python 3.10, 3.11 and 3.12. The original
`v0.1.0-rc` tag remains on `fca7e46`.

### Build and uploads

A clean public clone at the release SHA was built with `python -m build`.
Both files passed `python -m twine check --strict dist\*`. The maintainer uploaded
the same two files to TestPyPI and then PyPI. Commands below use relative paths
to the build environment and verified files. No credentials are included.

```powershell
Get-FileHash dist\* -Algorithm SHA256
.venv\Scripts\python -m twine upload --repository testpypi --username __token__ dist\effectonce-0.1.0-py3-none-any.whl dist\effectonce-0.1.0.tar.gz
.venv\Scripts\python -m twine upload --repository pypi --username __token__ dist\effectonce-0.1.0-py3-none-any.whl dist\effectonce-0.1.0.tar.gz
```

Downloaded both distributions from the [TestPyPI JSON API](https://test.pypi.org/pypi/effectonce/0.1.0/json)
and the [PyPI JSON API](https://pypi.org/pypi/effectonce/0.1.0/json).
All four downloads matched the local build record, the files in `dist` and the
digests from the respective index. All four passed strict Twine validation.

| File | TestPyPI UTC | PyPI UTC | Bytes | SHA-256 |
|---|---|---|---:|---|
| `effectonce-0.1.0-py3-none-any.whl` | 10:30:14 | 10:35:31 | 57,770 | `f7393de96ec11cda752ce376fa1f8fb9bc7748ed411ecdf67ab211f954e81349` |
| `effectonce-0.1.0.tar.gz` | 10:30:16 | 10:35:35 | 107,420 | `54a20f559f5f08075d1445165da881a1520337cce99a7dac436f6a78b3e0e227` |

Both project pages listed 0.1.0, Python >=3.10, MIT and pydantic>=2.5.
Their descriptions matched the release README after normalizing whitespace.
The distribution metadata captures the pre-publication README. The current
branch records the completed release.

### Fresh installation checks

Windows, Python 3.10. Each index had its own empty verification directory
containing the two verified downloads. `$root` refers to the release checkout.
The smoke script uses an empty temporary directory without a copied scenario file.

**TestPyPI wheel**

```powershell
python -m venv wheel
$py=(Resolve-Path wheel\Scripts\python.exe).Path
& $py -m pip --isolated --disable-pip-version-check install --quiet --index-url https://pypi.org/simple/ "pydantic>=2.5"
& $py -m pip --isolated --disable-pip-version-check install --no-cache-dir --index-url https://test.pypi.org/simple/ --no-deps --only-binary=:all: --report wheel-install.json effectonce==0.1.0
```

**Production PyPI wheel**

```powershell
python -m venv wheel
$py=(Resolve-Path wheel\Scripts\python.exe).Path
& $py -m pip --isolated --disable-pip-version-check install --no-cache-dir --index-url https://pypi.org/simple/ --report wheel-install.json effectonce==0.1.0
```

**Checks repeated for each wheel and its corresponding source archive**

```powershell
& $py -m pip check
& $py -I "$root\tests\smoke_install.py"
& $py -I -m effectonce run --policy guard
& $py -I -m effectonce replay "$root\benchmarks\published\live-batch\traces"
tar -xzf effectonce-0.1.0.tar.gz
python -m venv sdist
$py=(Resolve-Path sdist\Scripts\python.exe).Path
& $py -m pip --isolated --disable-pip-version-check install --no-cache-dir --index-url https://pypi.org/simple/ --quiet .\effectonce-0.1.0.tar.gz "pytest>=8"
& $py -m pip check
& $py -I "$root\tests\smoke_install.py"
Set-Location effectonce-0.1.0
& $py -m pytest -o pythonpath= --tb=short
& $py -m pytest -o pythonpath= examples/plain_pytest_fixture.py
& $py -I examples/provider_shape.py
```

- Both pip installation reports confirmed the expected wheel URL and hash.
  All four environments loaded 0.1.0 from site-packages and passed `pip check`.
- All four smoke runs passed. Help exited 0. R03 naive showed two effects and
  `FAILED CHECKS` (run/report 1/1). R03 guard showed one effect and a reused
  receipt (run/report 0/0). R08 guard passed with two effects (exit 0).
- Both wheels passed 8/8 guard cases. Both reproduced 120/120 recorded traces
  with 120/120 verdict matches offline.
- TestPyPI source install → 156 passed in 14.64s. PyPI source install → 156
  passed in 14.53s. Both passed the two plain pytest examples and provider
  redaction check.

### Public tag and release

```powershell
git tag -a v0.1.0 8d948f45529594b3b6ccf35d0e90a58c7455095a -m "EffectOnce v0.1.0"
git push origin refs/tags/v0.1.0:refs/tags/v0.1.0
```

The published release was confirmed through GitHub's public API at 10:39 UTC
as a full release. A fresh `git clone --branch v0.1.0 --depth 1` resolved to
the build commit. An editable install from that clone reproduced the
[demo commands](DEMO.md), including the expected R03 failure and pass, R08
control and 120/120 offline replay. This was a rehearsal. The recording,
external tester sessions and timed stranger issue remain pending.
