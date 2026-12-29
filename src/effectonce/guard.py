"""Guard: keeps one authorized intent to at most one committed effect."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .contracts import Intent
from .ledger import Ledger
from .provider import (
    IdempotencyConflict,
    PartialBatchError,
    ProviderTimeout,
    RateLimited,
    Receipt,
    RefundProvider,
    RefundRejected,
    ServiceUnavailable,
)

RECONCILABLE_STATES = ("pending", "in_flight", "ambiguous", "unresolved")


def derive_key(intent_id: str) -> str:
    """Deterministic provider idempotency key for an intent: stable across retries and restarts."""
    return "rl_" + hashlib.blake2b(intent_id.encode("utf-8"), digest_size=12).hexdigest()


@dataclass(frozen=True)
class Outcome:
    intent_id: str
    state: str
    receipt: Receipt | None = None
    reason: str | None = None
    duplicate: bool = False

    @property
    def claim(self) -> str:
        return {"resolved": "success"}.get(self.state, self.state)


class Guard:
    def __init__(self, provider: RefundProvider, ledger: Ledger, max_calls: int = 3):
        if max_calls < 1:
            raise ValueError("max_calls must be >= 1")
        self._provider = provider
        self._ledger = ledger
        self._max_calls = max_calls

    @property
    def ledger(self) -> Ledger:
        return self._ledger

    def refund(self, intent: Intent) -> Outcome:
        row = self._ledger.upsert_intent(intent, derive_key(intent.intent_id))

        if row.state == "resolved":
            self._ledger.add_event(intent.intent_id, "duplicate_delivery_skipped", "already resolved")
            return Outcome(intent.intent_id, "resolved", receipt=self._ledger.effect_for(intent.intent_id), duplicate=True)
        if row.state in ("denied", "failed", "unresolved"):
            return Outcome(intent.intent_id, row.state, reason=row.reason)
        if not intent.authorized:
            self._ledger.set_state(intent.intent_id, "denied", "intent_not_authorized")
            self._ledger.add_event(intent.intent_id, "denied", "intent_not_authorized")
            return Outcome(intent.intent_id, "denied", reason="intent_not_authorized")

        key = row.key
        while True:
            row = self._ledger.get_intent(intent.intent_id)

            # Anything less than a known outcome gets a read-back before any further write attempt.
            if row.state in ("in_flight", "ambiguous"):
                seen = self._provider.lookup(key)
                if seen is not None:
                    self._ledger.reconcile(intent.intent_id, seen, "reconciled_by_read_back")
                    return Outcome(intent.intent_id, "resolved", receipt=seen)

            if self._ledger.count_attempts(intent.intent_id) >= self._max_calls:
                self._ledger.set_state(intent.intent_id, "unresolved", "attempt_budget_exhausted")
                return Outcome(intent.intent_id, "unresolved", reason="attempt_budget_exhausted")

            attempt_no = self._ledger.begin_attempt(intent.intent_id, key)
            try:
                receipt = self._provider.refund(key, intent.order_id, intent.amount_paise)
            except ProviderTimeout:
                self._ledger.mark_outcome(intent.intent_id, attempt_no, "timeout", "ambiguous", "provider_timeout")
                continue
            except PartialBatchError:
                # The batch response says something committed; never assume it was nothing.
                self._ledger.mark_outcome(
                    intent.intent_id, attempt_no, "partial_batch", "ambiguous", "partial_batch_unverified"
                )
                continue
            except RateLimited:
                # Definite non-commit: same-key retry is safe; attempt budget bounds the loop.
                self._ledger.mark_outcome(intent.intent_id, attempt_no, "rate_limited", "pending", "rate_limited")
                continue
            except ServiceUnavailable:
                # 503-style definite non-commit: same-key retry is safe; attempt budget bounds the loop.
                self._ledger.mark_outcome(
                    intent.intent_id, attempt_no, "service_unavailable", "pending", "service_unavailable"
                )
                continue
            except (RefundRejected, IdempotencyConflict) as exc:
                self._ledger.mark_outcome(intent.intent_id, attempt_no, "rejected", "failed", str(exc))
                return Outcome(intent.intent_id, "failed", reason=str(exc))

            outcome_label = "reused" if receipt.reused else "success"
            self._ledger.complete_resolved(intent.intent_id, attempt_no, outcome_label, receipt)
            return Outcome(intent.intent_id, "resolved", receipt=receipt)

    def on_receipt(self, receipt: Receipt) -> str:
        """Handle a receipt that arrives out-of-band (late or duplicate callback)."""
        row = self._ledger.find_by_key(receipt.key)
        if row is None:
            self._ledger.add_event(None, "unknown_receipt_ignored", receipt.effect_id)
            return "ignored"
        if row.state == "resolved":
            self._ledger.add_event(row.intent_id, "duplicate_ack", receipt.effect_id)
            return "duplicate"
        if row.state in RECONCILABLE_STATES:
            self._ledger.reconcile(row.intent_id, receipt, "reconciled_by_callback")
            return "reconciled"
        # A receipt for an intent we marked denied or failed is a contract violation worth surfacing.
        self._ledger.add_event(row.intent_id, "unexpected_receipt", receipt.effect_id)
        return "anomaly"
