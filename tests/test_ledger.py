import pytest

from effectonce.contracts import Intent
from effectonce.guard import derive_key
from effectonce.ledger import Ledger, LedgerConflict, LedgerError, LedgerInvariantError
from effectonce.provider import Receipt


def _intent(intent_id: str = "L-I1", amount: int = 500000) -> Intent:
    return Intent(intent_id=intent_id, order_id="order-7", amount_paise=amount)


def _receipt(intent_id: str = "L-I1", effect_id: str = "eff_0001") -> Receipt:
    return Receipt(effect_id, derive_key(intent_id), "order-7", 500000, reused=False)


def test_upsert_is_idempotent_and_rejects_changed_fields():
    ledger = Ledger()
    intent = _intent()
    row = ledger.upsert_intent(intent, derive_key(intent.intent_id))
    assert row.state == "pending" and row.attempts == 0
    assert ledger.upsert_intent(intent, derive_key(intent.intent_id)).state == "pending"
    with pytest.raises(LedgerConflict):
        ledger.upsert_intent(intent.model_copy(update={"amount_paise": 500001}), derive_key(intent.intent_id))


def test_begin_attempt_writes_ahead_and_sets_in_flight():
    ledger = Ledger()
    intent = _intent()
    key = derive_key(intent.intent_id)
    ledger.upsert_intent(intent, key)
    assert ledger.begin_attempt(intent.intent_id, key) == 1
    assert ledger.begin_attempt(intent.intent_id, key) == 2
    row = ledger.get_intent(intent.intent_id)
    assert row.state == "in_flight" and row.attempts == 2
    assert [a.outcome for a in ledger.attempts(intent.intent_id)] == [None, None]


def test_finish_attempt_only_once():
    ledger = Ledger()
    intent = _intent()
    key = derive_key(intent.intent_id)
    ledger.upsert_intent(intent, key)
    no = ledger.begin_attempt(intent.intent_id, key)
    ledger.finish_attempt(intent.intent_id, no, "timeout")
    with pytest.raises(LedgerError):
        ledger.finish_attempt(intent.intent_id, no, "timeout")
    assert ledger.attempts(intent.intent_id)[0].outcome == "timeout"


def test_stale_worker_cannot_reopen_a_resolved_intent():
    ledger = Ledger()
    intent = _intent()
    key = derive_key(intent.intent_id)
    pending = ledger.upsert_intent(intent, key)
    first = ledger.begin_attempt(intent.intent_id, key, observed=pending, max_calls=3)
    assert ledger.begin_attempt(intent.intent_id, key, observed=pending, max_calls=3) is None
    second = ledger.begin_attempt(intent.intent_id, key, max_calls=3)
    ledger.mark_outcome(intent.intent_id, first, "timeout", "ambiguous")
    assert ledger.get_intent(intent.intent_id).state == "in_flight"
    ledger.complete_resolved(intent.intent_id, second, "success", _receipt())
    ledger.set_state(intent.intent_id, "unresolved", "late timeout")
    assert ledger.begin_attempt(intent.intent_id, key, max_calls=3) is None
    row = ledger.get_intent(intent.intent_id)
    assert (row.state, row.reason, row.attempts) == ("resolved", None, 2)


def test_one_effect_per_key_and_per_intent():
    ledger = Ledger()
    intent = _intent()
    ledger.upsert_intent(intent, derive_key(intent.intent_id))
    assert ledger.record_effect(intent.intent_id, _receipt()) is True
    assert ledger.record_effect(intent.intent_id, _receipt()) is False
    with pytest.raises(LedgerInvariantError):
        ledger.record_effect(intent.intent_id, _receipt(effect_id="eff_0002"))
    other = _intent("L-I2")
    ledger.upsert_intent(other, derive_key(other.intent_id))
    with pytest.raises(LedgerInvariantError):
        ledger.record_effect(other.intent_id, _receipt("L-I1", effect_id="eff_0003"))


def test_complete_resolved_finishes_attempt_and_records_effect_atomically():
    ledger = Ledger()
    intent = _intent()
    key = derive_key(intent.intent_id)
    ledger.upsert_intent(intent, key)
    no = ledger.begin_attempt(intent.intent_id, key)
    ledger.complete_resolved(intent.intent_id, no, "success", _receipt())
    row = ledger.get_intent(intent.intent_id)
    assert row.state == "resolved"
    assert ledger.attempts(intent.intent_id)[0].outcome == "success"
    stored = ledger.effect_for(intent.intent_id)
    assert (stored.effect_id, stored.key, stored.amount_paise) == ("eff_0001", key, 500000)
    with pytest.raises(LedgerInvariantError):
        ledger.record_effect(intent.intent_id, _receipt(effect_id="eff_9999"))


def test_mark_outcome_updates_attempt_and_state():
    ledger = Ledger()
    intent = _intent()
    key = derive_key(intent.intent_id)
    ledger.upsert_intent(intent, key)
    no = ledger.begin_attempt(intent.intent_id, key)
    ledger.mark_outcome(intent.intent_id, no, "timeout", "ambiguous", "provider_timeout")
    row = ledger.get_intent(intent.intent_id)
    assert (row.state, row.reason) == ("ambiguous", "provider_timeout")
    assert ledger.attempts(intent.intent_id)[0].outcome == "timeout"


def test_reconcile_records_effect_and_event():
    ledger = Ledger()
    intent = _intent()
    ledger.upsert_intent(intent, derive_key(intent.intent_id))
    assert ledger.reconcile(intent.intent_id, _receipt(), "reconciled_by_read_back") is True
    assert ledger.get_intent(intent.intent_id).state == "resolved"
    assert [e.kind for e in ledger.events(intent.intent_id)] == ["reconciled_by_read_back"]
    assert ledger.reconcile(intent.intent_id, _receipt(), "reconciled_by_callback") is False
    assert len(ledger.events(intent.intent_id)) == 2


def test_unknown_intent_and_state_errors():
    ledger = Ledger()
    with pytest.raises(LedgerError):
        ledger.set_state("missing", "resolved")
    intent = _intent()
    ledger.upsert_intent(intent, derive_key(intent.intent_id))
    with pytest.raises(LedgerError):
        ledger.set_state(intent.intent_id, "teleported")
    with pytest.raises(LedgerError):
        ledger.begin_attempt("missing", "k")


def test_file_ledger_persists_across_reopen(tmp_path):
    path = tmp_path / "state" / "ledger.db"
    intent = _intent()
    key = derive_key(intent.intent_id)
    ledger = Ledger(path)
    ledger.upsert_intent(intent, key)
    no = ledger.begin_attempt(intent.intent_id, key)
    ledger.complete_resolved(intent.intent_id, no, "success", _receipt())
    ledger.close()

    reopened = Ledger(path)
    row = reopened.get_intent(intent.intent_id)
    assert row.state == "resolved" and row.attempts == 1
    assert reopened.find_by_key(key).intent_id == intent.intent_id
    stored = reopened.effect_for(intent.intent_id)
    assert stored.effect_id == "eff_0001" and stored.key == key
    reopened.close()
