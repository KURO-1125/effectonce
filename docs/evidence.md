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

- Scripted agents only. Live Qwen3 4B runs, replay and three more fault modes (`late_commit`, `duplicate_delivery`, `partial_batch`) are Week 3 work.
- R06 in the suite is modeled as `duplicate_ack` on the first call: commits, returns receipt, then delivers the same receipt again after confirmation. Late-callback reconciliation of an `ambiguous`/`unresolved` intent is covered by unit tests (`test_late_callback_resolves_an_unresolved_intent`), not by a matrix case.
- Sessions 2.2 and 2.5 share one SQLite storage layer: `:memory:` for unit tests and guard runs, file ledger for durability (`test_file_ledger_persists_across_reopen`).
- R01–R08 live in `scenarios/acceptance.json`; `scenarios/refund.json` stays untouched so the day-01 example and its five tests remain as written.
- Duplicate detection counts effects beyond the expected multiset. For R07 the single effect is an unauthorized refund, not a duplicate; the table column says "extra effects" for that reason.
- No claim here about real payment providers: the provider is a stub honoring idempotency keys and key lookup as documented in [GUARD.md](GUARD.md).
