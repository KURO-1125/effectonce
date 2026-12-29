# ReplayLab / Product build kit

**Can a support agent retry a refund without paying twice?** Build a tool that answers this from simulated transactions, then see if a support automation team will run it before its next release.

**Start here** • Use the [six-week roadmap](ROADMAP.md) as your schedule: a personal tool first, open-sourced at the end. Budget 16 hours a week. No customers, interviews or billing on the clock. Keep ReplayLab as the local working name because [another developer tool already uses it](https://replaylab.symblee.io/); pick a public name at the Week 4 gate.

## Your first hour

1. From the project root run the two commands below. Watch a single approved refund produce two writes after a lost receipt. Explain why giving up on every timeout can also lose a refund.
2. Read the acceptance cases R01–R08 in [the product brief](product/BRIEF.md). They become your frozen test suite in Week 1.
3. Open the [six-week roadmap](ROADMAP.md) at Week 1. The commercial playbook, 12-week plan and cloud schema are parked reference — see the bottom of this file.

```powershell
python -B examples/day01.py
python -B -m unittest discover -s examples -v
```

The intentional naive failure totals ₹10,000 and stable retry totals ₹5,000. All five tests should pass. This example uses a fake service with no actual payments. It models a lost response. Integration with any specific provider still needs to be built.

## What's here

| Need | Source |
|---|---|
| Primary schedule: personal build then open-source release | [Roadmap](ROADMAP.md) |
| Guard design and measured evidence so far | [GUARD.md](docs/GUARD.md) and [evidence](docs/evidence.md) |
| Published results, traces and replay report | [benchmarks/published/README.md](benchmarks/published/README.md) |
| Product scope, test cases R01–R08, stop signal | [Product brief](product/BRIEF.md) |
| Alternatives, prior art and sources | [Research](market-research/RESEARCH.md) |
| Local setup and original engineering tasks | [Windows setup](engineering/README.md) and [six-week reference](engineering/ROADMAP.md) |
| Local architecture and platform design | [Technical design](DESIGN.md) and [lab migration](db/001_init.sql) |
| Resume, demo beats and reproducible experiments | [Internship portfolio](internship/PORTFOLIO.md) and [benchmarks](BENCHMARKS.md) |
| Parked: customer acquisition, pricing, billing | [Commercial playbook](business/PLAYBOOK.md), [12-week plan](business/ROADMAP-12-week.md), [billing](business/BILLING.md) |
| Parked: auth, tenants, report sharing | [Cloud design](engineering/CLOUD.md) and [separate SQL prototype](cloud/schema.sql) |

**Working today** • Installable `replaylab` package (working name): frozen contracts, a keyed `FakeProvider` with eight deterministic faults, a SQLite intent ledger, the `Guard`, naive and same-key policies, the R01–R08 suite, a live Ollama adapter for `qwen3:4b` with a six-decision cap, a batch runner, offline trace replay, and `python -m replaylab matrix` / `overhead` / `baseline` / `live-batch` / `replay`. 102 tests pass. Scripted matrix: guard 8/8 (naive 4/8, same-key 7/8). Live batch (qwen3:4b, 120 runs, 2026-12-29): naive 25/40 (15 extra effects on R03, R04, R05), same-key 40/40, guard 40/40; all 120 traces replay offline with inference disabled — see [docs/evidence.md](docs/evidence.md) and [benchmarks/published/README.md](benchmarks/published/README.md). Still planned: single-file HTML report, one `run`/`replay`/`report` CLI, packaging and public release. No customer, payment or production readiness is claimed.

**Trade-offs** • Run on the existing 8 GB GPU with one local Qwen3 4B request at a time. Use scripted tests for scale and separate live runs for agent behavior. No cloud account, paid GPU or domain is necessary for the local path. The ₹0 target assumes existing hardware, internet and electricity. Hosting or payment processing may cost money and are outside this starter.

**Keep the two databases separate.** The local lab stores raw, synthetic traces. The proposed shared service receives only explicitly approved counts. Never expose the development Compose database or default password. Keep pilot records in a private location outside the public code tree. Use the empty CSVs under business/templates as masters.

## Checkpoints

| Session | Decision |
|---|---|
| 1.7 | Does the naive agent produce the duplicate, and is R08's control frozen? |
| 2.7 | Does the guard reach zero duplicates on R01–R08 under every policy? |
| 3.7 | Are live runs, replay and concurrency results recorded with digest and hardware? |
| 4.7 | Can one command reproduce every table, and is a public name chosen? |
| 5.7 | Does one external developer get a correct result unaided? |
| 6.7 | Is the repo public, installable and every claim backed by `benchmarks/published/`? |

The six-week roadmap sets the current priorities. The original engineering tasks remain as implementation detail; their day numbers describe an older track. `business/ROADMAP-12-week.md` and `ReplayLab-Guide.html` are the parked commercial tracker — not scheduled.
