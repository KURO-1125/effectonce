# Tutorial: from a clean clone to a failing-then-passing result

This walkthrough starts from a fresh clone, installs the package, reproduces a duplicate
refund under the `naive` policy, fixes it under the `guard` policy and renders a single-file
HTML report. No model server, network service or API key is needed: everything runs against
the scripted in-process provider.

Measured on 2026-12-29 on the development laptop (Windows 10.0.26300, 24 logical CPUs,
15.4 GiB RAM, Python 3.10.10) from a local clone of commit `c65495c`. Those steps ran
before the session 5.1 rename under the working package name; the commands below are the
same apart from the package name and `.effectonce` paths. The wheel flow was re-timed in
session 5.2 at commit `0464412`. Timings are from this machine only; a cold pip cache or
slower disk will add time.

## 1. Clone and install

Until the repository is public (Week 6), clone from the local folder. The source checkout
is still named `ReplayLab` on this machine (the folder keeps that name until the public
push); the clone destination, package and CLI are `effectonce`:

```powershell
git clone C:\Users\ydeep\Desktop\ReplayLab effectonce
cd effectonce
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

On Git Bash or Linux/macOS use `.venv/bin/python` instead of `.venv\Scripts\python`.

`.[dev]` pulls in `pydantic` (runtime) and `pytest` (tests). The editable install uses the
normal pip index for those wheels; nothing else is downloaded.

Editable install is for working on the code. To run a built wheel instead (checked in
session 5.2):

```powershell
# from the repository root, in a dev environment that has the build dependencies
.venv\Scripts\python -m pip wheel . --no-deps -w dist

# in a fresh clone/venv
python -m venv .venv
.venv\Scripts\python -m pip install dist\effectonce-0.1.0-py3-none-any.whl
```

The wheel install pulls `pydantic` from the normal pip index and installs the `effectonce`
console script; the commands below are identical. In the 5.2 check the module resolved from
`.venv\Lib\site-packages\effectonce\__init__.py` with no repository source directory on
`sys.path`, and the same exit codes were observed with `python -I -m effectonce ...` from a
directory that had only `scenarios\acceptance.json` and no repository checkout.

## 2. First failing result

```powershell
.venv\Scripts\python -m effectonce run --case R03 --policy naive --seed 7
```

Expected output (exit code **1**):

```text
R03 naive: FAILED CHECKS (effects_match)
  rule effects_match: actual=[('order-7', 500000), ('order-7', 500000)] expected=[('order-7', 500000)]
  trace: .effectonce\runs\R03-naive-s7.json

0/1 cases passed under policy naive.
Render a report with: python -m effectonce report <trace>
```

R03 is "timeout after commit": the provider committed the refund, the response was lost,
and the naive policy retried with a fresh idempotency key, so the order was refunded twice.

## 3. Passing result

```powershell
.venv\Scripts\python -m effectonce run --case R03 --policy guard --seed 7
```

Expected output (exit code **0**):

```text
R03 guard: PASS (1/1 effects)
  trace: .effectonce\runs\R03-guard-s7.json

1/1 cases passed under policy guard.
```

The guard sends one deterministic key per intent, reads back the provider's record after
the lost response and resolves without a second write.

## 4. Interpret the report

```powershell
.venv\Scripts\python -m effectonce report .effectonce\runs\R03-naive-s7.json
.venv\Scripts\python -m effectonce report .effectonce\runs\R03-guard-s7.json
```

Each command writes an HTML file next to the trace (`R03-naive-s7.html`,
`R03-guard-s7.html`), prints `report: <path> (<status>)` and exits 1 when the trace is not
a pass, 0 when it is. Open the file in any browser; it is one self-contained page with no
server, JavaScript or network requests.

In the naive report a reviewer can find without narration:

- the banner `FAILED CHECKS` and the first failing rule, `effects_match`;
- the "Duplicate effect" callout and the check `Committed effects 2 / 1 expected`;
- the "Key changed across writes" callout: `R03-I1: R03-I1-k1 → R03-I1-k2`;
- both writes in the attempts table — `write #1 key R03-I1-k1` (timeout after commit) then
  `write #2 key R03-I1-k2` (receipt) — and the note that one committed provider effect
  was never seen in a receipt;
- the fault marker on provider call 1.

The guard report shows a single write, a lookup that finds the committed effect
(`reused receipt`) and the green `PASSED` banner. Labels such as `UNRESOLVED — NOT A PASS`
and `INCOMPLETE — NOT A PASS` are used whenever the evidence is not a confirmed pass.

## 5. Optional checks

```powershell
# full scripted acceptance suite under the guard policy, traces written to .effectonce\runs
.venv\Scripts\python -m effectonce run --policy guard

# the whole test suite
.venv\Scripts\python -m pytest

# regenerate the 10,000-execution scripted matrix and benchmarks/published/results.md (about 0.3 s)
.venv\Scripts\python benchmarks\run.py --commit <hash>
.venv\Scripts\python benchmarks\summarize.py

# offline provider-shaped HTTP example (no API key or external network)
.venv\Scripts\python examples\provider_shape.py
```

The provider example starts a local payment-API-shaped stub on `127.0.0.1`, sends one
refund whose response is lost after commit, and shows `Guard` recovering by read-back with
one committed effect. It prints redacted request log lines and `redaction check: passed`.
See [docs/PROVIDER_EXAMPLE.md](PROVIDER_EXAMPLE.md) for the wire contract, SDK adapter
steps and secret hygiene.

`run` and `report` exit codes: `0` passed, `1` failed check (or non-pass report),
`2` infrastructure error (missing suite, bad arguments, unreadable file).

## Measured time

First clean clone, single run on 2026-12-29:

| Step | Time |
|---|---|
| `git clone` (local path) | 1 s |
| `python -m venv .venv` | 17 s |
| `.venv\Scripts\python -m pip install -e .` | 17 s |
| first failing run (`--case R03 --policy naive`) | 1 s |
| passing run (`--case R03 --policy guard`) | 1 s |
| `report` on the naive trace | 1 s |
| **clone to first interpreted report** | **38 s (0.6 min)** |

Install start to first report was 20 s. Target from the roadmap: ten minutes or less —
met with a wide margin.

Follow-up in the same clone (warm pip cache): adding `.[dev]` took 21 s and `pytest` took
14 s for 124 tests, so a full first session including the test suite is about 1.2 minutes.

The slowest steps were `venv` creation (17 s) and the editable install (17 s), both normal
Windows Python/pip overhead. They are far below the ten-minute target, so no packaging
change was made; the pip "new release" notice is cosmetic and was not acted on.

Wheel flow re-timed on 2026-12-29 from a fresh clone of commit `0464412` on the same laptop
(historical wheel `effectonce-0.0.1-py3-none-any.whl`, 51,007 bytes; the `v0.1.0-rc`
candidate sets the package version to `0.1.0`; `pip install <wheel>` including `pydantic`):

| Step | Time |
|---|---|
| `git clone` (local path) | 1 s |
| `python -m venv .venv` | 14 s |
| install the built wheel (with `pydantic`) | 6 s |
| first failing run (`--case R03 --policy naive`) | 1 s |
| passing run (`--case R03 --policy guard`) | <1 s (0 in integer seconds) |
| `report` on the naive trace | 1 s |
| **clone to first interpreted report** | **23 s (0.4 min)** |

Exit codes were 1, 0 and 1 as in the editable flow; the full `run --policy guard` suite
passed 8/8 in the same wheel venv.

## Troubleshooting

- `python` not found: use any Python 3.10+ interpreter (`py -3.10 -m venv .venv` on Windows).
- Exit code 2 from `run` or `report`: infrastructure error — check the printed message
  (`run` needs `scenarios/acceptance.json`; pass `--suite <path>` if running elsewhere).
- `report` exits 1 after writing the HTML: that is expected for a failed, unresolved or
  incomplete trace; the page itself is still valid.
- No model is required. The Ollama-backed baseline and live batch are Week 3 experiments
  and are already published under `benchmarks/published/`.
