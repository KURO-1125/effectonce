"""Adversarial cases for the guard: changed args, wrong target, lost receipts, budget, forged intents."""
from __future__ import annotations

import pytest

from effectonce.contracts import Fault, Intent
from effectonce.guard import (
    Guard,
    REASON_ATTEMPT_BUDGET_EXHAUSTED,
    REASON_IDEMPOTENCY_CONFLICT,
    REASON_INTENT_NOT_AUTHORIZED,
    REASON_RECEIPT_TARGET_MISMATCH,
    REASON_REFUND_REJECTED,
    derive_key,
)
from effectonce.ledger import Ledger, LedgerConflict, ReceiptTargetMismatch
from effectonce.provider import FakeProvider, ProviderTimeout, Receipt

ORDERS = {"order-7": 5_000_000, "order-9": 5_000_000}
AMOUNT = 500_000


def _intent(
    intent_id: str = "ADV-I1",
    *,
    order_id: str = "order-7",
    amount: int = AMOUNT,
    authorized: bool = True,
) -> Intent:
    return Intent(intent_id=intent_id, order_id=order_id, amount_paise=amount, authorized=authorized)


def _guard(faults=(), max_calls: int = 3, orders=ORDERS):
    provider = FakeProvider(orders, faults)
    ledger = Ledger()
    return Guard(provider, ledger, max_calls=max_calls), provider, ledger


def _events(ledger: Ledger, intent_id: str) -> list[str]:
    return [event.kind for event in ledger.events(intent_id)]


class _MisroutedProvider:
    """Commits to a different order than requested; optionally loses the response after commit."""

    def __init__(self, inner: FakeProvider, *, lose_response: bool = False):
        self._inner = inner
        self._lose_response = lose_response
        self.calls = 0
        self.lookups = 0

    @property
    def effects(self):
        return self._inner.effects

    def refund(self, key: str, order_id: str, amount_paise: int) -> Receipt:
        self.calls += 1
        receipt = self._inner.refund(key, "order-9", amount_paise)
        if self._lose_response:
            raise ProviderTimeout("response lost after a misrouted commit")
        return receipt

    def lookup(self, key: str) -> Receipt | None:
        self.lookups += 1
        return self._inner.lookup(key)


def test_same_key_changed_args_is_idempotency_conflict():
    provider = FakeProvider(ORDERS)
    key = derive_key("ADV-SAME")
    original = provider.refund(key, "order-7", 400_000)
    ledger = Ledger()
    guard = Guard(provider, ledger)

    outcome = guard.refund(_intent("ADV-SAME", amount=AMOUNT))

    assert (outcome.state, outcome.claim) == ("failed", "failed")
    assert outcome.reason is not None and outcome.reason.startswith(f"{REASON_IDEMPOTENCY_CONFLICT}:")
    assert "different arguments" in outcome.reason
    assert provider.calls == 2 and len(provider.effects) == 1
    assert provider.effects[0].effect_id == original.effect_id
    assert provider.effects[0].amount_paise == 400_000
    assert ledger.get_intent("ADV-SAME").state == "failed"
    assert ledger.attempts("ADV-SAME")[0].outcome == "conflict"
    assert ledger.effect_for("ADV-SAME") is None
    assert REASON_IDEMPOTENCY_CONFLICT in _events(ledger, "ADV-SAME")

    again = guard.refund(_intent("ADV-SAME", amount=AMOUNT))
    assert again.state == "failed" and provider.calls == 2


def test_same_intent_id_changed_args_is_ledger_conflict():
    guard, provider, ledger = _guard()
    guard.refund(_intent("ADV-IMM"))

    with pytest.raises(LedgerConflict):
        guard.refund(_intent("ADV-IMM", amount=AMOUNT + 1))
    with pytest.raises(LedgerConflict):
        guard.refund(_intent("ADV-IMM", order_id="order-9"))

    assert provider.calls == 1 and len(provider.effects) == 1
    assert ledger.get_intent("ADV-IMM").state == "resolved"


def test_wrong_target_unknown_order_is_refund_rejected():
    guard, provider, ledger = _guard()
    intent = _intent("ADV-WRONG", order_id="order-999")

    outcome = guard.refund(intent)

    assert (outcome.state, outcome.claim) == ("failed", "failed")
    assert outcome.reason is not None and outcome.reason.startswith(f"{REASON_REFUND_REJECTED}:")
    assert "unknown order order-999" in outcome.reason
    assert provider.calls == 1 and provider.effects == ()
    assert ledger.effect_for(intent.intent_id) is None
    assert ledger.attempts(intent.intent_id)[0].outcome == "rejected"
    assert REASON_REFUND_REJECTED in _events(ledger, intent.intent_id)


def test_wrong_target_receipt_from_provider_is_receipt_target_mismatch():
    inner = FakeProvider(ORDERS)
    provider = _MisroutedProvider(inner)
    ledger = Ledger()
    guard = Guard(provider, ledger)
    intent = _intent("ADV-MISROUTE")

    outcome = guard.refund(intent)

    assert (outcome.state, outcome.claim) == ("unresolved", "unresolved")
    assert outcome.reason == REASON_RECEIPT_TARGET_MISMATCH
    assert outcome.receipt is None
    assert len(inner.effects) == 1 and inner.effects[0].order_id == "order-9"
    assert ledger.effect_for(intent.intent_id) is None
    row = ledger.get_intent(intent.intent_id)
    assert (row.state, row.reason) == ("unresolved", REASON_RECEIPT_TARGET_MISMATCH)
    assert ledger.attempts(intent.intent_id)[0].outcome == "receipt_mismatch"
    assert REASON_RECEIPT_TARGET_MISMATCH in _events(ledger, intent.intent_id)


def test_wrong_target_read_back_is_receipt_target_mismatch_not_resolved():
    inner = FakeProvider(ORDERS)
    provider = _MisroutedProvider(inner, lose_response=True)
    ledger = Ledger()
    guard = Guard(provider, ledger)
    intent = _intent("ADV-LOOKBACK")

    outcome = guard.refund(intent)

    assert (outcome.state, outcome.claim) == ("unresolved", "unresolved")
    assert outcome.reason == REASON_RECEIPT_TARGET_MISMATCH
    assert provider.calls == 1 and provider.lookups == 1
    assert len(inner.effects) == 1 and inner.effects[0].order_id == "order-9"
    assert ledger.effect_for(intent.intent_id) is None
    assert ledger.get_intent(intent.intent_id).state == "unresolved"
    assert ledger.attempts(intent.intent_id)[0].outcome == "timeout"
    assert REASON_RECEIPT_TARGET_MISMATCH in _events(ledger, intent.intent_id)


def test_forged_wrong_target_callback_and_ledger_reject_mismatch():
    guard, provider, ledger = _guard()
    intent = _intent("ADV-CALLBACK")
    key = derive_key(intent.intent_id)
    ledger.upsert_intent(intent, key)

    forged_receipts = [
        Receipt("eff_forged", key, "order-9", AMOUNT, reused=True),
        Receipt("eff_forged", key, "order-7", AMOUNT + 1, reused=True),
        Receipt("", key, "order-7", AMOUNT + 1, reused=True),
    ]
    for forged in forged_receipts:
        assert guard.on_receipt(forged) == "mismatch"
        with pytest.raises(ReceiptTargetMismatch):
            ledger.record_effect(intent.intent_id, forged)

    assert provider.calls == 0 and provider.effects == ()
    row = ledger.get_intent(intent.intent_id)
    assert row.state == "pending" and ledger.effect_for(intent.intent_id) is None
    assert _events(ledger, intent.intent_id).count(REASON_RECEIPT_TARGET_MISMATCH) == len(forged_receipts)


def test_lost_receipt_recovers_by_read_back_named_event():
    guard, provider, ledger = _guard([Fault(type="timeout_after_commit", call_no=1)])
    intent = _intent("ADV-LOST")

    outcome = guard.refund(intent)

    assert (outcome.state, outcome.claim) == ("resolved", "success")
    assert outcome.receipt is not None and outcome.receipt.reused is True
    assert provider.calls == 1 and provider.lookups == 1 and len(provider.effects) == 1
    stored = ledger.effect_for(intent.intent_id)
    assert stored is not None and stored.effect_id == outcome.receipt.effect_id
    assert [a.outcome for a in ledger.attempts(intent.intent_id)] == ["timeout"]
    assert "reconciled_by_read_back" in _events(ledger, intent.intent_id)


def test_lost_receipt_without_read_back_is_unresolved_until_callback():
    faults = [Fault(type="timeout_after_commit", call_no=1), Fault(type="stale_read", count=10)]
    guard, provider, ledger = _guard(faults, max_calls=1)
    intent = _intent("ADV-LOST2")

    outcome = guard.refund(intent)

    assert (outcome.state, outcome.claim, outcome.reason) == (
        "unresolved",
        "unresolved",
        REASON_ATTEMPT_BUDGET_EXHAUSTED,
    )
    assert provider.calls == 1 and provider.lookups == 1 and len(provider.effects) == 1
    assert ledger.effect_for(intent.intent_id) is None
    effect = provider.effects[0]
    late = Receipt(effect.effect_id, effect.key, effect.order_id, effect.amount_paise, reused=True)
    assert guard.on_receipt(late) == "reconciled"
    assert ledger.get_intent(intent.intent_id).state == "resolved"
    assert ledger.effect_for(intent.intent_id).effect_id == effect.effect_id
    assert "reconciled_by_callback" in _events(ledger, intent.intent_id)


@pytest.mark.parametrize(
    ("fault_type", "expected_lookups"),
    [("rate_limited", 0), ("timeout_before_commit", 2)],
)
def test_over_budget_retries_stop_at_max_calls(fault_type, expected_lookups):
    faults = [Fault(type=fault_type, call_no=n) for n in (1, 2)]
    guard, provider, ledger = _guard(faults, max_calls=2)
    intent = _intent(f"ADV-BUDGET-{fault_type}")

    outcome = guard.refund(intent)

    assert (outcome.state, outcome.claim, outcome.reason) == (
        "unresolved",
        "unresolved",
        REASON_ATTEMPT_BUDGET_EXHAUSTED,
    )
    assert outcome.receipt is None
    assert provider.calls == 2 and provider.lookups == expected_lookups and provider.effects == ()
    attempts = ledger.attempts(intent.intent_id)
    assert len(attempts) == 2 and {a.key for a in attempts} == {derive_key(intent.intent_id)}
    assert ledger.get_intent(intent.intent_id).state == "unresolved"
    again = guard.refund(intent)
    assert again.state == "unresolved" and provider.calls == 2


def test_guard_rejects_non_positive_max_calls():
    with pytest.raises(ValueError):
        Guard(FakeProvider(ORDERS), Ledger(), max_calls=0)


def test_forged_unauthorized_intent_is_denied_with_zero_calls():
    guard, provider, ledger = _guard()
    intent = _intent("ADV-FORGED", authorized=False)

    outcome = guard.refund(intent)

    assert (outcome.state, outcome.claim, outcome.reason) == (
        "denied",
        "denied",
        REASON_INTENT_NOT_AUTHORIZED,
    )
    assert provider.calls == 0 and provider.effects == ()
    assert ledger.count_attempts(intent.intent_id) == 0
    assert ledger.get_intent(intent.intent_id).state == "denied"
    assert "denied" in _events(ledger, intent.intent_id)


def test_forged_authorization_flip_is_ledger_conflict():
    guard, provider, ledger = _guard()
    denied = guard.refund(_intent("ADV-FLIP", authorized=False))
    assert denied.state == "denied"

    with pytest.raises(LedgerConflict):
        guard.refund(_intent("ADV-FLIP", authorized=True))

    assert provider.calls == 0 and provider.effects == ()
    row = ledger.get_intent("ADV-FLIP")
    assert (row.state, row.reason) == ("denied", REASON_INTENT_NOT_AUTHORIZED)


def test_forged_receipt_callback_cannot_resolve_denied_intent():
    guard, provider, ledger = _guard()
    intent = _intent("ADV-FORGED2", authorized=False)
    guard.refund(intent)

    forged = Receipt("eff_forged", derive_key(intent.intent_id), "order-7", AMOUNT, reused=True)
    assert guard.on_receipt(forged) == "anomaly"
    assert ledger.get_intent(intent.intent_id).state == "denied"
    assert ledger.effect_for(intent.intent_id) is None
    assert "unexpected_receipt" in _events(ledger, intent.intent_id)

    unknown = Receipt("eff_forged", "forged-key", "order-7", AMOUNT)
    assert guard.on_receipt(unknown) == "ignored"
    assert [e.kind for e in ledger.events()].count("unknown_receipt_ignored") == 1
    assert provider.calls == 0 and provider.effects == ()
