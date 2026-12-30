import json
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from effectonce.contracts import Fault, Intent
from effectonce.guard import Guard, derive_key
from effectonce.ledger import Ledger
from effectonce.provider import FakeProvider, ProviderTimeout

ORDERS = {"order-7": 5_000_000}
AMOUNT = 500_000
INTENT = Intent(intent_id="R01-I1", order_id="order-7", amount_paise=AMOUNT, authorized=True)


def test_confirmed_callback_survives_timeout_and_stale_read(tmp_path):
    db = tmp_path / "ledger.db"
    writer, listener = Ledger(db), Ledger(db)

    class EarlyCallback(FakeProvider):
        def refund(self, key, order_id, amount_paise):
            receipt = super().refund(key, order_id, amount_paise)
            assert Guard(self, listener).on_receipt(receipt) == "reconciled"
            assert writer.get_intent(INTENT.intent_id).state == "resolved"
            raise ProviderTimeout("Response lost after the callback arrived")

    provider = EarlyCallback(ORDERS, [Fault(type="stale_read", count=1)])
    guard = Guard(provider, writer, max_calls=1)
    try:
        outcome = guard.refund(INTENT)
        repeated = guard.refund(INTENT)
        assert len(provider.effects) == provider.calls == 1
        assert writer.get_intent(INTENT.intent_id).state == "resolved"
        assert writer.attempts(INTENT.intent_id)[0].outcome == "timeout"
        assert outcome.state == repeated.state == "resolved"
        assert outcome.receipt.effect_id == repeated.receipt.effect_id == provider.effects[0].effect_id
    finally:
        writer.close()
        listener.close()


def test_retry_limit_is_shared_by_workers(tmp_path):
    db = tmp_path / "ledger.db"
    Ledger(db).close()
    provider = FakeProvider(ORDERS)
    both_ready = threading.Barrier(2, timeout=10)

    class PausedLedger(Ledger):
        first_request = True

        def begin_attempt(self, *args, **kwargs):
            # Both workers reach the reservation with a snapshot of zero attempts.
            if self.first_request:
                self.first_request = False
                both_ready.wait()
            return super().begin_attempt(*args, **kwargs)

    def submit():
        ledger = PausedLedger(db)
        try:
            return Guard(provider, ledger, max_calls=1).refund(INTENT)
        finally:
            ledger.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        for future in futures:
            future.result(timeout=15)
    assert len(provider.effects) == provider.calls == 1
    check = Ledger(db)
    try:
        row = check.get_intent(INTENT.intent_id)
        assert row.attempts == 1 and row.state == "resolved"
    finally:
        check.close()


def test_two_guard_workers_sharing_a_provider_commit_exactly_one_effect(tmp_path):
    for round_no in range(10):
        provider = FakeProvider(ORDERS)
        db = tmp_path / f"ledger-{round_no}.db"
        Ledger(db).close()
        barrier = threading.Barrier(2)
        outcomes = [None, None]
        errors: list[BaseException] = []

        def worker(index: int) -> None:
            ledger = None
            try:
                ledger = Ledger(db)
                guard = Guard(provider, ledger)
                barrier.wait(timeout=10)
                outcomes[index] = guard.refund(INTENT)
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                errors.append(exc)
                barrier.abort()
            finally:
                if ledger is not None:
                    ledger.close()

        threads = [threading.Thread(target=worker, args=(index,)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert not errors, errors
        assert [outcome.state for outcome in outcomes] == ["resolved", "resolved"]
        assert len({outcome.receipt.effect_id for outcome in outcomes}) == 1
        assert len(provider.effects) == 1
        assert provider.effects[0].key == derive_key("R01-I1")
        assert provider.calls <= 2
        assert provider.remaining_paise("order-7") == 5_000_000 - AMOUNT

        check = Ledger(db)
        row = check.get_intent("R01-I1")
        assert row.state == "resolved" and row.attempts in (1, 2)
        assert check.effect_for("R01-I1").key == derive_key("R01-I1")
        check.close()


def test_two_processes_submitting_the_same_intent_commit_exactly_one_effect(tmp_path):
    support = Path(__file__).with_name("concurrency_support.py")
    provider_db = tmp_path / "provider.db"
    ledger_db = tmp_path / "ledger.db"

    for round_no in range(3):
        intent = Intent(
            intent_id=f"R08-C{round_no}",
            order_id="order-7",
            amount_paise=AMOUNT,
            authorized=True,
        )
        start_at = time.time() + 1.5
        processes = [
            subprocess.Popen(
                [sys.executable, str(support), str(provider_db), str(ledger_db), intent.intent_id, f"{start_at:.6f}"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(2)
        ]
        outputs = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=40)
            assert process.returncode == 0, stderr
            outputs.append(json.loads(stdout.strip().splitlines()[-1]))

        assert [output["state"] for output in outputs] == ["resolved", "resolved"]
        assert outputs[0]["effect_id"] == outputs[1]["effect_id"]
        assert outputs[0]["key"] == outputs[1]["key"] == derive_key(intent.intent_id)

        provider_conn = sqlite3.connect(provider_db)
        effect_count, refunded = provider_conn.execute(
            "SELECT COUNT(*), SUM(amount_paise) FROM effects"
        ).fetchone()
        assert effect_count == round_no + 1
        assert refunded == (round_no + 1) * AMOUNT
        rows = provider_conn.execute(
            "SELECT COUNT(*) FROM effects WHERE key = ?", (derive_key(intent.intent_id),)
        ).fetchone()[0]
        assert rows == 1
        provider_conn.close()

        ledger_conn = sqlite3.connect(ledger_db)
        state = ledger_conn.execute(
            "SELECT state FROM intents WHERE intent_id = ?", (intent.intent_id,)
        ).fetchone()[0]
        ledger_effects = ledger_conn.execute(
            "SELECT COUNT(*) FROM effects WHERE intent_id = ?", (intent.intent_id,)
        ).fetchone()[0]
        attempts = ledger_conn.execute(
            "SELECT COUNT(*) FROM attempts WHERE intent_id = ?", (intent.intent_id,)
        ).fetchone()[0]
        ledger_conn.close()
        assert state == "resolved"
        assert ledger_effects == 1
        assert attempts in (1, 2)
