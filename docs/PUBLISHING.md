# Publishing procedure (roadmap 6.2)

**Status:** not executed. The repository is public (2026-12-30), but there is no PyPI
account token configured in this workspace and no package on TestPyPI or PyPI. This file
records the intended steps; keep roadmap 6.2 unchecked until a fresh-environment
`pip install effectonce` works.

## 1. Preconditions

- Repository is public (2026-12-30) and the GitHub Actions matrix is green at `8cac574`.
- `pyproject.toml` and `src/effectonce/__init__.py` both say `version = "0.1.0"`.
- Local release checks in [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) pass from a clean
  clone at the release commit.
- You control the `effectonce` PyPI project and have enabled two-factor authentication.
- Prefer PyPI Trusted Publishing with a GitHub environment named `pypi`; do not paste
  tokens into files or shell history. If using a token, export it only for the upload
  command and revoke it afterward.

## 2. Build and inspect the distributions

Not yet exercised in this repository because `build` and `twine` are not in the dev extra:

```bash
.venv/Scripts/python -m pip install build twine
.venv/Scripts/python -m build
.venv/Scripts/python -m twine check dist/*
```

`dist/` is gitignored. The wheel and source distribution must both report version
`0.1.0`; build from a clean clone at the release commit, not from a dirty tree.

## 3. TestPyPI first

Upload to TestPyPI, then install in a brand-new environment with no repository checkout on
`sys.path`:

```bash
.venv/Scripts/python -m twine upload --repository testpypi dist/*
python -m venv .venv-testpypi
.venv-testpypi\Scripts\python -m pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ effectonce==0.1.0
.venv-testpypi\Scripts\python -I -m effectonce run --case R03 --policy guard --seed 7
```

Expected: install succeeds, `effectonce` resolves from `site-packages`, and the R03 guard
command exits `0`. Run the tutorial commands and provider example from that fresh
environment. If the upload fails, fix the version or artifact; TestPyPI versions cannot be
reused once uploaded, so choose a new candidate version if needed.

## 4. PyPI `0.1.0`

After TestPyPI verification, upload the same artifacts to PyPI:

```bash
.venv/Scripts/python -m twine upload dist/*
python -m venv .venv-pypi
.venv-pypi\Scripts\python -m pip install effectonce==0.1.0
.venv-pypi\Scripts\python -I -m effectonce run --case R03 --policy guard --seed 7
```

Record the exact commands, output and date in `docs/evidence.md`. Then create the final
`v0.1.0` tag and GitHub release notes from [CHANGELOG.md](../CHANGELOG.md), and update
[RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).

## 5. If something fails after upload

PyPI files are immutable. Do not overwrite or delete the version to hide a problem; fix the
issue, bump to a new patch version (for example `0.1.1`) and document what happened.
