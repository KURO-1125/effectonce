# EffectOnce

**Can a support agent retry a refund without paying twice?** EffectOnce is a local-first
Python guard and fault harness for side-effecting refund tool calls. It runs refund agents
under three key policies (`naive`, `same_key`, `guard`) against a keyed payment-provider
double, injects deterministic failures (lost responses, late commits, stale reads, 429/503,
duplicate deliveries, partial batches), and grades committed effects and claimed outcomes
from saved traces. Scripted runs, offline replay and HTML reports need no network, server
or model.

## Quick start (clean clone, about 1 minute)

```powershell
git clone https://github.com/KURO-1125/effectonce.git effectonce
cd effectonce
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"

# first failing result: R03 naive pays the refund twice after a lost response (exit 1)
.venv\Scripts\python -m effectonce run --case R03 --policy naive --seed 7

# passing result: the guard reads back by key and commits once (exit 0)
.venv\Scripts\python -m effectonce run --case R03 --policy guard --seed 7

# single-file HTML report (no server); write it beside the trace
.venv\Scripts\python -m effectonce report .effectonce\runs\R03-naive-s7.json
```

The repository is public at <https://github.com/KURO-1125/effectonce>; the clone
destination, package, console script and CLI are `effectonce`. On Git Bash or
Linux/macOS use `.venv/bin/python`. Step-by-step expected output, how to read the report,
exit codes and troubleshooting are in [docs/TUTORIAL.md](https://github.com/KURO-1125/effectonce/blob/main/docs/TUTORIAL.md).

Measured on 2026-12-29 on the development laptop (Windows 10.0.26300, 24 logical CPUs,
15.4 GiB RAM, Python 3.10.10). Editable flow at commit `c65495c` (pre-rename): clone 1 s,
venv 17 s, install `.[dev]` 17 s, each run 1 s, report 1 s — **38 s (0.6 min) from clone to
first interpreted report**; 124 tests, about 14 s. Wheel flow at commit `0464412`
(session 5.2): clone 1 s, venv 14 s, wheel install including `pydantic` 6 s, runs and
report 3 s — **23 s (0.4 min)**, module loaded from `site-packages`, same exit codes. Both
against a ten-minute target; the slowest steps (`venv` and install) are normal Windows
Python/pip overhead and needed no change.

## What's here

| Need | Source |
|---|---|
| Clean clone to first failing-then-passing report, with timings | [docs/TUTORIAL.md](https://github.com/KURO-1125/effectonce/blob/main/docs/TUTORIAL.md) |
| Architecture, module map, failure taxonomy, report statuses | [docs/ARCHITECTURE.md](https://github.com/KURO-1125/effectonce/blob/main/docs/ARCHITECTURE.md) |
| Five ADRs (intent vs key, effects separate from ledger, read-back, unresolved, SQLite) | [docs/adr/](https://github.com/KURO-1125/effectonce/tree/main/docs/adr/) |
| Guard design (one page) | [docs/GUARD.md](https://github.com/KURO-1125/effectonce/blob/main/docs/GUARD.md) |
| Adversarial cases: changed args, wrong target, lost receipt, budget, forged intent | [docs/ADVERSARIAL.md](https://github.com/KURO-1125/effectonce/blob/main/docs/ADVERSARIAL.md) and [tests/test_adversarial.py](https://github.com/KURO-1125/effectonce/blob/main/tests/test_adversarial.py) |
| Differentiation vs existing ReplayLab, LIMBO, RecoveryBench and plain pytest; CI workflow | [docs/DIFFERENTIATION.md](https://github.com/KURO-1125/effectonce/blob/main/docs/DIFFERENTIATION.md) and [.github/workflows/ci.yml](https://github.com/KURO-1125/effectonce/blob/main/.github/workflows/ci.yml) |
| Observed tester protocol and findings log (5.5, awaiting sessions) | [docs/TESTERS.md](https://github.com/KURO-1125/effectonce/blob/main/docs/TESTERS.md) and [docs/findings/5.5-observed-testers.md](https://github.com/KURO-1125/effectonce/blob/main/docs/findings/5.5-observed-testers.md) |
| Offline provider-shaped HTTP stub, SDK adapter and secret redaction | [examples/provider_shape.py](https://github.com/KURO-1125/effectonce/blob/main/examples/provider_shape.py) and [docs/PROVIDER_EXAMPLE.md](https://github.com/KURO-1125/effectonce/blob/main/docs/PROVIDER_EXAMPLE.md) |
| Session log and measured evidence | [docs/evidence.md](https://github.com/KURO-1125/effectonce/blob/main/docs/evidence.md) |
| Published results: 10,000-run scripted matrix, live batch, baseline | [benchmarks/published/results.md](https://github.com/KURO-1125/effectonce/blob/main/benchmarks/published/results.md) and [benchmarks/published/README.md](https://github.com/KURO-1125/effectonce/blob/main/benchmarks/published/README.md) |
| Release candidate checklist, changelog and publishing steps | [docs/RELEASE_CHECKLIST.md](https://github.com/KURO-1125/effectonce/blob/main/docs/RELEASE_CHECKLIST.md), [CHANGELOG.md](https://github.com/KURO-1125/effectonce/blob/main/CHANGELOG.md), [docs/PUBLISHING.md](https://github.com/KURO-1125/effectonce/blob/main/docs/PUBLISHING.md) |
| Contributing, security policy, issue and PR templates | [CONTRIBUTING.md](https://github.com/KURO-1125/effectonce/blob/main/CONTRIBUTING.md), [SECURITY.md](https://github.com/KURO-1125/effectonce/blob/main/SECURITY.md), [.github/ISSUE_TEMPLATE/](https://github.com/KURO-1125/effectonce/tree/main/.github/ISSUE_TEMPLATE/) |
| Technical article draft, claims audit and retrospective draft | [docs/ARTICLE.md](https://github.com/KURO-1125/effectonce/blob/main/docs/ARTICLE.md), [docs/CLAIMS.md](https://github.com/KURO-1125/effectonce/blob/main/docs/CLAIMS.md), [docs/RETROSPECTIVE.md](https://github.com/KURO-1125/effectonce/blob/main/docs/RETROSPECTIVE.md) |
| Launch drafts (Show HN, r/Python, community posts) and response log (not posted yet) | [docs/LAUNCH.md](https://github.com/KURO-1125/effectonce/blob/main/docs/LAUNCH.md) and [docs/findings/6.5-launch.md](https://github.com/KURO-1125/effectonce/blob/main/docs/findings/6.5-launch.md) |
| Demo beat sheet (video and GIF not recorded yet) | [docs/DEMO.md](https://github.com/KURO-1125/effectonce/blob/main/docs/DEMO.md) |
| Six-week roadmap (personal, then open source) | [ROADMAP.md](https://github.com/KURO-1125/effectonce/blob/main/ROADMAP.md) |
| Name gate checks and rename checklist | [docs/NAME.md](https://github.com/KURO-1125/effectonce/blob/main/docs/NAME.md) |
| License (MIT) | [LICENSE](https://github.com/KURO-1125/effectonce/blob/main/LICENSE) |

**Working today** • Installable `effectonce` package (also the console script
`effectonce`): frozen contracts; a keyed `FakeProvider` with nine deterministic faults
including 503 `service_unavailable`; a SQLite intent ledger with write-ahead attempts; the
`Guard`; `naive`, `same_key` and `guard` policies; the R01–R08 acceptance suite; a local
Ollama adapter for `qwen3:4b` with a six-decision cap; offline trace replay with inference
disabled; single-file HTML reports with honest non-pass states (`UNRESOLVED — NOT A PASS`,
`INCOMPLETE — NOT A PASS`, `REPLAY DIVERGENCE — NOT A PASS`); and the CLI
`python -m effectonce` with `run`, `replay`, `report`, `matrix`, `overhead`, `baseline`
and `live-batch`; an offline provider-shaped HTTP example showing an idempotency
header, replay, JSON error bodies and redacted logs (`examples/provider_shape.py`); and
adversarial hardening with named error paths for same-key changed args, wrong-target
receipts, lost receipts, over-budget retries and forged intents. 149 tests pass.

**Measured results (2026-12-29)**

- Scripted matrix (`benchmarks/run.py`, 5,000 matched inputs x `naive`/`same_key` = 10,000
  executions, two calls max, 20 submissions of 250 seeds x 2 strategies, 0 infrastructure
  errors): `naive` duplicate 20.00% (1,000/5,000), `same_key` 0.00%; missing 0.00% under
  both; exact success 80.00% → 100.00%; paired relative duplicate reduction 100.00%
  (-20.00 pp) on 5,000 completed pairs — stretch target (≥ 95% relative reduction with no
  increase in omissions) met, with the caveat that a stable key removes matching duplicates
  by construction in a provider that honors keys. Rows SHA-256 `dc200b…`; regenerating from
  deleted outputs reproduces identical rows and `results.md`. See
  [benchmarks/published/results.md](https://github.com/KURO-1125/effectonce/blob/main/benchmarks/published/results.md).
- Live batch (`qwen3:4b`, 120 runs): `naive` 25/40 (15 extra effects on R03, R04, R05),
  `same_key` 40/40, `guard` 40/40; 120/120 traces replay offline identically with verdict
  matches. See [docs/evidence.md](https://github.com/KURO-1125/effectonce/blob/main/docs/evidence.md) and
  [benchmarks/published/README.md](https://github.com/KURO-1125/effectonce/blob/main/benchmarks/published/README.md).

**Not yet** • The release candidate is tagged `v0.1.0-rc` (package version `0.1.0`) and
the repository is public at <https://github.com/KURO-1125/effectonce> since 2026-12-30
(description, topics, issue/PR templates and contributing/security docs set). The GitHub
Actions matrix passed 6/6 jobs on commit `8cac574` (run
[52714995027](https://github.com/KURO-1125/effectonce/actions/runs/52714995027)); that is a
post-RC SQLite startup-lock fix after a fresh-database race surfaced on the first run, and
the `v0.1.0-rc` tag remains on `fca7e46`. Local prep is in place: clean-clone distributions
build at `e85ee60` and pass `twine check`, fresh wheel/sdist smoke checks pass (see
[docs/PUBLISHING.md](https://github.com/KURO-1125/effectonce/blob/main/docs/PUBLISHING.md)),
and tester invitation/template, verified demo beats and launch drafts are ready. Still
missing: a TestPyPI/PyPI release, a recorded demo video or GIF, launch posts and real-user
feedback (6.2, 6.3, 6.5, 6.7). Observed external tester sessions are pending (5.5; protocol
in [docs/TESTERS.md](https://github.com/KURO-1125/effectonce/blob/main/docs/TESTERS.md), 0
recorded), and a stranger opening a useful issue in under a minute (the 6.1 proof) has not
been tested. No customer, payment or production readiness is claimed.

**Trade-offs** • Runs on the existing 8 GB GPU with one local Qwen3 4B request at a time.
Scripted tests cover scale and live runs cover agent behavior. No cloud account, paid GPU
or domain is needed for the local path. The ₹0 target assumes existing hardware, internet
and electricity.

## Checkpoints

| Session | Decision |
|---|---|
| 1.7 | Does the naive agent produce the duplicate, and is R08's control frozen? |
| 2.7 | Does the guard reach zero duplicates on R01–R08 under every policy? |
| 3.7 | Are live runs, replay and concurrency results recorded with digest and hardware? |
| 4.7 | Can one command reproduce every table, and is a public name chosen? |
| 5.7 | Does one external developer get a correct result unaided? |
| 6.7 | Is the repo public, installable and every claim backed by `benchmarks/published/`? |

## Local working notes (not part of the package)

The original planning kit lives beside the repository as untracked local notes and is not
shipped or linked from a clean clone: product brief (`product/BRIEF.md`), research
(`market-research/RESEARCH.md`), parked commercial playbook (`business/`), old engineering
track (`engineering/`), portfolio notes (`internship/`), `BENCHMARKS.md`, `DESIGN.md`,
`ReplayLab-Guide.html`, `examples/day01.py`, `compose.yaml`, `cloud/` and `db/`. The
tracked file `examples/provider_shape.py` in that folder is part of the repository example;
the rest of `examples/` is local kit material. Keep the
two databases separate: the local lab stores raw synthetic traces; the proposed shared
service receives only explicitly approved counts. Never expose the development Compose
database or default password, and keep pilot records private outside the public code tree.

The six-week roadmap sets the current priorities. The original engineering tasks remain as
implementation detail; their day numbers describe an older track.
