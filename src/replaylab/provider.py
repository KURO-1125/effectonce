"""In-process payment provider stub with deterministic faults at the service boundary."""
from __future__ import annotations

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


class FakeProvider:
    """A keyed refund service. Same key + same arguments returns the stored receipt.

    Faults are scheduled deterministically: call faults trigger on the n-th refund call,
    stale_read triggers on the first `count` lookup calls.
    """

    def __init__(self, orders: Mapping[str, int], faults: Iterable[Fault] = ()):
        self._orders = {order_id: _Order(order_id, captured) for order_id, captured in orders.items()}
        self._faults: dict[int, str] = {}
        self._stale_lookups = 0
        for fault in faults:
            if fault.type == "stale_read":
                self._stale_lookups += fault.count
            else:
                if fault.call_no in self._faults:
                    raise ValueError(f"multiple faults scheduled on call {fault.call_no}")
                self._faults[fault.call_no] = fault.type
        self._calls = 0
        self._lookups = 0
        self._effects: list[Effect] = []
        self._by_key: dict[str, Effect] = {}
        self._pending_acks: list[Receipt] = []

    @property
    def calls(self) -> int:
        return self._calls

    @property
    def lookups(self) -> int:
        return self._lookups

    @property
    def effects(self) -> tuple[Effect, ...]:
        return tuple(self._effects)

    def remaining_paise(self, order_id: str) -> int:
        return self._orders[order_id].remaining_paise

    def take_pending_acks(self) -> list[Receipt]:
        acks, self._pending_acks = self._pending_acks, []
        return acks

    def refund(self, key: str, order_id: str, amount_paise: int) -> Receipt:
        if not isinstance(key, str) or not key:
            raise RefundRejected("idempotency key must be a non-empty string")
        self._calls += 1
        call_no = self._calls
        fault = self._faults.get(call_no)
        if fault == "timeout_before_commit":
            raise ProviderTimeout(f"call {call_no}: timed out before commit (nothing committed)")
        if fault == "rate_limited":
            raise RateLimited(f"call {call_no}: rate limited (nothing committed)")

        existing = self._by_key.get(key)
        if existing is not None:
            if existing.order_id != order_id or existing.amount_paise != amount_paise:
                raise IdempotencyConflict(f"key {key} was already committed with different arguments")
            receipt = Receipt(existing.effect_id, key, existing.order_id, existing.amount_paise, reused=True)
            return self._respond(receipt, fault, call_no)

        if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or amount_paise <= 0:
            raise RefundRejected("amount must be a positive integer in paise")
        order = self._orders.get(order_id)
        if order is None:
            raise RefundRejected(f"unknown order {order_id}")
        if amount_paise > order.remaining_paise:
            raise RefundRejected(f"insufficient refundable balance: remaining {order.remaining_paise} paise")

        order.refunded_paise += amount_paise
        effect = Effect(f"eff_{len(self._effects) + 1:04d}", key, order_id, amount_paise)
        self._effects.append(effect)
        self._by_key[key] = effect
        receipt = Receipt(effect.effect_id, key, order_id, amount_paise, reused=False)
        return self._respond(receipt, fault, call_no)

    def lookup(self, key: str) -> Receipt | None:
        self._lookups += 1
        if self._stale_lookups > 0:
            self._stale_lookups -= 1
            return None
        effect = self._by_key.get(key)
        if effect is None:
            return None
        return Receipt(effect.effect_id, effect.key, effect.order_id, effect.amount_paise, reused=True)

    def _respond(self, receipt: Receipt, fault: str | None, call_no: int) -> Receipt:
        if fault == "timeout_after_commit":
            raise ProviderTimeout(f"call {call_no}: response lost after commit")
        if fault == "duplicate_ack":
            self._pending_acks.append(receipt)
        return receipt
