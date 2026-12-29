# Contributing to EffectOnce

EffectOnce is a local-first Python guard and fault harness for side-effecting agent tool
calls. It is currently a pre-public release candidate: the repository has no remote yet,
so issues and pull requests cannot be opened until the public repository exists. These
guidelines apply once it does.

## Good first contributions

- Reproduce a bug with the smallest synthetic case and include the exact command, expected
  result, actual result, exit code and environment.
- Add a test for a named guard or ledger failure path. Keep tests offline and deterministic.
- Improve documentation where the tutorial or limits are unclear. Report the step where you
  got stuck instead of guessing around it.
- Adapt the provider-shaped example (`examples/provider_shape.py`) to another provider only
  if you also document its idempotency contract and redaction behavior.

Please discuss larger features in an issue first. The project deliberately stays small:
Python only, no hosted service, no real payment credentials.

## Development setup

```powershell
git clone <repository-url> effectonce
cd effectonce
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

On Git Bash or Linux/macOS use `.venv/bin/python`.

Before opening a pull request, run:

```bash
python -m pytest
python -m pytest examples/plain_pytest_fixture.py
python -m effectonce run --policy guard
python -m effectonce replay benchmarks/published/live-batch/traces
python examples/provider_shape.py
```

All five commands should pass without a model server or network service. The first is the
full test suite; the second is the plain-pytest baseline example; the rest are the local CI
equivalents documented in [docs/DIFFERENTIATION.md](docs/DIFFERENTIATION.md).

## Pull requests

- Keep each pull request focused; include a test for behavior changes and update the
  relevant doc (`README.md`, `docs/GUARD.md`, `docs/ARCHITECTURE.md`, `docs/evidence.md`).
- Do not commit secrets, API keys, real customer data, private traces, payment card data or
  local machine configuration. Use synthetic orders and amounts only.
- Do not hand-edit `benchmarks/published/` artifacts. Regenerate them with
  `benchmarks/run.py`, `benchmarks/summarize.py` or `benchmarks/export_published.py` and
  record the source commit.
- Keep claims honest: name the commit, separate scripted from live results, report
  denominators and state limits. See [docs/CLAIMS.md](docs/CLAIMS.md).
- Mark unfinished work as unfinished. A skipped test, an untested comparison or an
  external tool that was not installed must be labeled as such.

## Reporting bugs and security issues

Use the issue templates once the repository is public. For security concerns, follow
[SECURITY.md](SECURITY.md) and do not open a public issue with exploit details or secrets.

## License

By contributing, you agree that your contributions are licensed under the MIT License in
[LICENSE](LICENSE).
