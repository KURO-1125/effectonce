# Launch drafts (roadmap 6.5)

**Status:** prep only — **nothing has been posted**. This file holds claim-safe copy for
the launch after the external gates are done. Record every post, reply and filed issue in
[findings/6.5-launch.md](findings/6.5-launch.md). Do not post before the preconditions are
checked.

## Preconditions

- [x] 6.2 published: `pip install effectonce==0.1.0` verified in a fresh environment,
      TestPyPI and PyPI uploads recorded in [evidence.md](evidence.md), and the final
      `v0.1.0` tag plus GitHub release notes exist.
- [ ] 6.3 demo recorded: 60–90 s video available at a stable URL and a GIF added to
      `README.md`; record the date, commit and file in [evidence.md](evidence.md).
- [ ] Article live: publish [ARTICLE.md](ARTICLE.md) (or your platform's copy), record its
      URL in `docs/ARTICLE.md`, `README.md` and [evidence.md](evidence.md).
- [x] Quickstart verified from the public tag at `8d948f4`. The [release CI matrix](https://github.com/KURO-1125/effectonce/actions/runs/52728279898) passed all six jobs.
- [ ] Re-read [CLAIMS.md](CLAIMS.md): use only audited numbers, keep scripted and live
      results separate, and keep external tools marked untested.
- [ ] Read each community's self-promotion rules and follow them; disclose that you are
      the author. Do not ask for upvotes, do not argue, and do not post the same text to
      every community in one burst.

## Channel plan

1. Show HN (one post, plain text or link to the public repo).
2. r/Python (one post; follow the subreddit's current self-promotion rules).
3. Two or three agent-framework or local-LLM communities (Discord/Slack/GitHub
   Discussions/forum where showing a project is allowed). Pick places where people build
   tool-calling agents; personalize the first sentence.
4. Optional: a short article-share post on a developer blog/LinkedIn/Mastodon if you
   publish the article there.

## Copy-paste: Show HN

**Title:** `Show HN: EffectOnce – a local fault harness for duplicate agent refunds`

**Body:**

```text
I built EffectOnce, a small local-first Python guard and fault harness for side-effecting
agent tool calls, starting with refunds. It asks a narrow question: if an agent retries a
refund after a lost response, what in the runtime prevents a second payout, and what
evidence shows what actually committed?

Repo: https://github.com/KURO-1125/effectonce
PyPI: https://pypi.org/project/effectonce/
Demo: [recorded demo URL]
Write-up: [article URL]

What it does:
- runs naive, same_key and guard policies against a keyed payment-provider double with
  deterministic faults (lost responses, late commits, stale reads, 429/503, duplicate
  deliveries, partial batches);
- records intents, attempts, keys and committed effects in SQLite, and reconciles an
  ambiguous timeout by reading back by key before retrying;
- replays saved traces offline and renders single-file HTML reports that show FAILED,
  UNRESOLVED and INCOMPLETE states explicitly instead of hiding them.

Measured locally on one laptop (synthetic data, no real payments):
- Scripted matrix: 10,000 executions across 5,000 matched inputs x 2 strategies. naive
  duplicated 20% of refunds (1,000/5,000); same_key duplicated 0%, with a caveat that the
  fake provider honors idempotency keys, so that result is partly by construction.
- Live batch: 120 runs with qwen3:4b. naive passed 25/40 with 15 extra effects; same_key
  and guard each passed 40/40. same_key matching guard is an honest limit of that batch.

It is Python-only and assumes your provider honors idempotency keys or supports key lookup.
No real payment SDK, webhook or production integration was tested. The benchmark tables,
failure paths and limits are in the repo:
https://github.com/KURO-1125/effectonce/blob/main/docs/CLAIMS.md

Feedback I am looking for: whether the guard contract matches real provider behavior,
whether the failure/report states are understandable, and what would make it useful in a
real agent stack.
```

## Copy-paste: r/Python

**Title:** `EffectOnce – a local Python guard and fault-injection harness for side-effecting agent retries (MIT)`

**Body:**

```text
Hi r/Python — I built EffectOnce, a local-first Python package and CLI for testing what
happens when an agent retries a refund after a timeout. It includes a keyed fake payment
provider, deterministic faults, a SQLite intent ledger, a guard with read-back
reconciliation, offline trace replay and single-file HTML reports. MIT licensed.

Repo: https://github.com/KURO-1125/effectonce
PyPI: https://pypi.org/project/effectonce/
Demo: [recorded demo URL]
Write-up: [article URL]

Quick example:
  effectonce run --case R03 --policy naive --seed 7   # exit 1, two committed refunds
  effectonce run --case R03 --policy guard --seed 7   # exit 0, one committed refund
  effectonce report .effectonce/runs/R03-naive-s7.json

What I measured on the development laptop (synthetic data):
- 10,000-run scripted matrix (5,000 matched inputs x naive/same_key): naive duplicated
  20% of refunds, same_key 0% (0 missing under both).
- 120-run live batch with qwen3:4b: naive passed 25/40 with 15 extra effects; same_key and
  guard each 40/40.
- The scripted key result is partly by construction because the provider honors keys, and
  same_key matching guard in the live batch is a real limitation of that experiment.

Limits: Python only; needs a provider that honors idempotency keys or supports key lookup;
the ledger is local SQLite; no production payment integration was tested. Details:
https://github.com/KURO-1125/effectonce/blob/main/docs/CLAIMS.md

I would appreciate feedback on the API, the failure/report output, and whether the fault
harness covers the retry cases you see in your own tool-calling code.
```

## Copy-paste: agent-framework / local-LLM community

Short version for Discord/Slack/forum posts where links are allowed:

```text
Sharing a small MIT Python project for people building tool-calling agents: EffectOnce
(https://github.com/KURO-1125/effectonce). It is a local fault harness + guard for
side-effecting calls like refunds. You can run naive/same_key/guard policies against a
keyed fake payment provider, inject lost-response/late-commit/stale-read/429/503 faults,
replay saved traces offline, and get a single-file HTML report showing duplicate writes or
explicit unresolved states.

Local measurements (synthetic, one laptop): in a 10,000-execution scripted matrix naive
duplicated 20% vs 0% for same_key; in a 120-run live batch with qwen3:4b naive had 15 extra
effects across 40 runs while same_key and guard each passed 40/40. Caveats and limits are
in https://github.com/KURO-1125/effectonce/blob/main/docs/CLAIMS.md — it is Python-only,
assumes provider idempotency-key support, and no production payment integration was tested.
Feedback on the guard contract or what you would need in your stack is welcome.
```

Longer version for a GitHub Discussion or forum thread:

```text
I maintain EffectOnce, a local-first Python guard and fault harness for side-effecting
agent tool calls (refunds first): https://github.com/KURO-1125/effectonce

The problem it targets: an agent's refund call times out after the provider committed it,
the agent retries with a fresh key, and the customer gets paid twice while the trace says
success. EffectOnce keeps the intent key stable, records attempts before the call, reads
back by key after an ambiguous timeout, and leaves mismatches unresolved instead of
reported as success.

If you are building agent tool loops, the parts that might be useful are the deterministic
fault matrix (R01–R08 plus adversarial cases), the offline trace replay, the explicit
non-pass report states, and the provider-shaped HTTP example showing idempotency headers
and redacted logs.

What it is not: a production payment integration, a cross-language sidecar, or a claim of
universal exactly-once execution. It is Python-only, uses local SQLite, and requires a
provider that honors idempotency keys or supports key lookup. Measured results and limits:
https://github.com/KURO-1125/effectonce/blob/main/docs/CLAIMS.md

I would value feedback on the guard state machine, the report vocabulary and the
fault cases that matter in your agent stack.
```

## Copy-paste: article share blurb

```text
Agents report success in 90% of episodes where they duplicate an effect (LIMBO). I wrote
about what a small runtime guard can actually enforce when an agent retries a refund after
a lost response — deterministic intent keys, write-ahead attempts, read-back by key,
explicit unresolved states — and where the approach stops applying:
[article URL]

Code, synthetic benchmark tables and limits (MIT, Python): https://github.com/KURO-1125/effectonce
```

## After posting

- Log each post in [findings/6.5-launch.md](findings/6.5-launch.md) with date, URL and
  channel.
- Answer questions from the repository evidence; correct mistakes openly and link the
  fixing commit.
- File a GitHub issue for every reproducible bug or concrete request; label feedback
  separately from defects. Do not create fake issues or inflate counts.
- Do not edit benchmark results in response to launch comments; annotate limits in docs.
- Tick 6.5 in `ROADMAP.md` only after the posts exist, issues are filed and feedback is
  logged with dates.
