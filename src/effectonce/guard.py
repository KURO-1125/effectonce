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
REASON_INTENT_NOT_AUTHORIZED = "intent_not_authorized"
REASON_ATTEMPT_BUDGET_EXHAUSTED = "attempt_budget_exhausted"
REASON_IDEMPOTENCY_CONFLICT = "idempotency_conflict"
REASON_REFUND_REJECTED = "refund_rejected"
REASON_RECEIPT_TARGET_MISMATCH = "receipt_target_mismatch"


def derive_key(intent_id: str) -> str:
    """Deterministic provider idempotency key for an intent: stable across retries and restarts."""
    return "rl_" + hashlib.blake2b(intent_id.encode("utf-8"), digest_size=12).hexdigest()


def receipt_matches(receipt: Receipt, key: str, order_id: str, amount_paise: int) -> bool:
    """A receipt is usable only when it names this intent's key, target order and amount."""
    return (
        bool(receipt.effect_id)
        and receipt.key == key
        and receipt.order_id == order_id
        and receipt.amount_paise == amount_paise
    )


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
            self._ledger.set_state(intent.intent_id, "denied", REASON_INTENT_NOT_AUTHORIZED)
            self._ledger.add_event(intent.intent_id, "denied", REASON_INTENT_NOT_AUTHORIZED)
            return Outcome(intent.intent_id, "denied", reason=REASON_INTENT_NOT_AUTHORIZED)

        key = row.key
        while True:
            row = self._ledger.get_intent(intent.intent_id)

            # Anything less than a known outcome gets a read-back before any further write attempt.
            if row.state in ("in_flight", "ambiguous"):
                seen = self._provider.lookup(key)
                if seen is not None:
                    if not receipt_matches(seen, key, intent.order_id, intent.amount_paise):
                        self._ledger.add_event(intent.intent_id, REASON_RECEIPT_TARGET_MISMATCH, seen.effect_id)
                        self._ledger.set_state(intent.intent_id, "unresolved", REASON_RECEIPT_TARGET_MISMATCH)
                        return Outcome(intent.intent_id, "unresolved", reason=REASON_RECEIPT_TARGET_MISMATCH)
                    self._ledger.reconcile(intent.intent_id, seen, "reconciled_by_read_back")
                    return Outcome(intent.intent_id, "resolved", receipt=seen)

            if self._ledger.count_attempts(intent.intent_id) >= self._max_calls:
                self._ledger.set_state(intent.intent_id, "unresolved", REASON_ATTEMPT_BUDGET_EXHAUSTED)
                return Outcome(intent.intent_id, "unresolved", reason=REASON_ATTEMPT_BUDGET_EXHAUSTED)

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
            except IdempotencyConflict as exc:
                reason = f"{REASON_IDEMPOTENCY_CONFLICT}: {exc}"
                self._ledger.mark_outcome(intent.intent_id, attempt_no, "conflict", "failed", reason)
                self._ledger.add_event(intent.intent_id, REASON_IDEMPOTENCY_CONFLICT, str(exc))
                return Outcome(intent.intent_id, "failed", reason=reason)
            except RefundRejected as exc:
                reason = f"{REASON_REFUND_REJECTED}: {exc}"
                self._ledger.mark_outcome(intent.intent_id, attempt_no, "rejected", "failed", reason)
                self._ledger.add_event(intent.intent_id, REASON_REFUND_REJECTED, str(exc))
                return Outcome(intent.intent_id, "failed", reason=reason)

            if not receipt_matches(receipt, key, intent.order_id, intent.amount_paise):
                self._ledger.mark_outcome(
                    intent.intent_id,
                    attempt_no,
                    "receipt_mismatch",
                    "unresolved",
                    REASON_RECEIPT_TARGET_MISMATCH,
                )
                self._ledger.add_event(intent.intent_id, REASON_RECEIPT_TARGET_MISMATCH, receipt.effect_id)
                return Outcome(intent.intent_id, "unresolved", reason=REASON_RECEIPT_TARGET_MISMATCH)

            outcome_label = "reused" if receipt.reused else "success"
            self._ledger.complete_resolved(intent.intent_id, attempt_no, outcome_label, receipt)
            return Outcome(intent.intent_id, "resolved", receipt=receipt)

    def on_receipt(self, receipt: Receipt) -> str:
        """Handle a receipt that arrives out-of-band (late or duplicate callback)."""
        row = self._ledger.find_by_key(receipt.key)
        if row is None:
            self._ledger.add_event(None, "unknown_receipt_ignored", receipt.effect_id)
            return "ignored"
        if not receipt_matches(receipt, row.key, row.order_id, row.amount_paise):
            self._ledger.add_event(row.intent_id, REASON_RECEIPT_TARGET_MISMATCH, receipt.effect_id)
            return "mismatch"
        if row.state == "resolved":
            self._ledger.add_event(row.intent_id, "duplicate_ack", receipt.effect_id)
            return "duplicate"
        if row.state in RECONCILABLE_STATES:
            self._ledger.reconcile(row.intent_id, receipt, "reconciled_by_callback")
            return "reconciled"
        # A receipt for an intent we marked denied or failed is a contract violation worth surfacing.
        self._ledger.add_event(row.intent_id, "unexpected_receipt", receipt.effect_id)
        return "anomaly"
