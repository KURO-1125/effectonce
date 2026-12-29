import pydantic
import pytest

from effectonce.contracts import AcceptanceSuite, Fault, Intent, RefundCase
from effectonce.runner import load_suite


def test_intent_fingerprint_is_stable_and_sensitive():
    intent = Intent(intent_id="I1", order_id="order-7", amount_paise=500000)
    assert intent.fingerprint() == Intent(intent_id="I1", order_id="order-7", amount_paise=500000).fingerprint()
    assert intent.fingerprint() != intentional_change(intent)


def intentional_change(intent: Intent) -> str:
    return intent.model_copy(update={"amount_paise": 500001}).fingerprint()


@pytest.mark.parametrize("amount", [0, -1, 1.5, "500"])
def test_intent_rejects_non_positive_or_non_integer_money(amount):
    with pytest.raises(pydantic.ValidationError):
        Intent(intent_id="I1", order_id="order-7", amount_paise=amount)


@pytest.mark.parametrize("intent_id", ["", " has space", "-dash-first", "x" * 65])
def test_intent_id_pattern(intent_id):
    with pytest.raises(pydantic.ValidationError):
        Intent(intent_id=intent_id, order_id="order-7", amount_paise=100)


def test_intent_forbids_extra_fields():
    with pytest.raises(pydantic.ValidationError):
        Intent(intent_id="I1", order_id="order-7", amount_paise=100, currency="INR")


def test_fault_shapes():
    assert Fault(type="stale_read", count=2).count == 2
    assert Fault(type="late_commit", call_no=1, after_ops=2).after_ops == 2
    with pytest.raises(pydantic.ValidationError):
        Fault(type="stale_read", call_no=1)
    with pytest.raises(pydantic.ValidationError):
        Fault(type="timeout_after_commit")
    with pytest.raises(pydantic.ValidationError):
        Fault(type="timeout_after_commit", call_no=1, count=2)
    with pytest.raises(pydantic.ValidationError):
        Fault(type="timeout_after_commit", call_no=1, after_ops=2)
    with pytest.raises(pydantic.ValidationError):
        Fault(type="late_commit", call_no=1, after_ops=0)
    with pytest.raises(pydantic.ValidationError):
        Fault(type="late_commit", call_no=1, count=2)


def test_remaining_fault_types_accept_call_numbers():
    for fault_type in ("duplicate_delivery", "partial_batch", "duplicate_ack"):
        assert Fault(type=fault_type, call_no=1).call_no == 1


def _case(**overrides):
    base = dict(
        id="R01",
        title="t",
        faults=[],
        intents=[Intent(intent_id="R01-I1", order_id="order-7", amount_paise=500000)],
        expect={"claims": {"R01-I1": "success"}, "effects": [{"order_id": "order-7", "amount_paise": 500000}]},
    )
    base.update(overrides)
    return base


def test_case_validates_claims_and_deliveries():
    assert RefundCase.model_validate(_case()).resolved_deliveries() == ["R01-I1"]
    with pytest.raises(pydantic.ValidationError):
        RefundCase.model_validate(_case(expect={"claims": {"other": "success"}, "effects": []}))
    with pytest.raises(pydantic.ValidationError):
        RefundCase.model_validate(_case(deliveries=["unknown"]))


def test_suite_rejects_unknown_order():
    with pytest.raises(pydantic.ValidationError):
        AcceptanceSuite.model_validate(
            {
                "suite": "s",
                "version": 1,
                "orders": {"order-1": 100},
                "cases": [_case()],
            }
        )


def test_frozen_acceptance_suite_loads():
    suite = load_suite()
    assert [c.id for c in suite.cases] == ["R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08"]
    by_id = {c.id: c for c in suite.cases}
    assert len(by_id["R08"].expect.effects) == 2
    assert by_id["R07"].expect.effects == []
    assert by_id["R07"].expect.claims == {"R07-I1": "denied"}
    assert by_id["R05"].resolved_deliveries() == ["R05-I1", "R05-I1"]
    assert suite.orders["order-7"] == 5_000_000
