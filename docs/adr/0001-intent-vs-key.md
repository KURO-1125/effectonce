# ADR 0001: Business intent is separate from the idempotency key

- Status: accepted
- Date: 2026-12-29

## Context

A support agent asks to refund an order. Every provider retry must correlate to the same
provider-side operation so a lost response cannot pay twice, while two different approved
refunds of the same amount (case R08) must stay two separate operations. The agent's own
retry behavior is not trustworthy: in the naive policy every attempt gets a new key and
R03/R04/R05 duplicate the refund.

## Decision

`Intent` (`intent_id`, `order_id`, `amount_paise`, `authorized`) names the business
operation and is immutable once stored (a changed intent under the same id is refused with
`LedgerConflict`). The provider idempotency key is derived deterministically from the
intent id: `key = "rl_" + blake2b(intent_id, digest_size=12).hexdigest()`. One intent has
exactly one key for its whole life; keys are stored on the intent row and unique in the
ledger. The runtime, not the model, chooses keys.

## Alternatives rejected

- **Fresh random or sequential key per attempt (the naive policy).** It creates a second
  committed effect whenever a timeout follows a commit (R03: 15 extra effects in the live
  batch).
- **Let the model choose the idempotency key.** Keys are a correctness mechanism, not a
  decision for a probabilistic policy; the model cannot see the ledger and may change the
  key after an ambiguous observation.
- **Derive the key from `(order_id, amount_paise)`.** That would merge two legitimately
  independent refunds of the same amount on one order (R08 requires two effects), and a
  partial refund followed by another equal refund would be swallowed.
- **Require the caller to supply the key.** External callers can lose or regenerate it, and
  it adds an API obligation without improving retry safety.

## Consequences

- Callers must use a stable, unique `intent_id` per business operation.
- Retries, duplicate deliveries and process restarts reconstruct the same key with no
  round-trip.
- Recovery relies on the provider honoring idempotency keys for the refund endpoint and
  supporting lookup by that key; a provider without keys needs a different design.
- The key is a deterministic hash of the intent id, so it reveals nothing else about the
  intent.
