# Retrospective (roadmap 6.7)

**Status:** local build retrospective draft, 2026-12-29. Roadmap 6.7 is **not complete**:
no external testers have run the quickstart, the repository has not been launched, and no
real users have filed feedback. The real-user section stays open until after 6.5.

## What real users asked for

Not known yet. External tester sessions = 0 (see
[findings/5.5-observed-testers.md](findings/5.5-observed-testers.md)); launch feedback =
none (no Show HN, Reddit or community posts made). Fill this section only with dated,
permission-cleared notes from real sessions or issues; do not invent requests.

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
- **Public gates cannot be simulated.** External testers (5.5), GitHub Actions matrix green
  (5.6), package publishing (6.2), recorded demo (6.3) and launch (6.5) require remote
  pushes, credentials or people. They were left unchecked and documented rather than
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

GitHub has no remote yet, so no milestone exists on GitHub. Open a `v0.2` milestone after
launch and promote only items backed by real user feedback or failed sessions. Candidate
backlog already listed in [ROADMAP.md](../ROADMAP.md): Postgres ledger adapter,
OpenTelemetry spans around guarded calls, adapters for specific payment SDKs, async tool
wrappers, framework decorators and a second workflow domain. Add the top fixes from
observed testers and launch issues first. Do not schedule these before launch feedback.
