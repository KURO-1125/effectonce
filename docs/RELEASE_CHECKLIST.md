# Release candidate checklist (roadmap 5.7)

Candidate: package version `0.1.0`, local tag `v0.1.0-rc`, date 2026-12-29.
Repository has **no remote** and nothing was pushed. This checklist covers only local
release-candidate checks; public release items remain in Week 6.

## 1. Version and content

- [ ] `pyproject.toml` version, `src/effectonce/__init__.py` `__version__` and the wheel
      filename in `docs/TUTORIAL.md` all agree on `0.1.0`.
- [ ] Changelog added (`CHANGELOG.md`) with measured evidence, limits and release status.
- [ ] Published benchmark artifacts under `benchmarks/published/` are unchanged frozen
      outputs from source commit `b1909fd` (not hand-edited; environment still records
      `effectonce 0.0.1`).
- [ ] No private planning-kit files are tracked; `git status` shows only the release files
      staged/committed, never the untracked kit.

## 2. Clean clone (tracked files only)

Commands run from a fresh temporary directory, cloning the local repository by path/no
untracked files:

```powershell
git clone C:\Users\ydeep\Desktop\ReplayLab effectonce-clean
cd effectonce-clean
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m effectonce run --case R03 --policy naive --seed 7
.venv\Scripts\python -m effectonce run --case R03 --policy guard --seed 7
.venv\Scripts\python -m effectonce report .effectonce\runs\R03-naive-s7.json
.venv\Scripts\python -m pytest
.venv\Scripts\python -m effectonce run --policy guard
.venv\Scripts\python -m effectonce replay benchmarks/published/live-batch/traces
.venv\Scripts\python examples/provider_shape.py
```

- [ ] Clean clone succeeds and contains tracked files only (no `BENCHMARKS.md`, `DESIGN.md`,
      kit folders, `.venv`, `.effectonce`, or private traces).
- [ ] Editable install works; tutorial gives exit `1` for naive R03 and exit `0` for guard
      R03; report renders and exits `1` for naive.
- [ ] Full test suite passes (expected 149 tests) and CI-equivalent commands pass.
- [ ] Wheel build and install in a second fresh environment works; `effectonce` resolves
      from `site-packages` with no repository checkout on `sys.path`; R03 guard smoke test
      exits `0`.

## 3. Secrets scan and private traces

- [ ] Scan tracked files for token/credential patterns (`sk_`/`pk_`/`rk_`, GitHub tokens,
      AWS keys, private keys, password/connection-string assignments). Only documented
      synthetic redaction-test literals in `tests/test_provider_example.py` may match.
- [ ] Scan tracked files for PAN-like digit runs; only documented synthetic test PANs
      (`tests/test_provider_example.py`) and SHA-256 digests may match.
- [ ] Verify local absolute paths/username occurrences are limited to the documented
      local-clone instructions in `README.md`, `docs/TUTORIAL.md`, `docs/TESTERS.md`.
- [ ] Verify published traces are the synthetic benchmark set (120 traces + 3 failure
      traces + manifests/reports) and contain no private customer/pilot data.

## 4. Links

- [ ] Every relative Markdown link in tracked `.md` files resolves to an existing file or
      directory (including the links added in this release).
- [ ] External links recorded with HTTP status; transient bot/rate-limit responses are
      noted rather than hidden.

## 5. Sign-off

- [ ] All checks above filled with actual commands, counts and timings.
- [ ] Local annotated tag `v0.1.0-rc` created on the final checklist commit (not pushed).

## Run results

_To be filled from the clean-clone verification at the release commit._
