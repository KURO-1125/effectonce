# Differentiation and CI (roadmap 5.6)

Status: comparison drafted and CI workflow added; **external tools were not installed or
run**. The GitHub Actions matrix ran on 2026-12-30: both initial runs on `fca7e46` failed
one of six jobs in a fresh-SQLite startup race, fixed in `8cac574`; the rerun at `8cac574`
passed **6/6 jobs** (run
[52714995027](https://github.com/KURO-1125/effectonce/actions/runs/52714995027)). Public
facts below were checked on 2026-12-29.

## Setup and dependencies

| Tool | What it is | Setup minutes | Dependencies |
|---|---|---|---|
| **EffectOnce** (this repo) | Installable Python guard + local fault harness for refund-shaped tool calls | **Measured:** 0.6 min editable, 0.4 min wheel (2026-12-29, earlier commits; quickstart install unchanged) | Python 3.10+; `pydantic>=2.5`; `pytest>=8` for dev; stdlib SQLite; no server, network or model for scripted runs |
| **Existing ReplayLab** ([replaylab.symblee.io](https://replaylab.symblee.io/)) | Captures provider/tool boundaries into local capsules, replays them without live provider calls and generates pytest provider replay guards | **Untested** — not installed or timed | **Untested** — public page shows Python apps, `uv run replaylab ...`, startup instrumentation, local store and optional BYOK diagnosis; dependency list not verified |
| **LIMBO** ([arXiv:2609.29095](https://arxiv.org/abs/2609.29095)) | Research benchmark of six services, twelve fault modes and a ground-truth ledger of committed effects across models, harnesses and tool contracts | **Untested** — no installable artifact was listed on the abstract page checked 2026-12-29 | **Untested** — research sandbox; code/dependency list not verified |
| **RecoveryBench** ([PyPI 0.1.0](https://pypi.org/project/recoverybench/), [GitHub](https://github.com/jenilprajapati777/recoverybench)) | Local-first fault injection, append-only effect ledger and recovery evaluator for tool-using agents | **Untested** — not installed or timed | **Documented:** Python >=3.11; `pip install recoverybench`; optional `langgraph` extra; Docker required for isolated container mode (trusted in-process mode works without Docker); exact transitive deps not verified |
| **Plain pytest fixture** ([examples/plain_pytest_fixture.py](../examples/plain_pytest_fixture.py)) | Hand-written fake gateway + assertions for one lost-response refund case | **No package install:** ~50-line example, no extra deps beyond pytest; local test run measured below; adapting it to a real provider not timed | `pytest` only (already in EffectOnce's dev extra) |

## What each catches

| Tool | Catches | Does not cover / caveats |
|---|---|---|
| **EffectOnce** | Lost response after commit (read-back by key), timeout before commit, 429/503 same-key retry, stale read, late commit, duplicate delivery/ack, partial batch, unauthorized intents, same-key changed args, wrong-target/mismatched receipts, over-budget retries and forged callbacks; grades committed effects and claims; offline trace replay and single-file HTML report with unresolved/incomplete states | In-process provider double plus one local HTTP stub; no real payment SDK; provider must honor idempotency keys and key lookup; `authorized` is trusted input; local SQLite ledger is not multi-host or tamper-proof; no hosted service |
| **Existing ReplayLab** | Per public docs: captures LLM/HTTP/framework boundaries, deterministic local replay, comparison/diagnosis and generated pytest provider replay guards; aims at regression drift across providers and agent frameworks | Public page focuses on capture/replay/regression, not a committed-effect ledger, idempotency-key guard, read-back reconciliation or unresolved outcome. **Not tested by us**; do not assume overlap or superiority either way. Name collision only; no affiliation. |
| **LIMBO** | Per abstract: grades episodes against a ledger of committed effects under twelve fault modes including late commits, redelivery and partial batches; reports idempotency keys cut duplicate rate 28% → 4%, and agents reported success in 90% of duplicate episodes | Research benchmark across models/harnesses, not an installable guard for your app. **Not tested by us**; our local numbers are separate evidence, not a reproduction of LIMBO. |
| **RecoveryBench** | Per PyPI docs: six deterministic faults (timeout after/before commit, duplicate delivery, 429, transient 500, malformed response), append-only effect ledger, duplicate/missing side-effect checks, idempotency-key stability, retry budget, unknown-outcome and false-success checks, HTML/JSON/JUnit reports and optional container isolation | Strong direct overlap. **Not tested by us**; docs list broader features than EffectOnce today (Docker isolation, JUnit, LangGraph adapter). EffectOnce targets Python 3.10+ with fewer dependencies and adds a provider-shaped HTTP example, adversarial named paths and offline trace replay. Evaluate on your workflow before choosing. |
| **Plain pytest fixture** | Catches whatever you explicitly simulate and assert: the demo catches the naive two-effect duplicate and shows a stable key leaving one effect with ~50 lines of code | No intent ledger, write-ahead attempts, read-back/reconciliation state machine, fault matrix, attempt budget, crash recovery, callback handling, trace replay, CLI or report. Each new fault/scenario and assertion is bespoke test code you maintain. For one simple scenario, plain pytest already catches the duplicate. |

## Honest position

- **ReplayLab** (existing) and **EffectOnce** solve adjacent problems: replay/regression
  versus preventing and grading duplicate side effects. They can be used together.
- **RecoveryBench** is the closest direct alternative; no head-to-head benchmark was run.
  The comparison above is from its published PyPI page, not from executing it.
- **LIMBO** is prior art for the problem and grading method; cite it, do not claim to
  replace it.
- **Plain pytest** is the real baseline to beat. It can cover one refund scenario cheaply.
  EffectOnce is worth its dependency only if the reusable guard state machine, fault
  matrix, adversarial paths, replay and report save more time than they add.

## CI workflow

Added [.github/workflows/ci.yml](../.github/workflows/ci.yml): Python `3.10`, `3.11` and
`3.12` on `ubuntu-latest` and `windows-latest` (`fail-fast: false`), running:

1. `python -m pip install -e ".[dev]"`
2. `python -m pytest`
3. `python -m pytest examples/plain_pytest_fixture.py`
4. `python -m effectonce run --policy guard`
5. `python -m effectonce replay benchmarks/published/live-batch/traces`
6. `python examples/provider_shape.py`

Local equivalents were run on Windows with Python 3.10.10 (the only local Python in the
3.10–3.12 matrix; 3.14 is also installed but outside the matrix):

- `python -m pytest` → `149 passed in 13.51s` (before the CI fix); `149 passed in 13.68s`
  after `8cac574` on the same laptop
- `python -m pytest examples/plain_pytest_fixture.py` → `2 passed in 0.03s`
- `python -m effectonce run --policy guard` → `8/8 cases passed under policy guard.`
- `python -m effectonce replay benchmarks/published/live-batch/traces` →
  `120/120 traces replayed identically; verdict matches 120/120.`
- `python examples/provider_shape.py` → `redaction check: passed` (exit 0)

**The GitHub Actions matrix is green** at commit `8cac574` on 2026-12-30: run
[52714995027](https://github.com/KURO-1125/effectonce/actions/runs/52714995027) completed
with `success` and all six jobs (`ubuntu-latest` and `windows-latest` × Python `3.10`,
`3.11`, `3.12`) passed. The first two runs, on `fca7e46` (branch `main` and tag
`v0.1.0-rc`), each passed 5/6 jobs and failed one (Ubuntu/Python 3.12 and Windows/Python
3.10 respectively) with `sqlite3.OperationalError: database is locked` while the two
concurrency-test processes initialised a fresh SQLite file with
`PRAGMA journal_mode = WAL`. That startup race was fixed in `8cac574` with a short retry
(ledger and test provider); the guard invariant was unchanged. Roadmap 5.6 is marked `[x]`.

## Sources

- Existing ReplayLab homepage: <https://replaylab.symblee.io/> (fetched 2026-12-29)
- RecoveryBench PyPI: <https://pypi.org/project/recoverybench/> (fetched 2026-12-29)
- LIMBO paper abstract: <https://arxiv.org/abs/2609.29095> (fetched 2026-12-29)
