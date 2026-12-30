# Release verification

## Public release 0.1.0 · 2026-12-30 (roadmap 6.2)

- [x] Built wheel and source archive from a clean clone of `8d948f4`.
- [x] [Release CI](https://github.com/KURO-1125/effectonce/actions/runs/52728279898) passed all six jobs.
- [x] Verified both [TestPyPI](https://test.pypi.org/project/effectonce/0.1.0/) and
      [PyPI](https://pypi.org/project/effectonce/0.1.0/) downloads against the build
      hashes. Fresh wheels and source installs passed [the recorded checks](evidence.md).
- [x] Published the [annotated tag and release](https://github.com/KURO-1125/effectonce/releases/tag/v0.1.0)
      on the build commit. The release candidate remains on `fca7e46`.

## Historical release candidate checklist (roadmap 5.7)

Candidate: package version `0.1.0`, local annotated tag `v0.1.0-rc`, date 2026-12-29.
At verification time the repository had **no remote** and nothing had been pushed; it was
pushed public at <https://github.com/KURO-1125/effectonce> on 2026-12-30. The tag still
points to `fca7e46`; `main` adds one post-RC SQLite startup-lock fix (`8cac574`) described
in the session 6.1/5.6 entry of [evidence.md](evidence.md).

Clean-clone verification ran against commit `41c5364`. The final tagged commit only records
these results in `docs/RELEASE_CHECKLIST.md`, `docs/evidence.md`, `docs/CLAIMS.md` and
`ROADMAP.md`; package code, tests, workflow and published benchmark artifacts are unchanged
from `41c5364`. Tag `v0.1.0-rc` is created on that final record commit.

## 1. Version and content

- [x] `pyproject.toml` version `0.1.0`, `src/effectonce/__init__.py` `__version__ = "0.1.0"`
      and the wheel filename in `docs/TUTORIAL.md` all agree on `0.1.0`.
- [x] Changelog added (`CHANGELOG.md`) with measured evidence, limits and release status.
- [x] Published benchmark artifacts under `benchmarks/published/` are unchanged frozen
      outputs (`git diff --name-only 26cbdc2..41c5364 -- benchmarks/published` returned 0
      files). They still record source commit `b1909fd` and environment `effectonce 0.0.1`;
      they were not hand-edited.
- [x] Only package metadata changed in source (`pyproject.toml`, `src/effectonce/__init__.py`);
      no private planning-kit files are tracked and the clean clone contains none
      (`untracked_kit_present=0`).

## 2. Clean clone (tracked files only)

Verification command shape (run from a fresh temporary directory, cloning the local
repository by path so untracked kit files are excluded):

```powershell
git clone C:\Users\ydeep\Desktop\ReplayLab effectonce-clean
cd effectonce-clean
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m effectonce run --case R03 --policy naive --seed 7
.venv\Scripts\python -m effectonce run --case R03 --policy guard --seed 7
.venv\Scripts\python -m effectonce report .effectonce\runs\R03-naive-s7.json
.venv\Scripts\python -m pytest
.venv\Scripts\python -m pytest examples\plain_pytest_fixture.py
.venv\Scripts\python -m effectonce run --policy guard
.venv\Scripts\python -m effectonce replay benchmarks\published\live-batch\traces
.venv\Scripts\python examples\provider_shape.py
```

- [x] Clean clone succeeds and contains tracked files only (no `BENCHMARKS.md`, `DESIGN.md`,
      kit folders, `.venv`, `.effectonce`, or private traces).
- [x] Editable install works; tutorial gives exit `1` for naive R03 and exit `0` for guard
      R03; report renders and exits `1` for naive.
- [x] Full test suite passes (149 tests) and all CI-equivalent commands pass.
- [x] Wheel builds as `effectonce-0.1.0-py3-none-any.whl`, installs in a second fresh
      environment, resolves from `site-packages` with `-I` from a directory containing only
      `scenarios/acceptance.json` (no repository checkout on `sys.path`), and passes the
      R03 smoke tests.

### Clean-clone results (commit `41c5364`)

Environment: Windows 10.0.26300, Python 3.10.10, local clone, 2026-12-29.

| Step | Exit | Time | Result |
|---|---:|---:|---|
| `git clone` | 0 | 1 s | no untracked kit files present |
| `python -m venv .venv` | 0 | 13 s | |
| `pip install -e ".[dev]"` | 0 | 24 s | pydantic + pytest installed |
| `effectonce run --case R03 --policy naive --seed 7` | 1 | 1 s | `FAILED CHECKS (effects_match)` |
| `effectonce run --case R03 --policy guard --seed 7` | 0 | 1 s | `PASS (1/1 effects)` |
| `effectonce report .effectonce/runs/R03-naive-s7.json` | 1 | 0 s | 9,531-byte HTML, `FAILED CHECKS` |
| `python -m pytest` | 0 | 15 s | `149 passed in 14.27s` |
| `python -m pytest examples/plain_pytest_fixture.py` | 0 | 1 s | `2 passed in 0.03s` |
| `effectonce run --policy guard` | 0 | 1 s | `8/8 cases passed under policy guard.` |
| `effectonce replay benchmarks/published/live-batch/traces` | 0 | 1 s | `120/120 traces replayed identically; verdict matches 120/120.` |
| `python examples/provider_shape.py` | 0 | 1 s | `redaction check: passed` |

`git status --short` after the checks was empty.

### Wheel results

Built in the clean clone, installed in a separate fresh venv outside the clone:

| Step | Exit | Time | Result |
|---|---:|---:|---|
| `pip wheel . --no-deps -w dist` | 0 | 9 s | `effectonce-0.1.0-py3-none-any.whl`, 51,915 bytes |
| `python -m venv .venv` (fresh wheel dir) | 0 | 14 s | |
| `pip install effectonce-0.1.0-py3-none-any.whl` | 0 | 6 s | `pydantic` pulled from index |
| `python -I -c "import effectonce; ..."` | 0 | — | module from `...\wheelrun\.venv\lib\site-packages\effectonce\__init__.py`, version `0.1.0` |
| `python -I -m effectonce run --case R03 --policy naive --seed 7` | 1 | 1 s | `FAILED CHECKS (effects_match)` |
| `python -I -m effectonce run --case R03 --policy guard --seed 7` | 0 | 1 s | `PASS (1/1 effects)` |
| `python -I -m effectonce report .effectonce/runs/R03-naive-s7.json` | 1 | — | `report: ... (FAILED CHECKS)` |
| `effectonce.exe --help` | 0 | — | console script installed |

## 3. Secrets scan and private traces

Scanned all 208 tracked files at commit `41c5364`:

- [x] Credential-pattern scan (`sk_`/`pk_`/`rk_` live/test, GitHub/AWS tokens, private-key
      blocks, `password=`/`password:`, credential URLs): **2 hits**, both in
      `tests/test_provider_example.py` lines 209 and 215 — the documented synthetic
      `sk_live_abc123` literal used to test redaction. No real secret found.
- [x] PAN-like digit-run scan: **6 hits** — 2 synthetic test card numbers in
      `tests/test_provider_example.py` (`4242424242424242`, `4111 1111 1111 1111`) and 4
      digit-only substrings inside SHA-256 digests in
      `benchmarks/published/live-batch/manifest.json` (not card fields). No PAN-like hits in
      any live or failure trace.
- [x] Local-path/username hits: **5 lines in 4 files** (`README.md` x2,
      `docs/RELEASE_CHECKLIST.md`, `docs/TESTERS.md`, `docs/TUTORIAL.md`), all documented
      local-clone instructions for the pre-push folder name; no private machine paths in
      package code or data.
- [x] Published traces are synthetic: 120 live traces + 3 failure traces; scan found
      **0 credential hits and 0 PAN-like hits**. Total tracked `live-batch/*.json` entries =
      126 (120 traces + 3 failures + manifest + summary + replay report). No private
      customer or pilot data is tracked.

## 4. Links

- [x] Relative Markdown links across all 30 tracked `.md` files: **94 checked, 0 broken**
      at `41c5364` (roadmap links to untracked local planning kit were replaced with plain
      references in that commit; the demo beat link now points to `docs/DEMO.md`).
- [x] External links cited in tracked docs (4 unique URLs): HTTP **200** for all four on
      2026-12-29 — `https://arxiv.org/abs/2609.29095`, `https://pypi.org/project/recoverybench/`,
      `https://github.com/jenilprajapati777/recoverybench`, `https://replaylab.symblee.io/`.
      External tools remain marked **untested**; a live URL is not a test of the tool.

## 5. Sign-off

- [x] All checks above filled with actual commands, counts and timings.
- [x] Local annotated tag `v0.1.0-rc` created on the final checklist commit and later
      pushed to `origin` on 2026-12-30 (tag still points to `fca7e46`).

**Signed off for local release candidate:** 2026-12-29, local clean-clone verification at
commit `41c5364`, tag `v0.1.0-rc`. This is not a public-release sign-off: roadmap 5.6
(GitHub Actions matrix) passed 6/6 jobs on 2026-12-30 at the post-RC fix commit `8cac574`,
while 5.5 (observed testers), 6.1's stranger issue timing, 6.2 (TestPyPI/PyPI), 6.3
(recorded demo), 6.5 (launch) and 6.7 (retrospective with real-user feedback) remain open.
