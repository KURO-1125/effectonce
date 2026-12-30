"""Worker for the two-process contention test: one process, one guard, shared SQLite ledger and provider."""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Iterator, Mapping

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from effectonce.contracts import Intent  # noqa: E402
from effectonce.guard import Guard  # noqa: E402
from effectonce.ledger import Ledger  # noqa: E402
from effectonce.provider import IdempotencyConflict, Receipt, RefundRejected  # noqa: E402


def _retry_locked(action, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return action()
        except sqlite3.OperationalError as exc:
            text = str(exc).lower()
            if ("locked" not in text and "busy" not in text) or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


class SqliteProvider:
    """Server-side idempotency keyed by the caller's key, shared across OS processes."""

    def __init__(self, path: str | Path, orders: Mapping[str, int] | None = None):
        self.path = str(path)
        self._conn = sqlite3.connect(self.path, isolation_level=None, timeout=10.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 10000")

        def _prepare() -> None:
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    order_id TEXT PRIMARY KEY,
                    captured_paise INTEGER NOT NULL,
                    refunded_paise INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS effects (
                    effect_no INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT NOT NULL UNIQUE,
                    order_id TEXT NOT NULL,
                    amount_paise INTEGER NOT NULL
                );
                """
            )

        _retry_locked(_prepare)
        if orders:
            with self._tx():
                for order_id, captured in orders.items():
                    self._conn.execute(
                        "INSERT OR IGNORE INTO orders (order_id, captured_paise) VALUES (?, ?)",
                        (order_id, captured),
                    )

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        else:
            self._conn.execute("COMMIT")

    @staticmethod
    def _receipt(row: sqlite3.Row, reused: bool) -> Receipt:
        return Receipt(f"eff_{row['effect_no']:04d}", row["key"], row["order_id"], row["amount_paise"], reused)

    def refund(self, key: str, order_id: str, amount_paise: int) -> Receipt:
        if not isinstance(key, str) or not key:
            raise RefundRejected("idempotency key must be a non-empty string")
        with self._tx():
            existing = self._conn.execute("SELECT * FROM effects WHERE key = ?", (key,)).fetchone()
            if existing is not None:
                if existing["order_id"] != order_id or existing["amount_paise"] != amount_paise:
                    raise IdempotencyConflict(f"key {key} was already committed with different arguments")
                return self._receipt(existing, reused=True)
            order = self._conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
            if order is None:
                raise RefundRejected(f"unknown order {order_id}")
            if amount_paise > order["captured_paise"] - order["refunded_paise"]:
                raise RefundRejected("insufficient refundable balance")
            cursor = self._conn.execute(
                "INSERT INTO effects (key, order_id, amount_paise) VALUES (?, ?, ?)",
                (key, order_id, amount_paise),
            )
            self._conn.execute(
                "UPDATE orders SET refunded_paise = refunded_paise + ? WHERE order_id = ?",
                (amount_paise, order_id),
            )
            row = self._conn.execute("SELECT * FROM effects WHERE effect_no = ?", (cursor.lastrowid,)).fetchone()
            return self._receipt(row, reused=False)

    def lookup(self, key: str) -> Receipt | None:
        row = self._conn.execute("SELECT * FROM effects WHERE key = ?", (key,)).fetchone()
        return self._receipt(row, reused=True) if row is not None else None

    def count_effects(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM effects").fetchone()[0])

    def refunded_paise(self, order_id: str) -> int:
        return int(
            self._conn.execute("SELECT refunded_paise FROM orders WHERE order_id = ?", (order_id,)).fetchone()[0]
        )

    def close(self) -> None:
        self._conn.close()


def worker_main(argv: Iterable[str]) -> int:
    provider_db, ledger_db, intent_id, start_at_text = list(argv)
    provider = SqliteProvider(provider_db, orders={"order-7": 5_000_000})
    ledger = Ledger(ledger_db)
    guard = Guard(provider, ledger, max_calls=3)
    intent = Intent(intent_id=intent_id, order_id="order-7", amount_paise=500_000, authorized=True)
    delay = float(start_at_text) - time.time()
    if delay > 0:
        time.sleep(delay)
    outcome = guard.refund(intent)
    print(
        json.dumps(
            {
                "intent_id": intent.intent_id,
                "state": outcome.state,
                "effect_id": outcome.receipt.effect_id if outcome.receipt else None,
                "key": outcome.receipt.key if outcome.receipt else None,
                "reason": outcome.reason,
            }
        )
    )
    ledger.close()
    provider.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(worker_main(sys.argv[1:]))
