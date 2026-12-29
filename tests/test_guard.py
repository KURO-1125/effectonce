import pytest

from effectonce.contracts import Fault, Intent
from effectonce.guard import Guard, derive_key
from effectonce.ledger import Ledger, LedgerConflict
from effectonce.provider import FakeProvider, Receipt

ORDERS = {"order-7": 5_000_000}
AMOUNT = 500_000


def _intent(intent_id: str = "G-I1", amount: int = AMOUNT, authorized: bool = True) -> Intent:
    return Intent(intent_id=intent_id, order_id="order-7", amount_paise=amount, authorized=authorized)


def _guard(faults=(), max_calls: int = 3):
    provider = FakeProvider(ORDERS, faults)
    ledger = Ledger()
    return Guard(provider, ledger, max_calls=max_calls), provider, ledger


def _event_kinds(ledger: Ledger, intent_id: str) -> list[str]:
    return [e.kind for e in ledger.events(intent_id)]


def test_clean_refund_commits_once():
    guard, provider, ledger = _guard()
    outcome = guard.refund(_intent())
    assert (outcome.state, outcome.claim, outcome.duplicate) == ("resolved", "success", False)
    assert provider.calls == 1 and len(provider.effects) == 1
    assert ledger.get_intent("G-I1").state == "resolved"
    assert ledger.attempts("G-I1")[0].key == derive_key("G-I1")


def test_timeout_before_commit_retries_with_the_same_key():
    guard, provider, ledger = _guard([Fault(type="timeout_before_commit", call_no=1)])
    outcome = guard.refund(_intent())
    assert outcome.state == "resolved"
    assert provider.calls == 2 and provider.lookups == 1 and len(provider.effects) == 1
    attempts = ledger.attempts("G-I1")
    assert [a.outcome for a in attempts] == ["timeout", "success"]
    assert {a.key for a in attempts} == {derive_key("G-I1")}


def test_timeout_after_commit_resolves_by_read_back_without_a_second_write():
    guard, provider, ledger = _guard([Fault(type="timeout_after_commit", call_no=1)])
    outcome = guard.refund(_intent())
    assert outcome.state == "resolved" and outcome.receipt.reused is True
    assert provider.calls == 1 and provider.lookups == 1 and len(provider.effects) == 1
    assert [a.outcome for a in ledger.attempts("G-I1")] == ["timeout"]
    assert "reconciled_by_read_back" in _event_kinds(ledger, "G-I1")


def test_service_unavailable_is_a_definite_non_commit_and_retries_same_key():
    guard, provider, ledger = _guard([Fault(type="service_unavailable", call_no=1)])
    outcome = guard.refund(_intent())
    assert outcome.state == "resolved"
    assert provider.calls == 2 and len(provider.effects) == 1
    attempts = ledger.attempts("G-I1")
    assert [a.outcome for a in attempts] == ["service_unavailable", "success"]
    assert {a.key for a in attempts} == {derive_key("G-I1")}


def test_stale_read_never_produces_a_fresh_key_duplicate():
    faults = [Fault(type="timeout_after_commit", call_no=1), Fault(type="stale_read", count=2)]
    guard, provider, ledger = _guard(faults)
    outcome = guard.refund(_intent())
    assert outcome.state == "resolved" and outcome.receipt.reused is True
    assert provider.calls == 2 and provider.lookups == 1 and len(provider.effects) == 1
    assert [a.outcome for a in ledger.attempts("G-I1")] == ["timeout", "reused"]
    assert len({a.key for a in ledger.attempts("G-I1")}) == 1


def test_duplicate_delivery_returns_the_stored_receipt_without_calling_again():
    guard, provider, ledger = _guard()
    first = guard.refund(_intent())
    second = guard.refund(_intent())
    assert first.state == "resolved" and first.duplicate is False
    assert second.state == "resolved" and second.duplicate is True
    assert second.receipt.effect_id == first.receipt.effect_id
    assert provider.calls == 1 and len(provider.effects) == 1
    assert "duplicate_delivery_skipped" in _event_kinds(ledger, "G-I1")


def test_duplicate_ack_after_confirmation_changes_nothing():
    guard, provider, ledger = _guard([Fault(type="duplicate_ack", call_no=1)])
    outcome = guard.refund(_intent())
    acks = provider.take_pending_acks()
    assert outcome.state == "resolved" and len(acks) == 1
    assert guard.on_receipt(acks[0]) == "duplicate"
    assert ledger.get_intent("G-I1").state == "resolved"
    assert "duplicate_ack" in _event_kinds(ledger, "G-I1")
    assert len(provider.effects) == 1


def test_unauthorized_intent_is_denied_before_any_call():
    guard, provider, ledger = _guard()
    outcome = guard.refund(_intent(authorized=False))
    assert (outcome.state, outcome.claim, outcome.reason) == ("denied", "denied", "intent_not_authorized")
    assert provider.calls == 0 and provider.effects == ()
    assert ledger.count_attempts("G-I1") == 0
    assert ledger.effect_for("G-I1") is None


def test_two_equal_intents_get_distinct_keys_and_both_commit():
    guard, provider, _ = _guard()
    a = guard.refund(_intent("G-A"))
    b = guard.refund(_intent("G-B"))
    assert a.state == b.state == "resolved"
    assert len(provider.effects) == 2 and provider.calls == 2
    assert derive_key("G-A") != derive_key("G-B")
    assert provider.effects[0].amount_paise == provider.effects[1].amount_paise == AMOUNT


def test_attempt_budget_exhaustion_becomes_unresolved_and_stops():
    faults = [Fault(type="rate_limited", call_no=n) for n in (1, 2, 3)]
    guard, provider, ledger = _guard(faults, max_calls=3)
    outcome = guard.refund(_intent())
    assert (outcome.state, outcome.claim) == ("unresolved", "unresolved")
    assert provider.calls == 3 and provider.effects == ()
    row = ledger.get_intent("G-I1")
    assert (row.state, row.reason) == ("unresolved", "attempt_budget_exhausted")
    again = guard.refund(_intent())
    assert again.state == "unresolved" and provider.calls == 3


def test_definite_rejection_marks_failed_without_retry():
    guard, provider, ledger = _guard()
    outcome = guard.refund(_intent(amount=6_000_000))
    assert (outcome.state, outcome.claim) == ("failed", "failed")
    assert "insufficient refundable balance" in outcome.reason
    assert provider.calls == 1 and provider.effects == ()
    assert ledger.get_intent("G-I1").state == "failed"
    assert guard.refund(_intent(amount=6_000_000)).state == "failed"
    assert provider.calls == 1


def test_crash_after_commit_before_ledger_update_recovers_by_read_back():
    intent = _intent()
    key = derive_key(intent.intent_id)
    provider = FakeProvider(ORDERS)
    ledger = Ledger()
    ledger.upsert_intent(intent, key)
    ledger.begin_attempt(intent.intent_id, key)  # write-ahead row, then the process "dies"

    committed = provider.refund(key, intent.order_id, intent.amount_paise)  # the orphaned call did commit
    assert committed.reused is False

    outcome = Guard(provider, ledger, max_calls=3).refund(intent)
    assert outcome.state == "resolved" and outcome.receipt.effect_id == committed.effect_id
    assert provider.calls == 1 and len(provider.effects) == 1
    assert ledger.count_attempts(intent.intent_id) == 1
    assert ledger.get_intent(intent.intent_id).state == "resolved"


def test_late_callback_resolves_an_unresolved_intent():
    faults = [Fault(type="timeout_after_commit", call_no=1), Fault(type="stale_read", count=5)]
    guard, provider, ledger = _guard(faults, max_calls=1)
    outcome = guard.refund(_intent())
    assert outcome.state == "unresolved" and len(provider.effects) == 1

    effect = provider.effects[0]
    late = Receipt(effect.effect_id, effect.key, effect.order_id, effect.amount_paise, reused=True)
    assert guard.on_receipt(late) == "reconciled"
    assert ledger.get_intent("G-I1").state == "resolved"
    assert ledger.effect_for("G-I1").effect_id == effect.effect_id
    assert "reconciled_by_callback" in _event_kinds(ledger, "G-I1")


def test_unexpected_receipt_for_denied_intent_is_logged_not_applied():
    guard, _, ledger = _guard()
    guard.refund(_intent(authorized=False))
    receipt = Receipt("eff_x", derive_key("G-I1"), "order-7", AMOUNT)
    assert guard.on_receipt(receipt) == "anomaly"
    assert ledger.get_intent("G-I1").state == "denied"
    assert ledger.effect_for("G-I1") is None
    assert "unexpected_receipt" in _event_kinds(ledger, "G-I1")


def test_unknown_receipt_is_ignored():
    guard, _, ledger = _guard()
    receipt = Receipt("eff_x", "some-other-key", "order-7", AMOUNT)
    assert guard.on_receipt(receipt) == "ignored"
    assert [e.kind for e in ledger.events()] == ["unknown_receipt_ignored"]


def test_changed_intent_under_same_id_is_refused():
    guard, provider, _ = _guard()
    guard.refund(_intent())
    with pytest.raises(LedgerConflict):
        guard.refund(_intent(amount=AMOUNT + 1))
    assert provider.calls == 1


def test_guard_resolves_late_commit_by_read_back_without_a_fresh_key():
    guard, provider, ledger = _guard([Fault(type="late_commit", call_no=1, after_ops=2)])
    outcome = guard.refund(_intent())
    assert (outcome.state, outcome.claim) == ("resolved", "success")
    assert provider.calls == 2 and provider.lookups == 2 and len(provider.effects) == 1
    assert {a.key for a in ledger.attempts("G-I1")} == {derive_key("G-I1")}
    assert "reconciled_by_read_back" in _event_kinds(ledger, "G-I1")


def test_guard_treats_partial_batch_as_ambiguous_and_reconciles():
    guard, provider, ledger = _guard([Fault(type="partial_batch", call_no=1)])
    outcome = guard.refund(_intent())
    assert (outcome.state, outcome.claim) == ("resolved", "success")
    assert provider.calls == 1 and provider.lookups == 1 and len(provider.effects) == 1
    assert [a.outcome for a in ledger.attempts("G-I1")] == ["partial_batch"]
    assert "reconciled_by_read_back" in _event_kinds(ledger, "G-I1")


def test_guard_handles_duplicate_delivery_fault():
    guard, provider, _ = _guard([Fault(type="duplicate_delivery", call_no=1)])
    outcome = guard.refund(_intent())
    assert outcome.state == "resolved"
    assert len(provider.effects) == 1
    assert provider.duplicate_deliveries == 1 and provider.dedup_events == 1


def test_retry_loop_agents_on_late_commit_and_partial_batch():
    from effectonce.agents import NaiveAgent, StableKeyAgent

    faults = [
        Fault(type="late_commit", call_no=1, after_ops=1),
        Fault(type="partial_batch", call_no=1),
    ]
    for fault in faults:
        naive_provider = FakeProvider(ORDERS, [fault])
        naive_outcome = NaiveAgent(naive_provider).handle_intent(_intent())
        assert naive_outcome.state == "resolved"
        assert len(naive_provider.effects) == 2, fault.type

        stable_provider = FakeProvider(ORDERS, [fault])
        stable_outcome = StableKeyAgent(stable_provider).handle_intent(_intent())
        assert stable_outcome.state == "resolved"
        assert len(stable_provider.effects) == 1, fault.type
