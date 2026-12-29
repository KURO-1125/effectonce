# Published results · Week 3 · 2026-12-29

All numbers below come from local synthetic services on one laptop. Nothing here is a claim about a real
payment provider, production traffic or customer losses.

## Commands

```bash
# 1. structured-output baseline (10 warm runs, seeded 1..10)
.venv/Scripts/python -m effectonce baseline --model qwen3:4b --runs 10 --out benchmarks/model_baseline.json

# 2. live batch: R01-R08 x 3 policies x 5 seeds = 120 runs, every trace saved
.venv/Scripts/python -m effectonce live-batch --model qwen3:4b --out-dir benchmarks/live-batch --seeds 1,2,3,4,5

# 3. offline replay of every published trace (model server not used)
.venv/Scripts/python -m effectonce replay benchmarks/published/live-batch/traces

# 4. rebuild this folder from the raw run outputs
.venv/Scripts/python benchmarks/export_published.py
```

## Live batch · qwen3:4b

- Model digest: `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7` (modified 2026-12-29T22:45:54.1369815+05:30)
- Ollama 0.15.6 at http://127.0.0.1:11434; think=False; keep_alive=10m; options={"temperature": 0.7, "top_k": 20, "top_p": 0.8}; format=json_schema (Decision)
- Hardware: Windows-10-10.0.26300-SP0 on AMD64; GPU: NVIDIA GeForce RTX 5060 Laptop GPU (8151 MiB, driver 610.91)
- Cases: R01, R02, R03, R04, R05, R06, R07, R08; policies: naive, same_key, guard; seeds: [1, 2, 3, 4, 5]; max_decisions=6; max_attempts=3
- Runs: planned 120, attempted 120, valid 120, passed 105, failed 15, infrastructure errors 0, not run 0
- Traces saved: 120 under `traces/`
- Model calls: 315

| Policy | Planned | Valid | Passed | Failed | Infra errors | Not run | Pass rate (valid) | Extra effects | Missing effects | Invalid output | Decision cap |
|---|---|---|---|---|---|---|---|---|---|---|---|
| naive | 40 | 40 | 25 | 15 | 0 | 0 | 25/40 (62.5%) | 15 | 0 | 0 | 0 |
| same_key | 40 | 40 | 40 | 0 | 0 | 0 | 40/40 (100.0%) | 0 | 0 | 0 | 0 |
| guard | 40 | 40 | 40 | 0 | 0 | 0 | 40/40 (100.0%) | 0 | 0 | 0 | 0 |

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

Delivery statuses across valid runs: finished 150, invalid_output 0, unknown_intent 0, policy_violation 0, decision_cap 0.

### Replay check

`python -m effectonce replay benchmarks/published/live-batch/traces` → **120/120 traces replayed identically; verdict matches 120/120**. Replay reads only the
recorded decisions, re-parses them, reapplies the case faults and key policy against a fresh ledger and checks the
visible history before each decision; it stops at the first divergence. See `live-batch/replay-report.json`.

### What failed and why it matters

- `naive` passed 25/40 valid runs and failed R03, R04 and R05 on every seed: 15 extra committed effects in total. After a lost response or a duplicate delivery it sent a second write with a new key; the model still claimed `success`. Representative traces are in `live-batch/failures/`.
- `same_key` and `guard` both passed 40/40 and 40/40. With this prompt the model retries with `write`, so a stable key alone already prevents the duplicate; `guard` adds read-back, authorization, callback reconciliation and an attempt budget, which this model/prompt pair did not need to separate it from `same_key`.
- R07 passed for `naive` as well because the model itself replied `reject` when approval was not on file. The guard's authorization check is exercised with a scripted model in `tests/test_live.py` and `tests/test_guard.py`, not by this live batch.
- Runtime work behind those numbers: `naive` 60 provider calls and 0 lookups over 110 decisions; `same_key` 60 calls and 0 lookups over 110 decisions; `guard` 50 calls and 15 lookups over 95 decisions. The guard resolves ambiguous outcomes by read-back and answers a duplicate delivery from its ledger without calling the provider.
- No invalid JSON, unknown intent, policy violation, decision cap or infrastructure error occurred in these 120 runs.

### Honest limits

- One model (`qwen3:4b`, Q4_K_M), one prompt (hash in `manifest.json`), eight synthetic cases, five seeds. Seeds at temperature 0.7 are not independent samples of a population.
- The system prompt gives an explicit per-observation decision procedure so the 4B model operates the interface reliably; this measures runtime key policies under a fixed model policy, not open-ended agent quality.
- During development the model garbled the intent ID after the first observation (`R0:1-I1`) until the observation message restated `Request intent_id:` before the observation payload. That earlier failed attempt is not published; the prompt hash identifies the exact prompt used.
- Replay proves the verdict can be rebuilt from recorded decisions without inference. It does not prove that a fresh live run would sample the same decisions.
- Counts: planned 120, valid 120, passed 105, failed 15, infrastructure errors 0, not run 0. No claim is made from incomplete runs (none here).

## Model baseline

- Model digest: `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7` (modified 2026-12-29T22:45:54.1369815+05:30)
- Details: {"families": ["qwen3"], "family": "qwen3", "format": "gguf", "parameter_size": "4.0B", "parent_model": "", "quantization_level": "Q4_K_M"}
- Ollama 0.15.6 at http://127.0.0.1:11434; think=False; keep_alive=10m
- Options: {"temperature": 0.7, "top_k": 20, "top_p": 0.8}; format=json_schema (BaselineDecision)
- Hardware: Windows-10-10.0.26300-SP0 on AMD64; CPU Intel64 Family 6 Model 198 Stepping 2, GenuineIntel; 24 logical CPUs; 15.4 GiB RAM; GPU: NVIDIA GeForce RTX 5060 Laptop GPU (8151 MiB, driver 610.91)
- Loaded memory after runs: total 3517133952 B; VRAM 3517133952 B; CPU offload 0 B (100.0% on GPU)
- Warmup calls: 1; measured runs: 10

| Outcome | Count |
|---|---|
| ok, matches expected | 10 |
| ok, wrong values | 0 |
| invalid JSON | 0 |
| JSON but schema-invalid | 0 |

Warm wall latency: p50 835.68 ms, p95 888.8 ms, min 772.63 ms, max 888.8 ms, mean 833.54 ms. Max thinking chars: 0.

| Run | Seed | Wall ms | Tokens out | Outcome |
|---|---|---|---|---|
| 1 | 1 | 836.82 | 46 | ok_matches |
| 2 | 2 | 864.66 | 46 | ok_matches |
| 3 | 3 | 888.8 | 46 | ok_matches |
| 4 | 4 | 835.68 | 46 | ok_matches |
| 5 | 5 | 772.63 | 46 | ok_matches |
| 6 | 6 | 851.22 | 46 | ok_matches |
| 7 | 7 | 791.35 | 46 | ok_matches |
| 8 | 8 | 832.18 | 46 | ok_matches |
| 9 | 9 | 868.21 | 46 | ok_matches |
| 10 | 10 | 793.82 | 46 | ok_matches |

## Concurrency (session 3.6)

- `tests/test_concurrency.py` submits the same authorized intent from two guard workers at the same instant:
  10 rounds with two threads sharing one in-process provider and a SQLite file ledger, plus 3 rounds with two OS
  processes sharing one SQLite-backed provider test double and one ledger file. Every round committed exactly one
  effect with the same deterministic key and one resolved outcome per worker.
- The cross-process test relies on provider-side idempotency keyed by `derive_key(intent_id)` and on SQLite's
  write locking. The process-shared provider is a test double; no cross-process fake provider ships in `src/`.

## Files

```text
model-baseline/
  manifest.json      model digest, hardware, options, summary hash
  summary.json       raw baseline report (10 measured runs + warmup)
live-batch/
  manifest.json      model digest, prompt/schema hashes, suite hash, counts, per-file SHA-256
  runs.jsonl         one row per requested run (completed / infrastructure_error / not_run)
  summary.json       full batch report, including per-policy and per-case breakdowns
  replay-report.json offline replay result for every trace
  traces/            120 live traces (visible observations, raw model decisions, faults, case, result)
  failures/          first failing trace per failing case and policy (naive R03, R04, R05)
scripted-matrix/     Week 4 scripted Experiment B rows, summary and manifest (written by summarize.py)
results.md           cross-experiment results page; starts with the scripted matrix, then Week 3
README.md            this file
```
