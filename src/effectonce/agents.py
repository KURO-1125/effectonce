"""Scripted agents: two baselines and the guarded reference implementation."""
from __future__ import annotations

from .contracts import Intent
from .guard import Guard, Outcome, derive_key
from .provider import (
    IdempotencyConflict,
    PartialBatchError,
    ProviderTimeout,
    RateLimited,
    RefundProvider,
    RefundRejected,
    ServiceUnavailable,
)


class _RetryLoopAgent:
    """Retries ambiguous and rate-limited failures up to max_attempts. Key choice differs by subclass."""

    def __init__(self, provider: RefundProvider, max_attempts: int = 3):
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self._provider = provider
        self._max_attempts = max_attempts
        self.callbacks_received = 0

    def _key_for(self, intent: Intent) -> str:
        raise NotImplementedError

    def handle_intent(self, intent: Intent) -> Outcome:
        for _ in range(self._max_attempts):
            key = self._key_for(intent)
            try:
                receipt = self._provider.refund(key, intent.order_id, intent.amount_paise)
            except (ProviderTimeout, RateLimited, ServiceUnavailable, PartialBatchError):
                continue
            except (RefundRejected, IdempotencyConflict) as exc:
                return Outcome(intent.intent_id, "failed", reason=str(exc))
            return Outcome(intent.intent_id, "resolved", receipt=receipt)
        return Outcome(intent.intent_id, "unresolved", reason="attempt_budget_exhausted")

    def on_receipt(self, receipt) -> str:
        self.callbacks_received += 1
        return "ignored"


class NaiveAgent(_RetryLoopAgent):
    """Fresh idempotency key on every attempt. Reproduces the duplicate-refund bug."""

    def __init__(self, provider: RefundProvider, max_attempts: int = 3):
        super().__init__(provider, max_attempts)
        self._keys_issued = 0

    def _key_for(self, intent: Intent) -> str:
        self._keys_issued += 1
        return f"{intent.intent_id}-k{self._keys_issued}"


class StableKeyAgent(_RetryLoopAgent):
    """One deterministic key per intent, with no authorization check, ledger or read-back."""

    def _key_for(self, intent: Intent) -> str:
        return derive_key(intent.intent_id)


class GuardedAgent:
    def __init__(self, guard: Guard):
        self.guard = guard

    def handle_intent(self, intent: Intent) -> Outcome:
        return self.guard.refund(intent)

    def on_receipt(self, receipt) -> str:
        return self.guard.on_receipt(receipt)
