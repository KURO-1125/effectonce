# Agents report success in 90% of episodes where they duplicate

*Draft — not published. Public repository: <https://github.com/KURO-1125/effectonce>.
This article links to files in that public repository so it can be copy-pasted into an
external platform; add the live article URL here only after publication. EffectOnce is a
local-first Python guard and fault harness for side-effecting agent tool calls.*

An agent calls a refund tool. The request times out. The agent retries, the retry succeeds,
and the agent reports success. In many of those episodes the first call had already
committed, so the customer was paid twice.

This is not a hypothetical failure mode. LIMBO, a 2026 research benchmark for LLM agents,
reports that agents claimed success in 90% of episodes where they duplicated an effect.
Its deterministic sandbox covers six services and twelve fault modes and grades episodes
against a ledger of committed effects; adding idempotency keys lowered the duplicate rate
from 28% to 4% in that study ([LIMBO, arXiv:2609.29095](https://arxiv.org/abs/2609.29095),
abstract checked 2026-12-29). Those numbers are LIMBO's findings, not a reproduction by
this project.

EffectOnce asks a narrower engineering question: if a support agent retries a refund after
a lost response, what in the runtime prevents a second payment, and what evidence shows the
outcome?

## Why a retry duplicates

A timeout is ambiguous. It can mean the provider rejected the request before committing
(`timeout_before_commit`), or it can mean the provider committed the effect and the
response was lost (`timeout_after_commit`). The agent sees the same timeout in both cases.

In EffectOnce's scripted R03 case, the naive policy responds by retrying with a fresh
idempotency key. The provider treats that as a new intent and commits a second refund. The
trace records two writes, `R03-I1-k1` and `R03-I1-k2`, and the acceptance check fails with
`actual=[('order-7', 500000), ('order-7', 500000)]`.

A stable key helps only if the provider actually honors it and the runtime keeps using
it. In EffectOnce's live batch with `qwen3:4b`, the `naive` policy failed R03, R04 and R05
on all five seeds: 15 extra committed effects across 40 runs. After the lost response or
duplicate delivery it sent a second write with a new key and still claimed success in the
representative failure traces ([live batch details](https://github.com/KURO-1125/effectonce/blob/main/benchmarks/published/README.md)).

## What the guard adds

EffectOnce separates the business intent from the provider idempotency key and keeps an
intent ledger. The guard's contract is:

- derive one deterministic key per intent (`rl_` + a 12-byte BLAKE2b digest) and reuse it
  for every attempt;
- record attempts before calling the provider and track the outcome as `pending`,
  `in_flight`, `ambiguous`, `resolved`, `failed`, `denied` or `unresolved`;
- after an ambiguous timeout, read back by key before retrying; a matching receipt
  resolves the intent without another write;
- validate direct, read-back and callback receipts against the stored intent's key, target
  order, amount and non-empty effect id;
- cap attempts with a budget, refuse unauthorized intents, and leave mismatches `unresolved`
  rather than declaring success ([guard design](https://github.com/KURO-1125/effectonce/blob/main/docs/GUARD.md)).

The failure paths are named and tested: same-key changed args become
`idempotency_conflict`, a rejected target becomes `refund_rejected`, a mismatched receipt
becomes `receipt_target_mismatch` or ledger `ReceiptTargetMismatch`, an exhausted budget
becomes `attempt_budget_exhausted`, and an unauthorized intent is `denied` with zero
provider calls ([adversarial cases and limits](https://github.com/KURO-1125/effectonce/blob/main/docs/ADVERSARIAL.md)).
At commit `4fc7e8f`, [156 tests passed locally](https://github.com/KURO-1125/effectonce/blob/main/docs/evidence.md).

## What was measured

All benchmark inputs are synthetic. The numbers come from one laptop, not production
traffic or a real payment provider.

### Scripted matrix (deterministic, 10,000 executions)

Source commit `b1909fd`, frozen rows in
[`benchmarks/published/scripted-matrix/`](https://github.com/KURO-1125/effectonce/tree/main/benchmarks/published/scripted-matrix/),
summary in [results.md](https://github.com/KURO-1125/effectonce/blob/main/benchmarks/published/results.md). The matrix compares `naive`
against `same_key` over 5,000 matched single-refund inputs (1,000 seeds × five fault plans:
clean, timeout before commit, timeout after commit, rate limited, service unavailable),
with at most two provider calls per intent. `guard` is not one of the two strategies in
this matrix.

| Strategy | Duplicate | Missing | Exact success |
|---|---:|---:|---:|
| `naive` | 1,000/5,000 (20.00%) | 0/5,000 (0.00%) | 4,000/5,000 (80.00%) |
| `same_key` | 0/5,000 (0.00%) | 0/5,000 (0.00%) | 5,000/5,000 (100.00%) |

There were 0 infrastructure errors in 10,000 submitted executions and 5,000 completed
pairs. Relative duplicate reduction was 100.00% (-20.00 percentage points) with no increase
in missing effects.

Read that carefully: a stable key removes matching duplicates by construction in a
provider that honors idempotency keys and supports key-addressable lookup. The matrix shows
the runtime propagates the same key across retries. It is not evidence of universal
exactly-once execution.

### Live batch (`qwen3:4b`, 120 runs)

Source commit `b1909fd`, raw traces under
[`benchmarks/published/live-batch/`](https://github.com/KURO-1125/effectonce/tree/main/benchmarks/published/live-batch/), summary in
[published README](https://github.com/KURO-1125/effectonce/blob/main/benchmarks/published/README.md). One model (`qwen3:4b`, Q4_K_M), one
prompt, eight synthetic cases (R01–R08), three policies, five seeds.

| Policy | Passed (valid runs) | Extra effects | Notes |
|---|---:|---:|---|
| `naive` | 25/40 | 15 | Failed R03, R04, R05 on every seed |
| `same_key` | 40/40 | 0 | Stable key avoided the duplicate |
| `guard` | 40/40 | 0 | Also used read-back and ledger reconciliation |

Planned 120, valid 120, passed 105, failed 15, 0 infrastructure errors, 0 not run. Offline
replay of all 120 published traces produced identical replayed histories and 120/120
verdict matches without model inference.

The honest limit here is that `same_key` also scored 40/40. With this prompt the model
retried with `write`, so a stable key alone was enough for these cases; `guard` adds
read-back, authorization, callback reconciliation and an attempt budget, which this
model/prompt pair did not separate from `same_key`. Those extra paths are exercised by the
scripted acceptance suite and targeted tests. Five seeds at
temperature 0.7 are not independent samples of a population.

## Where the guard does not apply

- **Python only.** It is a Python package and local harness, not a cross-language sidecar.
- **The provider must cooperate.** If the provider ignores idempotency keys, does not
  support key-addressable lookup, or silently overwrites a key with new arguments, the
  guard cannot guarantee one committed effect. Same-key conflict detection depends on
  provider enforcement.
- **Authorization is trusted input.** `Intent.authorized` is a boolean; EffectOnce does not
  authenticate an approver or sign intents. Real approval checks belong before the guard.
- **Receipts are not cryptographic proof.** The guard checks key, order, amount and a
  non-empty effect id; it cannot prove the provider actually moved money. A wrong-target
  commit with a mismatched receipt is left `unresolved`, not reversed.
- **Callbacks are unauthenticated.** `Guard.on_receipt` assumes the caller verified a
  webhook signature.
- **The ledger is local SQLite.** It is not multi-host, tamper-proof against filesystem
  access, or a replacement for a database transaction boundary.
- **No production integration was tested.** The scripted provider is in-process, the HTTP
  stub is a local teaching double, and no real payment SDK, webhook endpoint or network
  race was exercised. This is not a claim about production losses, customer impact or a
  hosted service.

## Prior art and related tools

LIMBO is the prior art for the problem framing and the ledger-graded evaluation of
duplicate side effects across models, harnesses and tool contracts. EffectOnce does not
replace it and did not reproduce it.

RecoveryBench (PyPI `0.1.0`) is the closest direct alternative among installable tools; its
published page lists fault injection, an append-only effect ledger, duplicate/missing checks,
an evaluator, reports and optional container isolation. It was not installed or timed for
this article, so no head-to-head claim is made. The existing ReplayLab product
(`replaylab.symblee.io`) focuses on capture/replay and regression guards, an adjacent
problem; the name collision is unrelated. A plain pytest fixture of about 50 lines also
catches this one lost-response duplicate case; a reusable guard has to earn its extra
complexity ([comparison with untested rows marked](https://github.com/KURO-1125/effectonce/blob/main/docs/DIFFERENTIATION.md)).

## Reproduce it

From a clone of the public repository (`git clone https://github.com/KURO-1125/effectonce.git`):

```bash
.venv/Scripts/python -m effectonce run --case R03 --policy naive --seed 7  # exit 1, duplicate
.venv/Scripts/python -m effectonce run --case R03 --policy guard --seed 7  # exit 0, one effect
.venv/Scripts/python -m effectonce replay benchmarks/published/live-batch/traces
.venv/Scripts/python -m pytest
```

The repository entry point is [README.md](https://github.com/KURO-1125/effectonce/blob/main/README.md); the evidence file for every claim
in this draft is [CLAIMS.md](https://github.com/KURO-1125/effectonce/blob/main/docs/CLAIMS.md), and the frozen benchmark tables are in
[benchmarks/published/results.md](https://github.com/KURO-1125/effectonce/blob/main/benchmarks/published/results.md). If you try the
guard on a real provider contract, the useful report is not "it worked" but which failure
path fired, which key was reused and what the committed-effect ledger shows.
