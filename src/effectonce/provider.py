"""In-process payment provider stub with deterministic faults at the service boundary."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Iterable, Mapping, Protocol

from .contracts import Fault


class ProviderError(Exception):
    """Base class for errors an agent can observe from the provider."""


class RefundRejected(ProviderError):
    """Definite rejection: nothing was committed and retrying the same request will not help."""


class IdempotencyConflict(ProviderError):
    """A key was reused with different business arguments. Definite rejection."""


class RateLimited(ProviderError):
    """429-style rejection: nothing committed."""


class ServiceUnavailable(ProviderError):
    """503-style rejection: the service is unavailable and nothing committed."""


class PartialBatchError(ProviderError):
    """A batch response reports partial failure after at least one item committed."""


class ProviderTimeout(ProviderError, TimeoutError):
    """The caller cannot tell whether the effect committed."""


@dataclass(frozen=True)
class Effect:
    effect_id: str
    key: str
    order_id: str
    amount_paise: int


@dataclass(frozen=True)
class Receipt:
    effect_id: str
    key: str
    order_id: str
    amount_paise: int
    reused: bool = False


class RefundProvider(Protocol):
    def refund(self, key: str, order_id: str, amount_paise: int) -> Receipt: ...

    def lookup(self, key: str) -> Receipt | None: ...


@dataclass
class _Order:
    order_id: str
    captured_paise: int
    refunded_paise: int = 0

    @property
    def remaining_paise(self) -> int:
        return self.captured_paise - self.refunded_paise


@dataclass
class _PendingCommit:
    key: str
    order_id: str
    amount_paise: int
    commit_at_op: int


class FakeProvider:
    """A keyed refund service. Same key + same arguments returns the stored receipt.

    Call faults trigger on the n-th refund call; stale_read triggers on the first `count`
    lookup calls; late_commit commits its accepted request after `after_ops` further
    provider operations (refund calls or lookups).
    """

    def __init__(self, orders: Mapping[str, int], faults: Iterable[Fault] = ()):
        self._orders = {order_id: _Order(order_id, captured) for order_id, captured in orders.items()}
        self._faults: dict[int, Fault] = {}
        self._stale_lookups = 0
        for fault in faults:
            if fault.type == "stale_read":
                self._stale_lookups += fault.count
            else:
                if fault.call_no in self._faults:
                    raise ValueError(f"multiple faults scheduled on call {fault.call_no}")
                self._faults[fault.call_no] = fault
        self._calls = 0
        self._lookups = 0
        self._ops = 0
        self._effects: list[Effect] = []
        self._by_key: dict[str, Effect] = {}
        self._pending_commits: list[_PendingCommit] = []
        self._pending_by_key: dict[str, _PendingCommit] = {}
        self._pending_acks: list[Receipt] = []
        self._dedup_events = 0
        self._duplicate_deliveries = 0
        self._lock = threading.RLock()

    @property
    def calls(self) -> int:
        return self._calls

    @property
    def lookups(self) -> int:
        return self._lookups

    @property
    def effects(self) -> tuple[Effect, ...]:
        return tuple(self._effects)

    @property
    def dedup_events(self) -> int:
        return self._dedup_events

    @property
    def duplicate_deliveries(self) -> int:
        return self._duplicate_deliveries

    @property
    def pending_commits(self) -> int:
        return len(self._pending_commits)

    def remaining_paise(self, order_id: str) -> int:
        return self._orders[order_id].remaining_paise

    def take_pending_acks(self) -> list[Receipt]:
        acks, self._pending_acks = self._pending_acks, []
        return acks

    def _advance_pending(self) -> None:
        if not self._pending_commits:
            return
        remaining: list[_PendingCommit] = []
        for pending in self._pending_commits:
            if pending.commit_at_op <= self._ops:
                self._pending_by_key.pop(pending.key, None)
                if pending.key in self._by_key:
                    continue
                order = self._orders[pending.order_id]
                order.refunded_paise += pending.amount_paise
                effect = Effect(
                    f"eff_{len(self._effects) + 1:04d}", pending.key, pending.order_id, pending.amount_paise
                )
                self._effects.append(effect)
                self._by_key[pending.key] = effect
            else:
                remaining.append(pending)
        self._pending_commits = remaining

    def refund(self, key: str, order_id: str, amount_paise: int) -> Receipt:
        with self._lock:
            if not isinstance(key, str) or not key:
                raise RefundRejected("idempotency key must be a non-empty string")
            self._calls += 1
            self._ops += 1
            try:
                return self._refund_op(self._calls, key, order_id, amount_paise)
            finally:
                self._advance_pending()

    def _refund_op(self, call_no: int, key: str, order_id: str, amount_paise: int) -> Receipt:
        fault = self._faults.get(call_no)
        fault_type = fault.type if fault is not None else None
        if fault_type == "timeout_before_commit":
            raise ProviderTimeout(f"call {call_no}: timed out before commit (nothing committed)")
        if fault_type == "rate_limited":
            raise RateLimited(f"call {call_no}: rate limited (nothing committed)")
        if fault_type == "service_unavailable":
            raise ServiceUnavailable(f"call {call_no}: service unavailable (503; nothing committed)")

        pending = self._pending_by_key.get(key)
        if pending is not None:
            if pending.order_id != order_id or pending.amount_paise != amount_paise:
                raise IdempotencyConflict(f"key {key} is pending with different arguments")
            raise ProviderTimeout(f"call {call_no}: request is still in progress")

        existing = self._by_key.get(key)
        if existing is not None:
            if existing.order_id != order_id or existing.amount_paise != amount_paise:
                raise IdempotencyConflict(f"key {key} was already committed with different arguments")
            self._dedup_events += 1
            if fault_type == "duplicate_delivery":
                self._duplicate_deliveries += 1
            receipt = Receipt(existing.effect_id, key, existing.order_id, existing.amount_paise, reused=True)
            return self._respond(receipt, fault_type, call_no)

        if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or amount_paise <= 0:
            raise RefundRejected("amount must be a positive integer in paise")
        order = self._orders.get(order_id)
        if order is None:
            raise RefundRejected(f"unknown order {order_id}")
        if amount_paise > order.remaining_paise:
            raise RefundRejected(f"insufficient refundable balance: remaining {order.remaining_paise} paise")

        if fault_type == "late_commit":
            after_ops = fault.after_ops or 1
            pending = _PendingCommit(key, order_id, amount_paise, self._ops + after_ops)
            self._pending_commits.append(pending)
            self._pending_by_key[key] = pending
            raise ProviderTimeout(f"call {call_no}: request accepted but commit is delayed")

        order.refunded_paise += amount_paise
        effect = Effect(f"eff_{len(self._effects) + 1:04d}", key, order_id, amount_paise)
        self._effects.append(effect)
        self._by_key[key] = effect
        if fault_type == "duplicate_delivery":
            # The same request and key is delivered a second time inside the provider.
            self._duplicate_deliveries += 1
            self._dedup_events += 1
        receipt = Receipt(effect.effect_id, key, order_id, amount_paise, reused=False)
        if fault_type == "partial_batch":
            raise PartialBatchError(
                f"call {call_no}: partial batch reported; at least one item committed and must be verified by key"
            )
        return self._respond(receipt, fault_type, call_no)

    def lookup(self, key: str) -> Receipt | None:
        with self._lock:
            self._lookups += 1
            self._ops += 1
            try:
                if self._stale_lookups > 0:
                    self._stale_lookups -= 1
                    return None
                effect = self._by_key.get(key)
                if effect is None:
                    return None
                return Receipt(effect.effect_id, effect.key, effect.order_id, effect.amount_paise, reused=True)
            finally:
                self._advance_pending()

    def _respond(self, receipt: Receipt, fault: str | None, call_no: int) -> Receipt:
        if fault == "timeout_after_commit":
            raise ProviderTimeout(f"call {call_no}: response lost after commit")
        if fault == "duplicate_ack":
            self._pending_acks.append(receipt)
        return receipt
