# From personal project to open source · 6-week roadmap

**42 sessions · 16 h/week · 96 hours total · ₹0.** This is the primary schedule. Build a tool you use yourself to make one Python agent's side-effecting calls safe, then publish a v0.1.0 a stranger can `pip install`. No customers, no interviews, no billing on the clock.

**The wedge** · The existing ReplayLab records, replays and diffs agent calls. The LIMBO paper (arXiv 2609.29095) publishes a ledger-graded fault sandbox and shows an idempotency-key guard cut duplicates from 28% to 4%. Neither ships an installable guard. You build the guard — intent key, read-back reconciliation, explicit unresolved state — and the fault harness is your proof that it works.

**Three rules**
- **Personal first.** Every session must produce something you would use or demo. Evidence of usefulness = your own reproducible benchmark plus one external developer who finishes the quickstart. Not customers.
- **Numbers or placeholders.** No metric goes into the README, the article or a resume bullet until it exists in `benchmarks/published/` with commit, date, hardware, model digest, seeds and limitations.
- **Nothing public before Week 4's name gate and Week 6's checklist.** The folder name stays `ReplayLab` locally; the package and CLI are renamed before any push.

**Historical entries and untracked kit.** Checked items record the build as it happened; early sessions mention the old working name and local planning-kit files (`examples/day01.py`, `scenarios/refund.json`, `product/BRIEF.md`, `BENCHMARKS.md`, `DESIGN.md`, `engineering/`, `business/`, `internship/`, `db/`) that are intentionally untracked and are not present in a clean clone. Local kit paths below are plain references, not links.

**Cut from the old 84-day plan (parked, not deleted)** · Auth, organisations, multi-tenancy, billing, hosted dashboard, Next.js app, customer interviews and paid pilots. Read-only local planning notes (untracked): `business/ROADMAP-12-week.md`, `engineering/CLOUD.md`, `business/BILLING.md`. Do not open them while building.

## Week 1 · Reproduce the failure and freeze the contract

A failing refund test you can explain, and eight frozen cases with expected effects. Reference (local planning note, untracked): `product/BRIEF.md`

- [x] **1.1 · 2 h · Run the example** Run `python examples/day01.py` and the `unittest` command. Write `docs/notes.md`: five lines on why a lost receipt makes a retry pay twice. **Proof** · Five tests pass and your note names commit, timeout, fresh key.
- [x] **1.2 · 2 h · Package skeleton** `git init`; `pyproject.toml`; `src/replaylab/` with `contracts.py`, `provider.py`, `guard.py`, `ledger.py`, `runner.py`; keep the day-01 tests where they are and still passing. **Proof** · `pip install -e .` works and existing tests stay green.
- [x] **1.3 · 2 h · Data contracts** Pydantic models for `Intent`, `Attempt`, `Effect`, `Fault`, `Expectation`, `Verdict`. Integer minor units, explicit currency, immutable revision hash. **Proof** · A valid fixture hashes stably; negative amounts and float money are rejected.
- [x] **1.4 · 2 h · Fake provider** `refund(key, args)`: one transaction that records the effect and returns a receipt; same key with different args raises a conflict; lookup by key. **Proof** · New key duplicates, same key returns the stored receipt, forced rollback leaves no row.
- [x] **1.5 · 4 h · Faults and a naive agent** Inject timeout-before-commit, timeout-after-commit, 429 and stale read. Scripted agent retries on any exception with a fresh key. **Proof** · R03 shows two committed refunds for one intent; you can point at each attempt's key.
- [x] **1.6 · 2 h · Freeze the acceptance suite** Turn R01–R08 from the product brief into `scenarios/acceptance.json` (the day-01 `scenarios/refund.json` stays untouched) with expected effect multisets. R08 is the control: two legitimate equal refunds must pass. **Proof** · Eight cases load by ID; R08 expects two effects, not zero.
- [x] **1.7 · 2 h · Review** Table of case → expected → naive result in `docs/evidence.md`. **Milestone** · `pytest` shows naive fails R03 and passes R08.

## Week 2 · Build the guard you actually want to use

A library that keeps one intent to one effect, proven on all eight cases. Reference (local planning note, untracked): `DESIGN.md`

- [x] **2.1 · 2 h · One-page guard design** Write `docs/GUARD.md`: states (pending → attempted → resolved / unresolved / denied), key derivation, and the rule that an ambiguous outcome never gets a fresh key. **Proof** · A failure matrix covering every fault × every observation type.
- [x] **2.2 · 2 h · In-memory ledger** `intents` (id, kind, args hash, key, state), `attempts`, `effects` with a unique key. Key persisted before the call is made. **Proof** · Inserting a second effect for a key fails at the store.
- [x] **2.3 · 2 h · Guard wrapper** `guard.wrap("refund")` derives the key from a stable intent ID, records the attempt first, classifies the outcome as success, denied, definite failure or ambiguous. **Proof** · A definite failure (validation error) may retry with the same key; an ambiguous one may not.
- [x] **2.4 · 2 h · Resolve ambiguity by read-back** After a timeout, look up by key: found → resolved with receipt; absent but possibly in flight → unresolved until attempt budget ends, then escalate. **Proof** · R02, R03, R04 stop duplicating and never report success early.
- [x] **2.5 · 2 h · SQLite persistence** Default ledger at `.replaylab/ledger.db`, written before each call. Simulate a crash after commit and before the ledger write. **Proof** · Restarted guard reconciles to one effect, not two.
- [x] **2.6 · 4 h · Policy matrix** Run naive / same-key-retry / guard-reconcile across R01–R08 with recorded seeds. Produce the first duplicate-rate table. **Proof** · Counts for every policy × case, no hand-picked runs.
- [x] **2.7 · 2 h · Review and overhead** Time raw versus guarded calls (scripted provider, 10,000 calls) and record p95 added latency. **Milestone** · Guarded duplicates are zero on R01–R08; R08 passes under every policy.

## Week 3 · Live model, replay and harder faults

Real LLM decisions, an offline replay, and the failure modes the paper says matter.

- [x] **3.1 · 2 h · Local model baseline** Ollama + Qwen3 4B: record model digest, VRAM and CPU offload, then ten warm structured responses. **Proof** · Baseline logged with hardware; parser outcomes counted.
- [x] **3.2 · 2 h · Live agent adapter** A small tool-calling refund agent with a six-decision cap. The prompt sees only visible observations, never the hidden ledger. **Proof** · Invalid JSON, unknown intent and model outage classify differently.
- [x] **3.3 · 2 h · Reach eight fault modes** Add late commit, duplicate delivery and partial batch, naming them so they can be compared with the paper's twelve. **Proof** · Eight modes each have a trigger test.
- [x] **3.4 · 4 h · First live batch** R01–R08 × three policies × five seeds = 120 runs. Save every trace; keep infrastructure errors separate from failed checks. **Proof** · Executed-vs-valid run counts shown; no claim from incomplete runs.
- [x] **3.5 · 2 h · Offline replay** Store visible observations and decisions; replay rebuilds the verdict with inference disabled and stops at the first divergence. **Proof** · Replayed verdict equals original on scripted and live runs.
- [x] **3.6 · 2 h · Concurrent retries** Two processes submit the same intent at once; exactly one effect may commit. **Proof** · Locking test passes or the limitation is written into the docs and the README.
- [x] **3.7 · 2 h · Review** Export results and traces into `benchmarks/published/`. **Milestone** · 120 live runs recorded with model digest; replay is deterministic offline.

## Week 4 · CLI, one-page report, reproducible benchmarks

From scripts to a tool with a verdict, plus the public name. **Milestone at week end: personal phase done.**

- [x] **4.1 · 2 h · CLI** `run`, `replay`, `report` with `--policy`, `--seed`, `--out`; exit 0 pass, 1 failed check, 2 infrastructure error. **Proof** · One command per exit code from a fresh terminal.
- [x] **4.2 · 2 h · Single-file HTML report** One page: authorized intents, attempt keys, committed effects, fault markers, the first failing check. No server. **Proof** · A reviewer finds the second write and the changed key without narration.
- [x] **4.3 · 2 h · Honest report states** Failed checks name their rule; unresolved outcomes appear as unresolved, never as pass. **Proof** · An incomplete suite cannot render a green result.
- [x] **4.4 · 2 h · Benchmark runner** `benchmarks/run.py` runs the scripted matrix (≥10,000 workflows) and optional `--live`; `summarize.py` writes `results.md` with commit, date, hardware, digest, seeds and limitations. **Proof** · Delete results and regenerate identical numbers.
- [x] **4.5 · 4 h · README and tutorial** Clean clone → venv → first failing-then-passing result. Time it and fix the slowest step. **Proof** · Recorded minutes from install to first interpreted report; target ten or less.
- [x] **4.6 · 2 h · Docs and ADRs** Architecture diagram, failure taxonomy, five short ADRs: intent vs key, effects separate from ledger, read-back, unresolved semantics, SQLite default. **Proof** · Each ADR names the alternative you rejected.
- [x] **4.7 · 2 h · Review and name gate** Shortlist three names; check PyPI, GitHub, domains and search. Pick one and list every file that must change. **Proof** · A rename checklist; no push yet.

## Week 5 · Make it installable and useful to one other developer

A wheel, an integration example, and one stranger who gets a correct result alone. **Milestone at week end: v0.1.0-rc.**

- [x] **5.1 · 2 h · Rename and license** Apply the checklist: package, CLI, imports, docs. Choose MIT or Apache-2.0 and add classifiers. **Proof** · Grep finds no public-facing use of the old name.
- [x] **5.2 · 2 h · Wheel, not editable** Build the wheel, install into a new venv, follow the tutorial verbatim. **Proof** · Clean-env run succeeds with no repo on `PYTHONPATH`.
- [x] **5.3 · 2 h · Provider-shaped example** A local stub that mimics a real payment API's idempotency header and error bodies, plus docs on adapting your SDK and keeping secrets out of traces. **Proof** · Example runs offline; logs contain no keys or PAN-like fields.
- [x] **5.4 · 2 h · Adversarial cases** Same key with changed args, wrong target, lost receipt, over-budget retries, forged intent. **Proof** · Each case has a named error path and a test.
- [ ] **5.5 · 2 h · Observed testers** Two or three developers (peers, OSS Discords) run the quickstart sharing screen. Do not narrate. Log every stumble, fix the top three. **Proof** · Written findings; one tester reaches a correct result unaided. **Prep 2026-12-30:** copy-paste invitation and anonymized session note template in [docs/TESTERS.md](docs/TESTERS.md); 0 sessions recorded.
- [x] **5.6 · 4 h · Differentiation and CI** A short comparison with the existing ReplayLab, LIMBO, RecoveryBench and a plain pytest fixture: setup minutes, dependencies, what each catches. GitHub Actions matrix on Python 3.10–3.12. **Proof** · Matrix green; comparison marks untested tools as untested. **Done 2026-12-30:** matrix 6/6 green at `8cac574` (run [52714995027](https://github.com/KURO-1125/effectonce/actions/runs/52714995027)); external tools remain marked untested.
- [x] **5.7 · 2 h · Release candidate** Clean clone, secrets scan, no private traces, working links, changelog. **Proof** · Checklist signed ([docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md)); tag `v0.1.0-rc`.

## Week 6 · Open-source release

The repo is public, installable, explained, and every claim is traceable.

- [ ] **6.1 · 2 h · Repo public** Push, description, topics, issue templates, `CONTRIBUTING.md`, `SECURITY.md`. **Proof** · A stranger can open a useful issue in under a minute. **Partial 2026-12-30:** public repo, description, topics, issue/PR templates, `CONTRIBUTING.md` and `SECURITY.md` are in place; no stranger has yet been timed opening an issue, so this stays unchecked.
- [ ] **6.2 · 2 h · Publish the package** TestPyPI first, then PyPI `0.1.0`, tag and release notes. **Proof** · `pip install <name>` in a fresh environment works. **Prep 2026-12-30:** PyPI metadata and sdist contents fixed at `e85ee60`; clean-clone build passes `twine check` and fresh wheel/sdist smoke checks are recorded in [docs/PUBLISHING.md](docs/PUBLISHING.md); nothing uploaded yet.
- [ ] **6.3 · 2 h · Demo** 60–90 second capture following the beats in [docs/DEMO.md](docs/DEMO.md): approval, lost receipt, duplicate, guard, control. GIF in README. **Proof** · Video plays offline; no prompt or secret shown. **Prep 2026-12-30:** beat commands and outputs re-verified and listed in [docs/DEMO.md](docs/DEMO.md); recording pending.
- [x] **6.4 · 2 h · Technical article** "Agents report success in 90% of episodes where they duplicate" — cite LIMBO as prior art, show your guard numbers and where the guard does not apply. **Proof** · Draft ([docs/ARTICLE.md](docs/ARTICLE.md)) links to the repo and benchmark file; article not published yet, so its public URL is pending.
- [ ] **6.5 · 4 h · Launch** Show HN, r/Python, two or three agent-framework communities. Log responses as issues; answer questions; no arguing. **Proof** · Posted, issues filed, feedback logged with dates. **Prep 2026-12-30:** claim-safe drafts and preconditions in [docs/LAUNCH.md](docs/LAUNCH.md), empty response log in [docs/findings/6.5-launch.md](docs/findings/6.5-launch.md); nothing posted yet.
- [x] **6.6 · 2 h · Claims audit** Every number in README, article and resume matches `benchmarks/published/results.md` and names its commit; live and scripted separated; limits stated (Python only, needs provider idempotency or read-back). **Proof** · [Claim-to-evidence table](docs/CLAIMS.md) with no empty row.
- [ ] **6.7 · 2 h · Retrospective** What real users asked for, what broke, what you would cut. Open a `v0.2` milestone. **Milestone** · Public, installable, demonstrated, audited. (Draft: [docs/RETROSPECTIVE.md](docs/RETROSPECTIVE.md); real-user feedback and GitHub `v0.2` milestone pending launch.)

## Definition of done

**End of Week 4 (personal)** · One command reproduces the duplicate-rate and overhead table from a clean checkout. You would put the guard in front of your own agent.
**End of Week 6 (open source)** · Public repo, PyPI release, ≤10-minute quickstart verified by one non-author, demo and article live, every claim backed by a file in `benchmarks/published/`.

## Resume and portfolio bookkeeping

Fill only after the benchmark exists; omit the bullet otherwise. Wording source (local planning note, untracked): `internship/PORTFOLIO.md`

| Placeholder | Comes from |
|---|---|
| `[TP]/[N]` seeded defect detection, `[FP]` false positives | Week 2.6 and 3.4 matrices |
| Duplicate writes `[A/B]` → `[C/D]` | Guard vs naive on R03-class faults |
| `[X]` ms added p95 tool latency | Week 2.7 |
| `[N]` live runs on `[model]`, `[M]` external testers, `[T]` min quickstart | Week 3.4, 5.5, 4.5 |

## If time is short

At 10 h/week, run the same 42 sessions in order over ~10 weeks: skip the 4-hour blocks' optional stretch and split each into two 2-hour sessions. Nothing later depends on the optional stretch items.

## How this roadmap relates to the other files

| File | Use |
|---|---|
| [docs/GUARD.md](docs/GUARD.md) + [docs/evidence.md](docs/evidence.md) | Guard state machine, failure matrix and the measured results so far |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) + [docs/CLAIMS.md](docs/CLAIMS.md) | Module map, report statuses and the claim-to-evidence audit |
| [docs/DIFFERENTIATION.md](docs/DIFFERENTIATION.md) | Comparison with existing ReplayLab, LIMBO, RecoveryBench and plain pytest; external tools marked untested |
| [benchmarks/published/results.md](benchmarks/published/results.md) | Frozen scripted and live benchmark tables |

Local planning kit (untracked; not present in a clean clone, not linked): `engineering/ROADMAP.md` + `engineering/README.md` (older Windows setup/implementation detail); `product/BRIEF.md` (R01–R08 brief); `BENCHMARKS.md` (measurement protocol); `DESIGN.md` + `db/001_init.sql` (service/ledger design); `internship/PORTFOLIO.md` (demo beats/resume drafts); `business/ROADMAP-12-week.md` (parked commercial plan); `ReplayLab-Guide.html` (legacy 84-day tracker).

## After release · unscheduled backlog

Postgres ledger adapter · OpenTelemetry spans around each guarded call · adapters for specific payment SDKs · async tool wrappers · framework decorators · a second workflow domain (bookings, inventory reservations). None of these start until a real issue or real user asks.
