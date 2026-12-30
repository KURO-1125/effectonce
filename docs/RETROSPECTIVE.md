# Retrospective (roadmap 6.7)

**Status:** local build retrospective draft, prep updated 2026-12-30. Roadmap 6.7 is **not
complete**: no external testers have run the quickstart, the repository has not been
launched, and no real users have filed feedback. The real-user section stays open until
after 6.5; launch drafts and the response log template are in
[docs/LAUNCH.md](LAUNCH.md) and [findings/6.5-launch.md](findings/6.5-launch.md).

## What real users asked for

Not known yet. External tester sessions = 0 (see
[findings/5.5-observed-testers.md](findings/5.5-observed-testers.md)); launch feedback =
none (no Show HN, Reddit or community posts made; drafts are ready, nothing posted). Fill
this section only with dated, permission-cleared notes from real sessions or issues; do
not invent requests.

## What broke during the build, and what changed

- **Lost-response duplicate (core motivating failure).** The naive policy retried R03 with
  a fresh key and left two effects; fixed by the deterministic key policy and guard
  read-back before retry, with evidence in the acceptance suite and published live batch.
- **Model garbled the intent ID.** During development `qwen3:4b` produced `R0:1-I1` after
  the first observation; fixed by restating `Request intent_id:` before the observation
  payload. The prompt hash identifies the final prompt; the earlier failed attempt is not
  published.
- **Published artifact hash drift.** Line-ending/newline handling changed the JSONL bytes;
  fixed by writing LF newlines and hashing raw bytes (`c65495c`, `b255810`), then
  regenerating published artifacts from the rename commit `b1909fd`.
- **Guard trusted mismatched receipts.** The 5.4 adversarial pass found that direct,
  read-back and callback receipts were not checked against the stored intent's key, target
  order and amount. Added `receipt_matches`, named reason constants,
  `ReceiptTargetMismatch` and 14 adversarial tests (`af24850`).
- **Simultaneous first open of a fresh SQLite file.** The first GitHub Actions matrix run
  failed on Ubuntu/Python 3.12 because both concurrency-test processes ran
  `PRAGMA journal_mode = WAL` at the same instant and SQLite returned `database is locked`
  without waiting for `busy_timeout`. Added a short locked-retry around SQLite startup in
  the ledger and test provider (`8cac574`); the guard invariant did not change.
- **Public gates cannot be simulated.** External testers (5.5), package publishing (6.2),
  recorded demo (6.3), launch (6.5) and a stranger's under-a-minute issue check (6.1) need
  people, credentials or a public audience. The repository push, metadata, templates and
  CI matrix were done and recorded; the remaining gates were left unchecked rather than
  marked done.

## What I would cut

- The parked commercial and hosted-service plan: kept out of the repository and package;
  the build stayed a local-first Python guard and harness.
- A multi-host Postgres/Docker deployment for v0.1: SQLite is the default and documented
  as local-only. The container/compose files are local planning kit, not shipped.
- Broad framework adapters or a second domain before a real user asks: none were built.
- Unverified competitor comparisons: existing ReplayLab, LIMBO and RecoveryBench remain
  explicitly **untested** by this project instead of claiming a head-to-head result.

## What to keep

- Separate synthetic scripted evidence from live model evidence, and name the source
  commit for each.
- Keep the plain-pytest baseline in the comparison; it shows the real alternative and
  makes the extra complexity defend itself.
- Keep non-pass report states (`UNRESOLVED`, `INCOMPLETE`, `REPLAY DIVERGENCE`) instead of
  treating missing evidence as success.

## `v0.2` milestone — candidates only, not opened

The repository is public at <https://github.com/KURO-1125/effectonce> since 2026-12-30, but
no `v0.2` milestone has been opened yet. Open it after launch and promote only items backed
by real user feedback or failed sessions. Candidate
backlog already listed in [ROADMAP.md](../ROADMAP.md): Postgres ledger adapter,
OpenTelemetry spans around guarded calls, adapters for specific payment SDKs, async tool
wrappers, framework decorators and a second workflow domain. Add the top fixes from
observed testers and launch issues first. Do not schedule these before launch feedback.
