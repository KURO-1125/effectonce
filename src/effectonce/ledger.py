"""Durable intent ledger. SQLite is the default store; ':memory:' is used by tests."""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .contracts import Intent
from .provider import Receipt

STATES = ("pending", "in_flight", "ambiguous", "resolved", "denied", "failed", "unresolved")
REASON_ATTEMPT_BUDGET_EXHAUSTED = "attempt_budget_exhausted"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS intents (
    intent_id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    kind TEXT NOT NULL,
    key TEXT NOT NULL UNIQUE,
    order_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
    authorized INTEGER NOT NULL CHECK (authorized IN (0, 1)),
    state TEXT NOT NULL CHECK (state IN ('pending','in_flight','ambiguous','resolved','denied','failed','unresolved')),
    reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    intent_id TEXT NOT NULL REFERENCES intents(intent_id) ON DELETE CASCADE,
    attempt_no INTEGER NOT NULL CHECK (attempt_no > 0),
    key TEXT NOT NULL,
    outcome TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    PRIMARY KEY (intent_id, attempt_no)
);
CREATE TABLE IF NOT EXISTS effects (
    effect_id TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL UNIQUE REFERENCES intents(intent_id) ON DELETE CASCADE,
    key TEXT NOT NULL UNIQUE,
    order_id TEXT NOT NULL,
    amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
    recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    event_no INTEGER PRIMARY KEY AUTOINCREMENT,
    intent_id TEXT,
    kind TEXT NOT NULL,
    detail TEXT,
    at TEXT NOT NULL
);
"""


class LedgerError(Exception):
    pass


class LedgerConflict(LedgerError):
    """The intent exists with different immutable fields."""


class LedgerInvariantError(LedgerError):
    """A write would break the one-effect-per-intent / one-effect-per-key invariant."""


class ReceiptTargetMismatch(LedgerInvariantError):
    """A receipt's key, target order or amount does not match the stored intent."""


def _is_locked(exc: sqlite3.OperationalError) -> bool:
    text = str(exc).lower()
    return "locked" in text or "busy" in text


def _retry_locked(action, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return action()
        except sqlite3.OperationalError as exc:
            if not _is_locked(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


@dataclass(frozen=True)
class IntentRow:
    intent_id: str
    fingerprint: str
    key: str
    order_id: str
    amount_paise: int
    authorized: bool
    state: str
    reason: str | None
    attempts: int
    updated_at: str


@dataclass(frozen=True)
class AttemptRow:
    intent_id: str
    attempt_no: int
    key: str
    outcome: str | None
    started_at: str
    finished_at: str | None


@dataclass(frozen=True)
class EventRow:
    event_no: int
    intent_id: str | None
    kind: str
    detail: str | None
    at: str


class Ledger:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        if self.path != ":memory:":
            # WAL + NORMAL survives a process crash; the write-ahead attempt row is what we rely on.
            def _prepare() -> None:
                self._conn.execute("PRAGMA journal_mode = WAL")
                self._conn.execute("PRAGMA synchronous = NORMAL")

            # Switching to WAL can fail immediately when two processes open a fresh file together.
            _retry_locked(_prepare)
        _retry_locked(lambda: self._conn.executescript(_SCHEMA))

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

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
    def _select_intent(conn: sqlite3.Connection, intent_id: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT i.*, (SELECT COUNT(*) FROM attempts a WHERE a.intent_id = i.intent_id) AS attempts "
            "FROM intents i WHERE i.intent_id = ?",
            (intent_id,),
        ).fetchone()

    @staticmethod
    def _to_row(row: sqlite3.Row) -> IntentRow:
        return IntentRow(
            intent_id=row["intent_id"],
            fingerprint=row["fingerprint"],
            key=row["key"],
            order_id=row["order_id"],
            amount_paise=row["amount_paise"],
            authorized=bool(row["authorized"]),
            state=row["state"],
            reason=row["reason"],
            attempts=row["attempts"],
            updated_at=row["updated_at"],
        )

    def upsert_intent(self, intent: Intent, key: str) -> IntentRow:
        now = self._now()
        fingerprint = intent.fingerprint()
        with self._tx() as conn:
            row = conn.execute("SELECT fingerprint FROM intents WHERE intent_id = ?", (intent.intent_id,)).fetchone()
            if row is None:
                try:
                    conn.execute(
                        "INSERT INTO intents (intent_id, fingerprint, kind, key, order_id, amount_paise, authorized, "
                        "state, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                        (
                            intent.intent_id,
                            fingerprint,
                            intent.kind,
                            key,
                            intent.order_id,
                            intent.amount_paise,
                            int(intent.authorized),
                            now,
                            now,
                        ),
                    )
                except sqlite3.IntegrityError as exc:
                    raise LedgerConflict(f"cannot store intent {intent.intent_id}: {exc}") from exc
            elif row["fingerprint"] != fingerprint:
                raise LedgerConflict(f"intent {intent.intent_id} changed; intents are immutable")
            stored = self._select_intent(conn, intent.intent_id)
        return self._to_row(stored)

    def get_intent(self, intent_id: str) -> IntentRow | None:
        row = self._select_intent(self._conn, intent_id)
        return self._to_row(row) if row is not None else None

    def find_by_key(self, key: str) -> IntentRow | None:
        row = self._conn.execute(
            "SELECT i.*, (SELECT COUNT(*) FROM attempts a WHERE a.intent_id = i.intent_id) AS attempts "
            "FROM intents i WHERE i.key = ?",
            (key,),
        ).fetchone()
        return self._to_row(row) if row is not None else None

    def set_state(self, intent_id: str, state: str, reason: str | None = None) -> None:
        if state not in STATES:
            raise LedgerError(f"unknown state {state!r}")
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE intents SET state = ?, reason = ?, updated_at = ? WHERE intent_id = ? "
                "AND state IN ('pending', 'in_flight', 'ambiguous')",
                (state, reason, self._now(), intent_id),
            )
            if cur.rowcount != 1 and self._select_intent(conn, intent_id) is None:
                raise LedgerError(f"unknown intent {intent_id}")

    def begin_attempt(
        self, intent_id: str, key: str, *, observed: IntentRow | None = None, max_calls: int | None = None
    ) -> int | None:
        """Reserve a call under the write lock. None means reload before doing any I/O."""
        with self._tx() as conn:
            row = self._select_intent(conn, intent_id)
            if row is None:
                raise LedgerError(f"unknown intent {intent_id}")
            if key != row["key"] or not row["authorized"]:
                raise LedgerConflict(f"invalid attempt for intent {intent_id}")
            # A competing worker may have sent a write since our last read-back.
            if observed is not None and self._to_row(row) != observed:
                return None
            if row["state"] not in ("pending", "in_flight", "ambiguous"):
                return None
            now = self._now()
            if max_calls is not None and row["attempts"] >= max_calls:
                conn.execute(
                    "UPDATE intents SET state = 'unresolved', reason = ?, updated_at = ? WHERE intent_id = ?",
                    (REASON_ATTEMPT_BUDGET_EXHAUSTED, now, intent_id),
                )
                return None
            next_no = row["attempts"] + 1
            conn.execute(
                "INSERT INTO attempts (intent_id, attempt_no, key, started_at) VALUES (?, ?, ?, ?)",
                (intent_id, next_no, key, now),
            )
            conn.execute(
                "UPDATE intents SET state = 'in_flight', reason = NULL, updated_at = ? WHERE intent_id = ?",
                (now, intent_id),
            )
        return next_no

    def finish_attempt(self, intent_id: str, attempt_no: int, outcome: str) -> None:
        with self._tx() as conn:
            self._finish_attempt(conn, intent_id, attempt_no, outcome)

    @staticmethod
    def _finish_attempt(conn: sqlite3.Connection, intent_id: str, attempt_no: int, outcome: str) -> None:
        cur = conn.execute(
            "UPDATE attempts SET outcome = ?, finished_at = ? WHERE intent_id = ? AND attempt_no = ? AND outcome IS NULL",
            (outcome, Ledger._now(), intent_id, attempt_no),
        )
        if cur.rowcount != 1:
            raise LedgerError(f"attempt {attempt_no} of {intent_id} is missing or already finished")

    def mark_outcome(self, intent_id: str, attempt_no: int, outcome: str, state: str, reason: str | None = None) -> None:
        if state not in STATES:
            raise LedgerError(f"unknown state {state!r}")
        now = self._now()
        with self._tx() as conn:
            self._finish_attempt(conn, intent_id, attempt_no, outcome)
            # Always retain the attempt history. Only the latest pending response
            # can change state, and it cannot undo a reconciled receipt.
            conn.execute(
                "UPDATE intents SET state = ?, reason = ?, updated_at = ? "
                "WHERE intent_id = ? AND state = 'in_flight' AND "
                "? = (SELECT MAX(attempt_no) FROM attempts WHERE intent_id = ?)",
                (state, reason, now, intent_id, attempt_no, intent_id),
            )

    def record_effect(self, intent_id: str, receipt: Receipt) -> bool:
        """Returns True when a new effect row was recorded, False if this exact receipt was already present."""
        with self._tx() as conn:
            return self._insert_effect(conn, intent_id, receipt)

    @staticmethod
    def _insert_effect(conn: sqlite3.Connection, intent_id: str, receipt: Receipt) -> bool:
        intent = conn.execute(
            "SELECT key, order_id, amount_paise FROM intents WHERE intent_id = ?", (intent_id,)
        ).fetchone()
        if intent is None:
            raise LedgerError(f"unknown intent {intent_id}")
        if (
            not receipt.effect_id
            or receipt.key != intent["key"]
            or receipt.order_id != intent["order_id"]
            or receipt.amount_paise != intent["amount_paise"]
        ):
            raise ReceiptTargetMismatch(
                f"receipt for intent {intent_id} does not match its key, target order or amount"
            )
        existing = conn.execute(
            "SELECT effect_id, intent_id, key FROM effects WHERE effect_id = ? OR key = ? OR intent_id = ?",
            (receipt.effect_id, receipt.key, intent_id),
        ).fetchone()
        if existing is not None:
            same = (
                existing["effect_id"] == receipt.effect_id
                and existing["intent_id"] == intent_id
                and existing["key"] == receipt.key
            )
            if same:
                return False
            raise LedgerInvariantError(
                f"refusing a second effect for intent {intent_id} (key {receipt.key})"
            )
        try:
            conn.execute(
                "INSERT INTO effects (effect_id, intent_id, key, order_id, amount_paise, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    receipt.effect_id,
                    intent_id,
                    receipt.key,
                    receipt.order_id,
                    receipt.amount_paise,
                    Ledger._now(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise LedgerInvariantError(f"cannot record effect for intent {intent_id}: {exc}") from exc
        return True

    def complete_resolved(self, intent_id: str, attempt_no: int, outcome: str, receipt: Receipt) -> None:
        now = self._now()
        with self._tx() as conn:
            self._finish_attempt(conn, intent_id, attempt_no, outcome)
            self._insert_effect(conn, intent_id, receipt)
            conn.execute(
                "UPDATE intents SET state = 'resolved', reason = NULL, updated_at = ? WHERE intent_id = ?",
                (now, intent_id),
            )

    def reconcile(self, intent_id: str, receipt: Receipt, event_kind: str) -> bool:
        """Mark an intent resolved from a receipt learned out-of-band (read-back or callback)."""
        now = self._now()
        with self._tx() as conn:
            recorded = self._insert_effect(conn, intent_id, receipt)
            conn.execute(
                "UPDATE intents SET state = 'resolved', reason = NULL, updated_at = ? WHERE intent_id = ?",
                (now, intent_id),
            )
            conn.execute(
                "INSERT INTO events (intent_id, kind, detail, at) VALUES (?, ?, ?, ?)",
                (intent_id, event_kind, receipt.effect_id, now),
            )
        return recorded

    def effect_for(self, intent_id: str) -> Receipt | None:
        row = self._conn.execute("SELECT * FROM effects WHERE intent_id = ?", (intent_id,)).fetchone()
        if row is None:
            return None
        return Receipt(row["effect_id"], row["key"], row["order_id"], row["amount_paise"], reused=True)

    def count_attempts(self, intent_id: str) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) AS n FROM attempts WHERE intent_id = ?", (intent_id,)
        ).fetchone()["n"]

    def attempts(self, intent_id: str) -> list[AttemptRow]:
        rows = self._conn.execute(
            "SELECT * FROM attempts WHERE intent_id = ? ORDER BY attempt_no", (intent_id,)
        ).fetchall()
        return [
            AttemptRow(r["intent_id"], r["attempt_no"], r["key"], r["outcome"], r["started_at"], r["finished_at"])
            for r in rows
        ]

    def add_event(self, intent_id: str | None, kind: str, detail: str | None = None) -> None:
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO events (intent_id, kind, detail, at) VALUES (?, ?, ?, ?)",
                (intent_id, kind, detail, self._now()),
            )

    def events(self, intent_id: str | None = None) -> list[EventRow]:
        if intent_id is None:
            rows = self._conn.execute("SELECT * FROM events ORDER BY event_no").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE intent_id = ? ORDER BY event_no", (intent_id,)
            ).fetchall()
        return [EventRow(r["event_no"], r["intent_id"], r["kind"], r["detail"], r["at"]) for r in rows]
