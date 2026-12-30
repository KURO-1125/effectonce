# Publishing procedure (roadmap 6.2)

**Status:** local packaging prep complete at commit `e85ee60` and rebuilt at current prep
HEAD `d316897` (2026-12-30); **not uploaded**. The repository is public, but no
TestPyPI/PyPI token is configured in this workspace and no package exists on either index.
Keep roadmap 6.2 unchecked until a fresh-environment install from the index works. This
file records the verified local steps and the remaining manual upload checks.

## 1. Preconditions

- Repository is public (2026-12-30) and the GitHub Actions matrix is green at the
  packaging/docs prep commit `d316897` (run
  [52719378173](https://github.com/KURO-1125/effectonce/actions/runs/52719378173), 6/6
  jobs; see [evidence.md](evidence.md)).
- `pyproject.toml` and `src/effectonce/__init__.py` both say `version = "0.1.0"`.
- Local release checks in [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) pass from a clean
  clone at the release commit; the packaging checks below passed at `e85ee60`.
- You control the `effectonce` PyPI project and have enabled two-factor authentication.
- Use a PyPI API token exported only for the upload command (for example
  `TWINE_USERNAME=__token__` and `TWINE_PASSWORD` in the current shell), then revoke or
  rotate it; never paste tokens into files or shell history. Alternatively configure
  PyPI Trusted Publishing with a GitHub environment named `pypi` and add a publish
  workflow before uploading — this repository does not include an upload workflow yet.

## 2. Build and inspect the distributions

Build from a clean clone at the release commit, not from a dirty tree. `dist/` is
gitignored.

```powershell
.venv\Scripts\python -m pip install build twine
.venv\Scripts\python -m build
.venv\Scripts\python -m twine check dist\*
```

`pyproject.toml` now carries `readme = "README.md"` (Markdown long description),
PEP 639 `license = "MIT"`, and project URLs; `MANIFEST.in` includes the test-support
files, examples, benchmark scripts and `scenarios/acceptance.json` in the source
distribution. README links are absolute GitHub URLs so they also work on the PyPI page.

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

The wheel does not bundle `scenarios/acceptance.json`; the package resolves the default
suite from `scenarios/acceptance.json` in the working directory or the repository
checkout. Any index smoke check in a bare working directory must copy that file there
(or pass `--suite`), as the README quick start does by cloning the repository first.

## 3. TestPyPI first

Upload to TestPyPI, then install in a brand-new environment with no repository checkout on
`sys.path`. First copy the synthetic scenario file into a temporary working directory so
the CLI has a suite:

```powershell
.venv\Scripts\python -m twine upload --repository testpypi dist\*
New-Item -ItemType Directory -Force "$env:TEMP\effectonce-testpypi\scenarios"
Copy-Item scenarios\acceptance.json "$env:TEMP\effectonce-testpypi\scenarios\"
Set-Location "$env:TEMP\effectonce-testpypi"
python -m venv .venv
.venv\Scripts\python -m pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ effectonce==0.1.0
.venv\Scripts\python -I -m effectonce run --case R03 --policy guard --seed 7
.venv\Scripts\python -I -m effectonce run --case R03 --policy naive --seed 7
.venv\Scripts\effectonce.exe --help
```

Expected: install succeeds; `effectonce` resolves from `site-packages`; guard exits `0`,
naive exits `1`, help exits `0`. Run `examples/provider_shape.py` from an unpacked sdist or
repository checkout in that environment if you want the HTTP stub check too. If the upload
fails, fix the artifact; TestPyPI versions cannot be reused once uploaded, so choose a
new candidate version if needed. Return to the repository directory afterward.

## 4. PyPI `0.1.0`

After TestPyPI verification, upload the same artifacts to PyPI:

```powershell
.venv\Scripts\python -m twine upload dist\*
New-Item -ItemType Directory -Force "$env:TEMP\effectonce-pypi\scenarios"
Copy-Item scenarios\acceptance.json "$env:TEMP\effectonce-pypi\scenarios\"
Set-Location "$env:TEMP\effectonce-pypi"
python -m venv .venv
.venv\Scripts\python -m pip install effectonce==0.1.0
.venv\Scripts\python -I -m effectonce run --case R03 --policy guard --seed 7
.venv\Scripts\python -I -m effectonce run --case R03 --policy naive --seed 7
.venv\Scripts\effectonce.exe --help
```

Then record the exact commands, output, artifact sizes/hashes and date in
`docs/evidence.md`; create the final annotated `v0.1.0` tag and GitHub release notes
from [CHANGELOG.md](../CHANGELOG.md); tick 6.2 in `ROADMAP.md`; mark the status line in
`docs/PUBLISHING.md`, `README.md` and `docs/CLAIMS.md` row 13 as published; and update
[RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).

## 5. If something fails after upload

PyPI files are immutable. Do not overwrite or delete the version to hide a problem; fix the
issue, bump to a new patch version (for example `0.1.1`) and document what happened.
