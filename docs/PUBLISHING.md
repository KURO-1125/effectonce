# Publishing EffectOnce 0.1.0 (roadmap 6.2)

**Published 2026-12-30** · [TestPyPI](https://test.pypi.org/project/effectonce/0.1.0/),
[PyPI](https://pypi.org/project/effectonce/0.1.0/) and
[GitHub release v0.1.0](https://github.com/KURO-1125/effectonce/releases/tag/v0.1.0)
use commit `8d948f4`. See [evidence.md](evidence.md) for the matching hashes and
fresh installation results. The commands below document the first release.
For subsequent releases, use a new version, tag and filenames, and project-scoped
credentials. Do not upload 0.1.0 again.

## 1. Prepare the accounts and commit

- Register separately on [TestPyPI](https://test.pypi.org/account/register/) and
  [PyPI](https://pypi.org/account/register/). Verify each email, enable two-factor
  authentication and save recovery codes privately.
- Check [Actions](https://github.com/KURO-1125/effectonce/actions/workflows/ci.yml)
  for the exact release commit. Review [the checklist](RELEASE_CHECKLIST.md).
- Just before the first upload check [TestPyPI](https://test.pypi.org/pypi/effectonce/json)
  and [PyPI](https://pypi.org/pypi/effectonce/json). Expect HTTP 404 on both.
  A 404 does not reserve the name. Stop if a project exists and verify ownership.
- For each first upload, create a short-lived account-wide API token on that index
  only when ready to upload. Paste it exclusively at Twine's hidden prompt. Never
  put it in chat, files, shell commands, screenshots or logs. Revoke the broad token
  once the project exists and use project-scoped credentials for future uploads.

## 2. Build once in a clean checkout

Use PowerShell from the release checkout. If two verified artifacts already exist
for this commit, verify their hashes and reuse them. Otherwise start from a fresh
clone and run the following commands, stopping on any error.

```powershell
git clone https://github.com/KURO-1125/effectonce.git effectonce-release
Set-Location effectonce-release
git rev-parse HEAD
git status --porcelain
python -m venv .venv
.venv\Scripts\python -m pip install build twine
.venv\Scripts\python -m build
.venv\Scripts\python -m twine check --strict dist\*
Get-ChildItem dist | Select-Object Name,Length
Get-FileHash dist\* -Algorithm SHA256
```

Confirm both files pass, that the checkout is clean and that the SHA matches CI.
Use a fresh interactive PowerShell with no preset Twine credentials or repository
overrides. Run the upload commands from the directory containing the verified
`dist` and `.venv`. Both uploads explicitly name the same two files.

## 3. Upload to TestPyPI and verify

```powershell
.venv\Scripts\python -m twine upload --repository testpypi --username __token__ dist\effectonce-0.1.0-py3-none-any.whl dist\effectonce-0.1.0.tar.gz
```

Check [the TestPyPI release](https://test.pypi.org/project/effectonce/0.1.0/).
Follow the [Python Packaging User Guide](https://packaging.python.org/en/latest/guides/using-testpypi/)
and install dependencies separately. Use a fresh environment and keep the current
directory unchanged. The smoke script runs the CLI inside an empty temporary directory.

```powershell
$testEnv = Join-Path $env:TEMP ("effectonce-test-" + [guid]::NewGuid())
python -m venv $testEnv
$testPy = Join-Path $testEnv 'Scripts\python.exe'
& $testPy -m pip --isolated install --index-url https://pypi.org/simple/ "pydantic>=2.5"
& $testPy -m pip --isolated install --no-cache-dir --index-url https://test.pypi.org/simple/ --no-deps --only-binary=:all: effectonce==0.1.0
& $testPy -m pip check
& $testPy -I tests\smoke_install.py
```

Expect version 0.1.0 from site-packages, help exit 0, R03 guard and report exit 0,
R03 naive and report exit 1 with duplicate evidence, R08 guard exit 0 with two
effects. The script itself must exit 0. No scenario copy is required.

## 4. Publish the identical files to PyPI

Compare both remote TestPyPI SHA-256 hashes with the local files, save the test
results and recheck the PyPI name before continuing. Use a separate PyPI token.

```powershell
Get-FileHash dist\* -Algorithm SHA256
.venv\Scripts\python -m twine upload --repository pypi --username __token__ dist\effectonce-0.1.0-py3-none-any.whl dist\effectonce-0.1.0.tar.gz
$prodEnv = Join-Path $env:TEMP ("effectonce-pypi-" + [guid]::NewGuid())
python -m venv $prodEnv
$prodPy = Join-Path $prodEnv 'Scripts\python.exe'
& $prodPy -m pip --isolated install --no-cache-dir --index-url https://pypi.org/simple/ effectonce==0.1.0
& $prodPy -m pip check
& $prodPy -I tests\smoke_install.py
```

Verify both file hashes on [the PyPI release](https://pypi.org/project/effectonce/0.1.0/).
If a published artifact is wrong, document what happened and publish a corrected
version. Never reuse an uploaded filename or move an existing release tag.

## 5. Record the release

Use the full SHA of the clean build commit in the public repository checkout.
Create the annotated tag with `git tag -a v0.1.0 <release-sha> -m "EffectOnce v0.1.0"`
and push only that tag with `git push origin v0.1.0`. Preserve `v0.1.0-rc` at
`fca7e46`. Create a GitHub Release from the new tag using [CHANGELOG.md](../CHANGELOG.md),
the PyPI URL and [benchmark results](../benchmarks/published/results.md).

Record date, commit, exact commands, sanitized results, file sizes, hashes and links
in [evidence.md](evidence.md). Update this status, [README](../README.md),
[CLAIMS](CLAIMS.md) row 13 and [RELEASE_CHECKLIST](RELEASE_CHECKLIST.md), then check
6.2 in [ROADMAP](../ROADMAP.md). Commit these updates separately after tagging.

## Historical builds

The following checks predate bundled scenarios. Those older artifacts are superseded.

### Local verification results (commit `e85ee60`, 2026-12-30)

Environment: Windows 10.0.26300, Python 3.10.10.

| Check | Result |
|---|---|
| `python -m build` from clean clone | exit 0, 17 s, 0 warnings |
| Wheel | `effectonce-0.1.0-py3-none-any.whl`, 56,628 bytes |
| Source distribution | `effectonce-0.1.0.tar.gz`, 105,318 bytes |
| `twine check dist/*` | both artifacts **PASSED** |
| Wheel metadata | `Metadata-Version: 2.4`, `License-Expression: MIT`, `Description-Content-Type: text/markdown`, README long description present, project URLs present |
| Sdist contents | package modules + `tests/` (including `concurrency_support.py`), both example scripts, three benchmark scripts, `scenarios/acceptance.json`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, `README.md`; no local kit or private files |
| Fresh wheel venv | install exit 0; module resolved from `site-packages`, version `0.1.0`; R03 naive exit 1, R03 guard exit 0, naive report exit 1, `effectonce.exe --help` exit 0; 24 s for the phase |
| Fresh sdist unpack + venv | install `.[dev]` exit 0; `149 passed in 14.56s`; plain pytest fixture 2 passed; full guard suite 8/8 passed; provider example exit 0; 57 s for the phase |
| Rebuild at current prep HEAD `d316897` (after README/docs edits) | exit 0, 16 s, 0 warnings; wheel 56,822 bytes; sdist 105,933 bytes; `twine check` PASSED both |
