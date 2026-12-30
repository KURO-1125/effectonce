# Changelog

All notable changes to EffectOnce are recorded here. The package version is `0.1.0`; the
local release-candidate tag is `v0.1.0-rc` (2026-12-29).

**Release status (2026-12-30):** the repository is public at
<https://github.com/KURO-1125/effectonce>; the local release-candidate tag `v0.1.0-rc` points
to `fca7e46`, and `main` adds one post-RC SQLite startup fix (`8cac574`) plus packaging and
documentation prep (`e85ee60` and docs). The package has not been published to TestPyPI or
PyPI. Roadmap 5.5 (observed external testers), 6.1 (stranger under-a-minute issue proof),
6.2 (publish), 6.3 (recorded demo), 6.5 (launch) and 6.7 (retrospective with real-user
feedback) remain open; 5.6 is recorded in [ROADMAP.md](ROADMAP.md).

### Pre-publication fixes (2026-12-30)

- Reserve retries atomically across workers sharing a ledger and preserve confirmed
  receipts when a late timeout arrives.
- Reject mismatched case labels, unknown or missing policies and unreadable trace JSON
  with a trace format error.
- Include the default synthetic suite in the wheel. CI checks both distributions
  and runs the installed CLI in an empty directory.

## [0.1.0] - 2026-12-29 · release candidate `v0.1.0-rc`

### Added

- Installable `effectonce` package and `effectonce` console script with a local-first guard
  and fault harness for refund-shaped side-effecting tool calls.
- Frozen contracts (`Intent`, `Fault`, `RefundCase`, `AcceptanceSuite`, `Verdict`) and a
  keyed `FakeProvider` with nine deterministic faults, including `timeout_after_commit`,
  `stale_read`, `duplicate_ack`, `partial_batch` and `service_unavailable`.
- SQLite intent ledger with write-ahead attempts, unique effects per intent/key and an
  immutable intent fingerprint (`LedgerConflict`).
- `Guard` state machine (`pending` → `in_flight` → `ambiguous` / `resolved` / `failed` /
  `denied` / `unresolved`), deterministic keys (`rl_` + 12-byte BLAKE2b digest), read-back
  before retry, callback reconciliation, attempt budget and named reason constants.
- Adversarial hardening: same-key changed args (`IdempotencyConflict`), wrong-target and
  mismatched receipts (`ReceiptTargetMismatch`, `receipt_target_mismatch`), lost receipts,
  over-budget retries (`attempt_budget_exhausted`) and forged/unauthorized intents
  (`intent_not_authorized`), each with a named error path and tests.
- Policies `naive`, `same_key` and `guard`; R01–R08 acceptance suite; local Ollama adapter
  for `qwen3:4b`; offline trace replay with inference disabled; single-file HTML reports
  with non-pass states (`UNRESOLVED — NOT A PASS`, `INCOMPLETE — NOT A PASS`,
  `REPLAY DIVERGENCE — NOT A PASS`).
- CLI: `python -m effectonce` with `run`, `replay`, `report`, `matrix`, `overhead`,
  `baseline` and `live-batch`.
- Offline provider-shaped HTTP example (`examples/provider_shape.py`) with idempotency
  header, keyed lookup, JSON error bodies and log redaction.
- Plain-pytest baseline (`examples/plain_pytest_fixture.py`) and comparison against existing
  ReplayLab, LIMBO, RecoveryBench and plain pytest (`docs/DIFFERENTIATION.md`); external
  tools are marked untested.
- GitHub Actions workflow (`.github/workflows/ci.yml`) for Python 3.10–3.12 on Ubuntu and
  Windows. At the time of the local RC tag the matrix had not run yet because nothing had
  been pushed.
- Release documentation: tutorial, architecture, guard design, five ADRs, provider example
  guide, adversarial limits, tester protocol/findings template, release checklist, article
  draft, claims audit, publishing procedure, demo beat sheet and retrospective draft.
- Public-repository readiness files: `CONTRIBUTING.md`, `SECURITY.md`, issue templates and
  pull-request template.

### Changed

- Renamed package, import, CLI, schemas and docs from the local working name to EffectOnce;
  MIT license added (session 5.1).
- Package version set to `0.1.0` for the release candidate (session 5.7). Published
  benchmark files remain the frozen artifacts generated from source commit `b1909fd` and
  record environment `effectonce 0.0.1`; they are not hand-edited.
- Hardened `Guard` and ledger receipt validation in session 5.4; 149 tests pass.

### Measured evidence

- Scripted matrix (`benchmarks/published/results.md`, source commit `b1909fd`): 10,000
  executions over 5,000 matched inputs; `naive` duplicate rate 20.00% (1,000/5,000),
  `same_key` 0.00%; missing 0.00% under both; exact success 80.00% → 100.00%; relative
  duplicate reduction 100.00% (-20.00 pp); 0 infrastructure errors. Scripted provider only;
  a stable key removes matching duplicates by construction when the provider honors keys.
- Live batch (`benchmarks/published/README.md`, source commit `b1909fd`): `qwen3:4b`, 120
  runs; `naive` 25/40 (15 extra effects on R03, R04, R05), `same_key` 40/40, `guard` 40/40;
  offline replay 120/120 identical with 120/120 verdict matches. One model, one prompt,
  eight synthetic cases, five seeds.
- Local checks: 149 tests pass; provider example redaction check passes; published live
  traces replay 120/120 offline.

### Limits

- Python only (`>=3.10`); no real payment SDK, real provider, webhook endpoint or
  multi-host ledger was exercised.
- The guard assumes the provider honors idempotency keys and key-addressable lookup (or
  supports read-back reconciliation); `Intent.authorized` is trusted; callbacks are
  unauthenticated; the SQLite ledger is local and not tamper-proof.
- All benchmark inputs are synthetic; nothing here is a claim about production traffic,
  customer losses or universal exactly-once execution.
- At the time of the local RC tag: no observed external tester had run the quickstart, no
  GitHub Actions result existed, and no public demo video or launch existed. See the
  Unreleased section above for the post-RC CI fix.

## Unreleased · on `main` after `v0.1.0-rc`

### Fixed

- SQLite startup now retries briefly when two processes open a fresh ledger or provider
  database at the same instant (`PRAGMA journal_mode = WAL` can return `database is
  locked` without waiting for `busy_timeout`). Found by the first GitHub Actions matrix run
  (Ubuntu, Python 3.12) in the two-process concurrency test; the guard invariant itself was
  unchanged.

### Changed

- PyPI packaging prep (`e85ee60`): `pyproject.toml` now declares the README long
  description, PEP 639 `license = "MIT"`, and project URLs; `MANIFEST.in` includes the
  test-support files, examples, benchmark scripts and `scenarios/acceptance.json` in the
  sdist; README and article links now use absolute public-repository URLs. No package
  runtime behavior changed; wheel and sdist build cleanly and pass `twine check`.

