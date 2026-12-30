# Name gate (session 4.7)

Decision date: 2026-12-29. Status: applied in session 5.1 (commit `b1909fd`); the
repository was pushed public on 2026-12-30 to
<https://github.com/KURO-1125/effectonce> (remote `origin`, default branch `main`, tag
`v0.1.0-rc`). The published artifacts were regenerated from `b1909fd`; the local checkout
folder on the build machine is still named `ReplayLab`, while the documented clone
destination, package and CLI are `effectonce`. Nothing in this file is legal or trademark
clearance — it records availability signals checked on the date above. Availability was
not re-checked before the 2026-12-30 push.

## Why rename

`ReplayLab` is the local working name. Another developer tool already uses the name
(https://replaylab.symblee.io/), and the PyPI name has to be unique before the package is
published. The roadmap keeps the local folder as `ReplayLab` until session 5.1; the package,
import name, CLI and schemas change together in that session.

## Shortlist

| Display name | Package / import / CLI | Why it was shortlisted |
|---|---|---|
| **EffectOnce** | `effectonce` | Names the core guarantee directly: one authorized intent commits at most one provider effect. Short, pronounceable, no jargon in the package name, works as a tool and as a test harness. |
| IdemGuard | `idemguard` | Descriptive of an idempotency guard; "idem" is slightly technical for support-ops readers. |
| RetryProof | `retryproof` | Evokes retry safety testing; broader and vaguer, overlaps conceptually with retry libraries. |

## Checks performed (2026-12-29)

Methods: PyPI JSON API (`https://pypi.org/pypi/<name>/json`), GitHub profile/repository
paths, GitHub search API (returned HTTP 403 rate-limit for this shared IP on the day, so
web search and the public handle paths were used instead), Cloudflare DNS JSON API and
registry RDAP endpoints (Verisign for `.com`, Google Registry for `.dev`, Identity Digital
for `.io`). RDAP HTTP 404 means the registry has no registration record for the domain.

| Check | `effectonce` | `idemguard` | `retryproof` |
|---|---|---|---|
| PyPI JSON API | 404 (free) | 404 (free) | 404 (free) |
| PyPI variants (`<name>-py`, `effect-once`, `effect_once`) | 404 (free) | 404 (`idemguard-py`) | 404 (`retryproof-py`) |
| `github.com/<name>` handle page | 404 (no user/org page) | 404 | 404 |
| Web search for an exact-name project | no results | no results | no exact-name project; only generic retry libraries (tenacity, riprova, retrying) |
| `effectonce.com` / `.dev` / `.io` | unregistered (RDAP 404), DNS NXDOMAIN | — | — |
| `idemguard.com` | — | **registered** 2025-12-03, expires 2027-12-03, resolves to 5.135.44.33; `.dev`/`.io` unregistered | — |
| `retryproof.com` / `.dev` / `.io` | — | — | unregistered (RDAP 404), DNS NXDOMAIN |

## Decision

**EffectOnce**, with package, import name and module command `effectonce` (lowercase;
PyPI normalizes to `effectonce`).

- All three checked namespaces are clear: PyPI (including hyphen/underscore variants),
  GitHub handle, and `.com`/`.dev`/`.io` registration records.
- The name states the invariant the tool tests (one effect once) rather than an
  implementation detail, and reads naturally in a sentence ("run EffectOnce before the
  next release").
- `RetryProof` was rejected for being vague and colliding in search with retry libraries;
  `IdemGuard` was rejected because `idemguard.com` is already registered and "idem" is
  jargon for the support-ops audience the tool targets.

Re-check PyPI, GitHub, domains and search right before the first push/registration; a name
being unregistered today is not a reservation.

## Rename checklist (apply in session 5.1)

Every tracked file/string that changes, with the exact spots found by
`git grep -i replaylab` on 2026-12-29:

### Packaging and package directory

- [x] `pyproject.toml`: `name = "replaylab"` → `"effectonce"`; rewrite `description` without
      "(working name)"; add `[project.scripts] effectonce = "effectonce.__main__:main"` if a
      console entry point is wanted alongside `python -m effectonce`.
- [x] Rename `src/replaylab/` → `src/effectonce/`.
- [x] `src/replaylab/__init__.py`: docstring "ReplayLab (working name): ..." → EffectOnce.
- [x] Every import: `import replaylab` / `from replaylab.X import ...` in all
      `src/replaylab/*.py`, `benchmarks/run.py`, `benchmarks/export_published.py`,
      and tests (`tests/concurrency_support.py`, `tests/test_baseline.py`,
      `tests/test_batch.py`, `tests/test_concurrency.py`, `tests/test_contracts.py`,
      `tests/test_guard.py`, `tests/test_ledger.py`, `tests/test_live.py`,
      `tests/test_matrix.py`, `tests/test_ollama.py`, `tests/test_provider.py`,
      `tests/test_report.py`, `tests/test_trace.py`, `tests/test_benchmarks.py`).
- [x] `benchmarks/run.py`: `import replaylab` → `import effectonce`; environment key
      `"replaylab": replaylab.__version__` → `"effectonce": effectonce.__version__`;
      function-local imports from `replaylab.*`.
- [x] `benchmarks/summarize.py`: module load name `replaylab_benchmark_run` (cosmetic) and
      the environment line `replaylab {environment['replaylab']}` in `results.md`.
- [x] Reinstall the editable package in `.venv` (`pip uninstall replaylab` or recreate the
      venv, then `pip install -e ".[dev]"`) so no stale `replaylab` finder remains.

### CLI, paths and schemas

- [x] `src/replaylab/__main__.py`: module docstring `python -m replaylab ...`;
      `prog="replaylab"`; description "Local refund recovery harness (working name)";
      hint `python -m replaylab report <trace>`; default output directory
      `Path(".replaylab") / "runs"` → `.effectonce/runs`; `--out` help string.
- [x] `.gitignore`: `.replaylab/` → `.effectonce/` (delete any local `.replaylab/` state first).
- [x] `src/replaylab/trace.py`: `TRACE_SCHEMA = "replaylab.trace.v1"` →
      `"effectonce.trace.v1"`.
- [x] `src/replaylab/batch.py`: `BATCH_SCHEMA = "replaylab.live_batch.v1"` →
      `"effectonce.live_batch.v1"`.
- [x] `src/replaylab/baseline.py`: `BASELINE_SCHEMA = "replaylab.model_baseline.v1"` →
      `"effectonce.model_baseline.v1"`.
- [x] `benchmarks/run.py`: `"schema": "replaylab.scripted_benchmark.v1"`,
      `"schema": "replaylab.published_manifest.v1"`.
- [x] `benchmarks/export_published.py`: `"schema": "replaylab.published_manifest.v1"` (two
      places), `"schema": "replaylab.replay_report.v1"`, and the `python -m replaylab ...`
      commands and replay line in the generated `README.md`.
- [x] Tests that assert schema literals: `tests/test_trace.py` (`replaylab.trace.v0` and the
      valid-schema cases), `tests/test_report.py` (`replaylab.live_batch.v1`), plus any
      benchmark test referencing schema strings.

### Published artifacts (regenerate, do not hand-edit)

- [x] Checked-in Week 3 artifacts under `benchmarks/published/` contain `replaylab.*` schema
      strings: 120 × `live-batch/traces/*.json` + 3 × `live-batch/failures/*.json`
      (`replaylab.trace.v1`), `live-batch/summary.json` (`replaylab.live_batch.v1`),
      `live-batch/manifest.json` and `model-baseline/manifest.json`
      (`replaylab.published_manifest.v1`), `live-batch/replay-report.json`
      (`replaylab.replay_report.v1`), `model-baseline/summary.json`
      (`replaylab.model_baseline.v1`).
- [x] Plan for 5.1 (recommended, nothing is public yet): rewrite the schema string in the
      raw files (`benchmarks/live-batch/summary.json`, `benchmarks/live-batch/traces/*.json`,
      `benchmarks/model_baseline.json` — all gitignored, present locally), then rebuild with
      `benchmarks/export_published.py --commit <hash>` and
      `benchmarks/run.py --commit <hash>` + `benchmarks/summarize.py`; verify
      `python -m effectonce replay benchmarks/published/live-batch/traces` still reports
      120/120 identical and 120/120 verdict matches. Alternative if raw files are unavailable:
      accept `replaylab.trace.v1` as a legacy alias in `validate_trace` and document it;
      that is less clean than republishing.
- [x] Regenerated by the step above (never edited by hand): `benchmarks/published/README.md`,
      `benchmarks/published/results.md`, `benchmarks/published/scripted-matrix/{summary,manifest}.json`.

### Documentation

- [x] `README.md`: title, no "(working name)", quick-start commands, package/package path
      mentions, "local working name" note, parked kit reference.
- [x] `ROADMAP.md`: lines naming the existing ReplayLab tool (keep — that is the other
      product), the local folder name rule, `.replaylab/ledger.db`, "ReplayLab-Guide.html"
      legacy tracker (keep file name if the file is kept).
- [x] `docs/TUTORIAL.md`: clone folder, every `.venv\Scripts\python -m replaylab ...`
      command, `.replaylab\runs\...` paths, clone URL placeholder.
- [x] `docs/ARCHITECTURE.md`: title sentence, module names, schemas, `.replaylab/` path,
      CLI table (`python -m replaylab`), benchmark snippets.
- [x] `docs/adr/0001`–`0005`: only if they mention the package name (they refer to modules
      like `guard.py`, not the distribution name; check after rename).
- [x] `docs/GUARD.md` and `docs/evidence.md`: any `python -m replaylab` commands, schema
      names or folder paths recorded for Week 4.
- [x] `docs/NAME.md` (this file): change status line to "applied in 5.1 (commit <hash>)".
- [ ] Untracked local kit files that mention the name (not in the package, decide at
      publication): `BENCHMARKS.md`, `DESIGN.md`, `ReplayLab-Guide.html`, `product/`,
      `engineering/`, `business/`, `internship/`, `market-research/`, `examples/`,
      `scenarios/refund.json`, `compose.yaml`, `cloud/`, `db/`. (Session 5.1: left
      untouched; they are local notes and are not shipped or linked from the package.)
- [x] New git remote `origin` and public GitHub repo `KURO-1125/effectonce` created and
      pushed on 2026-12-30 (branch `main`, tag `v0.1.0-rc`).
- [ ] Local folder rename `ReplayLab` → `effectonce` was not done; the local checkout on
      the build machine intentionally keeps the old folder name.

### Verification after rename (5.1)

- [x] `python -m pytest` — all tests pass under the new package name.
- [x] `python -m effectonce run --case R03 --policy naive --seed 7` → exit 1 with
      `effects_match`; `--policy guard` → exit 0.
- [x] `python -m effectonce report .effectonce/runs/R03-naive-s7.json` → HTML + exit 1;
      guard report → exit 0.
- [x] `python -m effectonce replay benchmarks/published/live-batch/traces` → 120/120
      replayed identically, 120/120 verdict matches.
- [x] `python benchmarks/run.py --commit <hash>` then `python benchmarks/summarize.py` →
      same duplicate/missing/exact numbers as the published Week 4 matrix
      (`dc200b…`-equivalent new row hash; results.md tables unchanged).
- [x] `git grep -i replaylab -- ':!benchmarks/published'` was swept on 2026-12-29. Remaining
      hits are only: the ROADMAP references to the other product, the local folder path and
      `ReplayLab-Guide.html` in `README.md`/`docs/TUTORIAL.md`/`ROADMAP.md`, the historical
      entries in `docs/evidence.md`, and this rename record. No package, test, benchmark,
      schema, CLI string or published artifact uses the old name.
