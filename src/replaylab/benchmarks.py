"""In-process overhead measurement: direct provider call vs one guarded call."""
from __future__ import annotations

import math
import platform
import sqlite3
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .contracts import Intent
from .guard import Guard
from .ledger import Ledger
from .provider import FakeProvider


@dataclass(frozen=True)
class OverheadReport:
    calls: int
    amount_paise: int
    raw_p50_ms: float
    raw_p95_ms: float
    guarded_p50_ms: float
    guarded_p95_ms: float
    added_p50_ms: float
    added_p95_ms: float
    guard_calls_per_sec: float
    sqlite_version: str
    python_version: str
    platform: str


def _percentile(samples: list[float], pct: float) -> float:
    ordered = sorted(samples)
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return ordered[rank - 1]


def _timed(fn) -> float:
    start = time.perf_counter_ns()
    fn()
    return (time.perf_counter_ns() - start) / 1_000_000.0


def measure_overhead(calls: int = 10_000, amount_paise: int = 100) -> OverheadReport:
    if calls < 1:
        raise ValueError("calls must be >= 1")
    orders = {"order-7": (calls + 1) * amount_paise}

    raw_provider = FakeProvider(orders)
    raw_samples = [
        _timed(lambda i=i: raw_provider.refund(f"raw-{i}", "order-7", amount_paise)) for i in range(calls)
    ]

    with tempfile.TemporaryDirectory() as tmp:
        ledger = Ledger(Path(tmp) / "ledger.db")
        guarded_provider = FakeProvider(orders)
        guard = Guard(guarded_provider, ledger, max_calls=3)
        intents = [
            Intent(intent_id=f"bench-{i:05d}", order_id="order-7", amount_paise=amount_paise) for i in range(calls)
        ]
        guarded_samples = [_timed(lambda intent=intent: guard.refund(intent)) for intent in intents]
        ledger.close()

    raw_p50 = _percentile(raw_samples, 50)
    raw_p95 = _percentile(raw_samples, 95)
    guarded_p50 = _percentile(guarded_samples, 50)
    guarded_p95 = _percentile(guarded_samples, 95)
    elapsed_s = sum(guarded_samples) / 1000.0
    return OverheadReport(
        calls=calls,
        amount_paise=amount_paise,
        raw_p50_ms=round(raw_p50, 4),
        raw_p95_ms=round(raw_p95, 4),
        guarded_p50_ms=round(guarded_p50, 4),
        guarded_p95_ms=round(guarded_p95, 4),
        added_p50_ms=round(guarded_p50 - raw_p50, 4),
        added_p95_ms=round(guarded_p95 - raw_p95, 4),
        guard_calls_per_sec=round(calls / elapsed_s, 1) if elapsed_s > 0 else float("inf"),
        sqlite_version=sqlite3.sqlite_version,
        python_version=platform.python_version(),
        platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
    )


def overhead_markdown(report: OverheadReport) -> str:
    return "\n".join(
        [
            f"- Calls: {report.calls} guarded intents, {report.amount_paise} paise each, no faults",
            f"- Raw provider call: p50 {report.raw_p50_ms} ms, p95 {report.raw_p95_ms} ms",
            f"- Guarded call (memory ledger excluded, SQLite file ledger, WAL+NORMAL): p50 {report.guarded_p50_ms} ms, "
            f"p95 {report.guarded_p95_ms} ms",
            f"- Added latency: p50 {report.added_p50_ms} ms, p95 {report.added_p95_ms} ms",
            f"- Guard throughput: {report.guard_calls_per_sec} calls/s",
            f"- Environment: Python {report.python_version}, SQLite {report.sqlite_version}, {report.platform}",
            "- Scope: in-process simulator, no HTTP, no model inference, `Intent` construction excluded from timing",
        ]
    )
