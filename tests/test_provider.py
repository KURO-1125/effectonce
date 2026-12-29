import pytest

from effectonce.contracts import Fault
from effectonce.provider import (
    FakeProvider,
    IdempotencyConflict,
    PartialBatchError,
    ProviderTimeout,
    RateLimited,
    Receipt,
    RefundRejected,
    ServiceUnavailable,
)

ORDERS = {"order-7": 1_000_000}


def test_same_key_returns_stored_receipt_and_commits_once():
    provider = FakeProvider(ORDERS)
    first = provider.refund("k1", "order-7", 300000)
    second = provider.refund("k1", "order-7", 300000)
    assert first.reused is False
    assert second.reused is True
    assert first.effect_id == second.effect_id
    assert len(provider.effects) == 1
    assert provider.remaining_paise("order-7") == 700000


def test_same_key_with_different_arguments_is_a_definite_conflict():
    provider = FakeProvider(ORDERS)
    provider.refund("k1", "order-7", 300000)
    with pytest.raises(IdempotencyConflict):
        provider.refund("k1", "order-7", 300001)
    assert len(provider.effects) == 1


def test_rejections_commit_nothing():
    provider = FakeProvider(ORDERS)
    with pytest.raises(RefundRejected):
        provider.refund("k1", "missing-order", 100)
    with pytest.raises(RefundRejected):
        provider.refund("k2", "order-7", 0)
    with pytest.raises(RefundRejected):
        provider.refund("k3", "order-7", -5)
    with pytest.raises(RefundRejected):
        provider.refund("k4", "order-7", True)
    with pytest.raises(RefundRejected):
        provider.refund("k5", "order-7", 1_000_001)
    assert provider.effects == ()


def test_balance_is_enforced_across_partial_refunds():
    provider = FakeProvider(ORDERS)
    provider.refund("k1", "order-7", 600000)
    with pytest.raises(RefundRejected):
        provider.refund("k2", "order-7", 500000)
    provider.refund("k3", "order-7", 400000)
    assert provider.remaining_paise("order-7") == 0


def test_empty_key_is_rejected_before_counting_a_call():
    provider = FakeProvider(ORDERS)
    with pytest.raises(RefundRejected):
        provider.refund("", "order-7", 100)
    assert provider.calls == 0


def test_timeout_before_commit_leaves_no_effect():
    provider = FakeProvider(ORDERS, [Fault(type="timeout_before_commit", call_no=1)])
    with pytest.raises(ProviderTimeout):
        provider.refund("k1", "order-7", 100)
    assert provider.effects == ()
    assert provider.calls == 1
    receipt = provider.refund("k1", "order-7", 100)
    assert receipt.reused is False and len(provider.effects) == 1


def test_timeout_after_commit_commits_and_retry_reuses_receipt():
    provider = FakeProvider(ORDERS, [Fault(type="timeout_after_commit", call_no=1)])
    with pytest.raises(ProviderTimeout):
        provider.refund("k1", "order-7", 300000)
    assert len(provider.effects) == 1
    receipt = provider.refund("k1", "order-7", 300000)
    assert receipt.reused is True
    assert len(provider.effects) == 1


def test_rate_limited_commits_nothing():
    provider = FakeProvider(ORDERS, [Fault(type="rate_limited", call_no=1)])
    with pytest.raises(RateLimited):
        provider.refund("k1", "order-7", 100)
    assert provider.effects == ()


def test_service_unavailable_commits_nothing_and_retry_commits_once():
    provider = FakeProvider(ORDERS, [Fault(type="service_unavailable", call_no=1)])
    with pytest.raises(ServiceUnavailable):
        provider.refund("k1", "order-7", 100)
    assert provider.effects == ()
    receipt = provider.refund("k1", "order-7", 100)
    assert receipt.reused is False and len(provider.effects) == 1


def test_stale_read_returns_none_for_configured_lookups_then_the_receipt():
    provider = FakeProvider(ORDERS)
    receipt = provider.refund("k1", "order-7", 100)

    stale = FakeProvider(ORDERS, [Fault(type="stale_read", count=2)])
    stale.refund("k1", "order-7", 100)
    assert stale.lookup("k1") is None
    assert stale.lookup("k1") is None
    assert stale.lookup("k1") == Receipt(receipt.effect_id, "k1", "order-7", 100, reused=True)


def test_lookup_unknown_key_is_none_and_counts():
    provider = FakeProvider(ORDERS)
    assert provider.lookup("nope") is None
    assert provider.lookups == 1


def test_duplicate_ack_is_queued_once_and_drained():
    provider = FakeProvider(ORDERS, [Fault(type="duplicate_ack", call_no=1)])
    receipt = provider.refund("k1", "order-7", 100)
    assert provider.take_pending_acks() == [receipt]
    assert provider.take_pending_acks() == []


def test_two_faults_on_one_call_is_rejected():
    with pytest.raises(ValueError):
        FakeProvider(
            ORDERS,
            [Fault(type="rate_limited", call_no=1), Fault(type="duplicate_ack", call_no=1)],
        )


def test_late_commit_lands_after_the_configured_subsequent_operations():
    provider = FakeProvider(ORDERS, [Fault(type="late_commit", call_no=1, after_ops=1)])
    with pytest.raises(ProviderTimeout):
        provider.refund("k1", "order-7", 400000)
    assert provider.effects == ()
    assert provider.pending_commits == 1
    assert provider.lookup("k1") is None  # read-back arrives before the commit
    assert provider.pending_commits == 0
    assert len(provider.effects) == 1
    receipt = provider.lookup("k1")
    assert receipt.key == "k1" and receipt.amount_paise == 400000
    assert provider.remaining_paise("order-7") == 600000


def test_same_key_retry_while_late_commit_is_pending_does_not_duplicate():
    provider = FakeProvider(ORDERS, [Fault(type="late_commit", call_no=1, after_ops=2)])
    with pytest.raises(ProviderTimeout):
        provider.refund("k1", "order-7", 100)
    with pytest.raises(ProviderTimeout):
        provider.refund("k1", "order-7", 100)
    assert provider.effects == () and provider.pending_commits == 1
    assert provider.lookup("k1") is None  # third operation: missed, then commit lands
    assert len(provider.effects) == 1 and provider.pending_commits == 0
    assert provider.lookup("k1").key == "k1"


def test_pending_late_commit_rejects_changed_arguments_for_the_same_key():
    provider = FakeProvider(ORDERS, [Fault(type="late_commit", call_no=1, after_ops=5)])
    with pytest.raises(ProviderTimeout):
        provider.refund("k1", "order-7", 100)
    with pytest.raises(IdempotencyConflict):
        provider.refund("k1", "order-7", 101)


def test_duplicate_delivery_is_deduplicated_inside_the_provider():
    provider = FakeProvider(ORDERS, [Fault(type="duplicate_delivery", call_no=1)])
    receipt = provider.refund("k1", "order-7", 250000)
    assert receipt.reused is False
    assert len(provider.effects) == 1
    assert provider.dedup_events == 1
    assert provider.duplicate_deliveries == 1
    assert provider.remaining_paise("order-7") == 750000


def test_partial_batch_commits_then_raises_and_lookup_finds_the_effect():
    provider = FakeProvider(ORDERS, [Fault(type="partial_batch", call_no=1)])
    with pytest.raises(PartialBatchError):
        provider.refund("k1", "order-7", 250000)
    assert len(provider.effects) == 1
    assert provider.lookup("k1").effect_id == provider.effects[0].effect_id
    with pytest.raises(IdempotencyConflict):
        provider.refund("k1", "order-7", 250001)
