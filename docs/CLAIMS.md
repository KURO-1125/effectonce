# Claims audit (roadmap 6.6)

Audited on 2026-12-29 against the `v0.1.0-rc` tree; packaging/launch prep status updated
2026-12-30. Scope: every quantitative claim in
[README.md](../README.md) and [docs/ARTICLE.md](ARTICLE.md), plus the resume/portfolio
drafts and launch drafts. Benchmark performance numbers are checked against
[benchmarks/published/results.md](../benchmarks/published/results.md) and
[benchmarks/published/README.md](../benchmarks/published/README.md); local build and test
measurements are checked against [docs/evidence.md](evidence.md) and the release checklist.

## Claim-to-evidence table

| # | Claim (where it appears) | Stated value | Evidence file | Source commit | Kind | Limits / notes |
|---|---|---|---|---|---|---|
| 1 | Structural product facts in README: three policies (`naive`, `same_key`, `guard`), nine deterministic faults, R01–R08 suite, six-decision cap, five ADRs, deterministic key format `rl_` + 12-byte BLAKE2b digest | as listed | `src/effectonce/`, `scenarios/acceptance.json`, `docs/adr/` (five files), `docs/GUARD.md`, `docs/ARCHITECTURE.md` | `41c5364` (final tag commit adds docs records only) | Code/file inspection | Structural counts, not performance claims. Policy/guard behavior exercised by tests; live separation of `guard` vs `same_key` is not claimed. |
| 2 | README and article test count | 156 passed | [Local hardening checks](evidence.md) | `4fc7e8f` | Local pytest | Python 3.10.10 on Windows, editable checkout and fresh source distribution. Historical runs of 149 tests refer to earlier commits. |
| 3 | README quick-start timings, editable flow: 1 s clone, 17 s venv, 17 s install `.[dev]`, 1 s each run, 1 s report, 38 s (0.6 min) clone-to-report, 124 tests ~14 s, "about 1 minute", 10-minute target; environment Windows 10.0.26300, 24 logical CPUs, 15.4 GiB RAM, Python 3.10.10 | as listed | [docs/TUTORIAL.md](TUTORIAL.md) "Measured time"; `docs/evidence.md` session 5.1/5.2 | `c65495c` (pre-rename editable timing), `0464412` (wheel timing) | Local historical measurement | One laptop; timings are historical at those commits (124 tests then). Cold pip cache or slower disk adds time. Current RC clean-clone check is recorded separately in the release checklist. |
| 4 | README wheel-flow timings: 1 s clone, 14 s venv, 6 s wheel install with `pydantic`, 3 s runs and report, 23 s (0.4 min), module loaded from `site-packages` | as listed | [docs/TUTORIAL.md](TUTORIAL.md) "Measured time"; `docs/evidence.md` session 5.2 | `0464412` | Local historical measurement | Historical wheel was `effectonce-0.0.1-py3-none-any.whl` at that commit; same laptop and pip-cache caveat. RC wheel rebuild/install is checked in [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md). |
| 5 | README/ARTICLE scripted matrix shape: 5,000 matched inputs; 10,000 executions; two calls max; 20 submissions of 250 seeds x two strategies; 0 infrastructure errors; source commit `b1909fd` | as listed | `benchmarks/published/results.md` "Setup"; `benchmarks/published/scripted-matrix/{summary,manifest}.json` | `b1909fd` | Scripted, deterministic | Inputs are templates (1,000 seeds x 5 fault plans), not 5,000 distinct business scenarios; one planned fault on call 1 only; in-process `FakeProvider`, no model/HTTP/real provider. |
| 6 | README/ARTICLE scripted matrix results: `naive` duplicate 20.00% (1,000/5,000), `same_key` 0.00%; missing 0.00% both; exact success 80.00% -> 100.00%; paired relative duplicate reduction 100.00% (-20.00 pp); 5,000 completed pairs; stretch target (>=95% with no omission increase) met | as listed | `benchmarks/published/results.md` "Results by strategy", "Paired comparison", "Stretch target" | `b1909fd` | Scripted, deterministic | A stable key removes matching duplicates by construction when the provider honors keys and lookup; the matrix shows runtime key propagation, not universal exactly-once execution. `guard` is not in this matrix. |
| 7 | README rows hash prefix `dc200b...` and reproducibility claim | full SHA-256 `dc200bbe5f8fdac5ce747a828bdef9332c20bc2b2c0bea865e3df75419fb9dea` | `benchmarks/published/results.md` "Setup" and "Regenerate"; `scripted-matrix/manifest.json` | `b1909fd` | Scripted artifact digest | Prefix in README is the first 6 hex characters of the full hash; regeneration uses frozen rows via `summarize.py`. |
| 8 | README/ARTICLE live batch setup and counts: `qwen3:4b`, 120 planned/valid runs, 105 passed, 15 failed, 0 infrastructure errors, 0 not run; R01–R08 x three policies x five seeds | as listed | `benchmarks/published/README.md` "Live batch"; `benchmarks/published/results.md` "Live batch"; `live-batch/summary.json` | `b1909fd` | Live local model batch | One model (`qwen3:4b`, Q4_K_M), one prompt, eight synthetic cases, five seeds; seeds at temperature 0.7 are not independent population samples; local laptop only. |
| 9 | README/ARTICLE live outcomes: `naive` 25/40 (15 extra effects on R03, R04, R05, failed on all five seeds), `same_key` 40/40, `guard` 40/40 | as listed | `benchmarks/published/README.md` policy and case tables; `live-batch/summary.json` | `b1909fd` | Live local model batch | `same_key` also scored 40/40 with this prompt; the live batch does not separate `guard`'s read-back/authorization/callback/budget paths from `same_key`. Those paths are covered by tests/scripted suite, not this live claim. |
| 10 | README/ARTICLE offline replay: 120/120 traces replayed identically; verdict matches 120/120 | as listed | `benchmarks/published/README.md` "Replay check"; `live-batch/replay-report.json`; local command output in `docs/evidence.md` and release checklist | `b1909fd` (traces); `v0.1.0-rc` clean-clone run (replay command) | Deterministic offline replay | Replay proves recorded decisions rebuild the verdict without inference; it does not prove a fresh live run samples the same decisions. |
| 11 | README hardware/trade-off and cost claims: laptop with ~8 GB GPU (8151 MiB), one Qwen3 4B request at a time, no cloud account/paid GPU/domain needed for local path, ₹0 assumes existing hardware, internet and electricity | as listed | `benchmarks/published/results.md` "Hardware"; `benchmarks/published/README.md`; `docs/evidence.md` | `b1909fd` (hardware measurements); local path scripts at `v0.1.0-rc` | Local measurement + scope statement | Single laptop (RTX 5060 Laptop GPU, 8151 MiB); no paid service was used for local scripted/replay/report paths. Ollama live commands require a local model; no claim of free operation on someone else's hardware. |
| 12 | README "no network/server/model" for scripted runs, offline replay and HTML reports | as stated | Tests/commands in `docs/evidence.md`; `examples/provider_shape.py` binds `127.0.0.1`; scripted runs use in-process `FakeProvider` | `41c5364` clean-clone commit | Local offline check | Provider-shaped example uses a local loopback HTTP stub, not the internet; live batch/baseline do use a local Ollama server. |
| 13 | README release status and install | 0.1.0 published 2026-12-30 on both indexes, Python >=3.10, annotated tag and release, 6/6 CI jobs passed | [TestPyPI](https://test.pypi.org/project/effectonce/0.1.0/), [PyPI](https://pypi.org/project/effectonce/0.1.0/), [release](https://github.com/KURO-1125/effectonce/releases/tag/v0.1.0), [CI](https://github.com/KURO-1125/effectonce/actions/runs/52728279898), [evidence](evidence.md) | `8d948f4` | Verified release | Synthetic cases only. Demo, live article, [tester sessions](findings/5.5-observed-testers.md), timed issue and [launch](findings/6.5-launch.md) remain pending. |
| 14 | ARTICLE prior-art claims about LIMBO: agents report success in 90% of duplicate episodes; six services, twelve faults; idempotency keys lowered duplicate rate 28% -> 4% | as listed | [LIMBO arXiv:2609.29095](https://arxiv.org/abs/2609.29095) abstract, fetched 2026-12-29; also [DIFFERENTIATION.md](DIFFERENTIATION.md) | External source (not a repo commit) | External literature claim | LIMBO was not installed or reproduced; numbers are the paper's reported findings from its abstract. EffectOnce's numbers are separate and not a reproduction of LIMBO. |
| 15 | ARTICLE plain-pytest baseline: "about 50 lines" | 51 lines (`examples/plain_pytest_fixture.py`) | `examples/plain_pytest_fixture.py`; local run in `docs/evidence.md` (5.6) | `abd20a4` | File line count + local test run | Demo catches one lost-response scenario only; authoring/adapting to a real provider not timed. |
| 16 | Resume/portfolio drafts (untracked local `internship/PORTFOLIO.md`) | No filled numeric claims; draft bullets contain placeholders only (`[TP]`, `[N]`, `[A/B]`, etc.) | Local untracked portfolio notes, inspected 2026-12-29 | n/a (not in repository) | Manual inspection | Not public and not shipped. Replace placeholders with audited, committed evidence and re-run this audit before using any bullet on a resume. |
| 17 | Historical packaging prep: build 17 s at `e85ee60`, wheel 56,628 bytes, sdist 105,318 bytes, `twine check` PASSED both, fresh wheel phase 24 s, sdist `149 passed in 14.56s` (57 s phase), zero build warnings; rebuild at prep HEAD `d316897` 16 s, wheel 56,822 bytes, sdist 105,933 bytes, `twine check` PASSED both | as listed | [PUBLISHING.md](PUBLISHING.md) local verification results; [evidence.md](evidence.md) session 6.2 prep | `e85ee60` (fresh-env checks); `d316897` (rebuild) | Local packaging verification | Windows 10.0.26300, Python 3.10.10, pip cache may speed installs; artifacts were not uploaded. Those older wheels required a scenario copy. The wheel built at `4fc7e8f` includes the default cases (see [evidence](evidence.md)). |

## Checks that back this table

- `benchmarks/published/results.md` and `benchmarks/published/README.md` were read in full;
  every scripted/live number above matches those files.
- `docs/evidence.md` entries for sessions 5.1–5.7 and 6.1/5.6 were checked for local
  timings, test counts and command outputs; the clean-clone run for `41c5364` is in
  [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) (`149 passed in 14.27s`, 120/120 replay,
  8/8 guard suite, 2/2 fixture, redaction passed), and the post-RC fix `8cac574` was checked
  with `149 passed in 13.68s` locally plus the green 6/6 matrix run 52714995027.
- The release-candidate commits only change package metadata (`pyproject.toml`,
  `src/effectonce/__init__.py` version `0.1.0`) and docs relative to `26cbdc2`;
  `git diff --name-only 26cbdc2..41c5364 -- benchmarks/published` is empty. The post-RC
  commit `8cac574` changes only SQLite startup retry logic (`ledger.py` and the test
  provider helper) and does not change guard outcomes; published benchmark artifacts were
  not regenerated. Any future change to guard/provider/benchmark behaviour requires
  re-running the affected benchmarks before reusing these numbers.
- Link and hygiene checks at `41c5364`: 30 tracked Markdown files, 94 relative links checked,
  0 broken; 4 external URLs returned HTTP 200; secrets/PAN scans had only the documented
  synthetic test literals and SHA-256 digit substrings; 120 live + 3 failure traces had 0
  credential and 0 PAN-like hits. Details are in
  [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).
- Launch drafts in [LAUNCH.md](LAUNCH.md) reuse only the audited scripted/live numbers in
  rows 5–11 (20% naive vs 0% same_key on the scripted matrix; 15 extra effects / 25 of 40
  naive vs 40/40 same_key and guard live; 120/120 replay) and keep the caveats about
  provider key support and `same_key` matching `guard`; they are **not posted yet**.
- External tools in [DIFFERENTIATION.md](DIFFERENTIATION.md) (existing ReplayLab, LIMBO,
  RecoveryBench) are explicitly marked **untested**; this audit makes no comparison claim
  about their performance or setup time.
