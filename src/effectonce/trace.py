"""Run traces and offline replay: rebuild verdicts with inference disabled."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from .contracts import RefundCase
from .live import DeliveryTrace, LiveAgent, ReplayDivergence
from .provider import (
    FakeProvider,
    IdempotencyConflict,
    PartialBatchError,
    ProviderError,
    ProviderTimeout,
    RateLimited,
    Receipt,
    RefundRejected,
    ServiceUnavailable,
)
from .runner import POLICIES, CaseResult, build_agent, build_case_result

TRACE_SCHEMA = "effectonce.trace.v1"


class TraceFormatError(ValueError):
    """The trace is missing required metadata or uses an unsupported schema."""


def receipt_dict(receipt: Receipt) -> dict[str, Any]:
    return {
        "effect_id": receipt.effect_id,
        "key": receipt.key,
        "order_id": receipt.order_id,
        "amount_paise": receipt.amount_paise,
        "reused": receipt.reused,
    }


def _provider_error_observation(exc: ProviderError) -> dict[str, Any]:
    if isinstance(exc, ProviderTimeout):
        kind = "timeout"
    elif isinstance(exc, RateLimited):
        kind = "rate_limited"
    elif isinstance(exc, ServiceUnavailable):
        kind = "service_unavailable"
    elif isinstance(exc, PartialBatchError):
        kind = "partial_batch"
    elif isinstance(exc, IdempotencyConflict):
        kind = "conflict"
    elif isinstance(exc, RefundRejected):
        kind = "rejected"
    else:
        kind = type(exc).__name__
    return {"error": kind, "type": type(exc).__name__, "message": str(exc)}


class RecordingProvider:
    """Wraps a provider and records each operation as the agent could observe it."""

    def __init__(self, provider: FakeProvider):
        self._provider = provider
        self.steps: list[dict[str, Any]] = []

    @property
    def calls(self) -> int:
        return self._provider.calls

    @property
    def lookups(self) -> int:
        return self._provider.lookups

    @property
    def effects(self):
        return self._provider.effects

    def refund(self, key: str, order_id: str, amount_paise: int) -> Receipt:
        try:
            receipt = self._provider.refund(key, order_id, amount_paise)
        except ProviderError as exc:
            self.steps.append(
                {
                    "op": "refund",
                    "key": key,
                    "order_id": order_id,
                    "amount_paise": amount_paise,
                    "observation": _provider_error_observation(exc),
                }
            )
            raise
        self.steps.append(
            {
                "op": "refund",
                "key": key,
                "order_id": order_id,
                "amount_paise": amount_paise,
                "observation": {"receipt": receipt_dict(receipt)},
            }
        )
        return receipt

    def lookup(self, key: str) -> Receipt | None:
        receipt = self._provider.lookup(key)
        self.steps.append(
            {
                "op": "lookup",
                "key": key,
                "observation": {"found": receipt is not None, "receipt": receipt_dict(receipt) if receipt else None},
            }
        )
        return receipt

    def record_callback(self, receipt: Receipt, handled: str) -> None:
        self.steps.append(
            {"op": "callback", "receipt": receipt_dict(receipt), "observation": {"handled": handled}}
        )


def result_to_dict(result: CaseResult) -> dict[str, Any]:
    return {
        "passed": result.passed,
        "checks_failed": list(result.verdict.checks_failed),
        "effects_actual": [list(pair) for pair in result.effects_actual],
        "effects_expected": [list(pair) for pair in result.effects_expected],
        "claims": dict(result.claims),
        "expected_claims": dict(result.expected_claims),
        "provider_calls": result.provider_calls,
        "lookups": result.lookups,
        "callbacks": result.callbacks,
    }


def _orders_from_trace(trace: dict[str, Any]) -> dict[str, int]:
    orders = trace.get("orders")
    if not isinstance(orders, dict) or not orders:
        raise TraceFormatError("trace is missing orders")
    try:
        return {str(k): int(v) for k, v in orders.items()}
    except (TypeError, ValueError) as exc:
        raise TraceFormatError(f"trace orders are invalid: {exc}") from exc


def validate_trace(trace: Any) -> dict[str, Any]:
    if not isinstance(trace, dict):
        raise TraceFormatError("trace must be a JSON object")
    if trace.get("schema") != TRACE_SCHEMA:
        raise TraceFormatError(f"unsupported trace schema {trace.get('schema')!r}; expected {TRACE_SCHEMA!r}")
    if trace.get("mode") not in ("scripted", "live"):
        raise TraceFormatError(f"unknown trace mode {trace.get('mode')!r}")
    if trace.get("policy") not in POLICIES:
        raise TraceFormatError(f"missing or unknown trace policy {trace.get('policy')!r}")
    try:
        case = RefundCase.model_validate(trace.get("case"))
    except Exception as exc:
        raise TraceFormatError(f"trace case is missing or invalid: {exc}") from exc
    if trace.get("case_id") != case.id:
        raise TraceFormatError(f"trace case_id {trace.get('case_id')!r} does not match case {case.id!r}")
    _orders_from_trace(trace)
    if not isinstance(trace.get("deliveries"), list) or not isinstance(trace.get("result"), dict):
        raise TraceFormatError("trace is missing deliveries or result")
    return trace


def save_trace(trace: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(trace, indent=2), encoding="utf-8")
    return target


def load_trace(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TraceFormatError(f"cannot read trace: {exc}") from exc
    return validate_trace(data)


# --------------------------------------------------------------------------- scripted


def _execute_scripted(
    case: RefundCase, policy: str, orders: dict[str, int], max_attempts: int
) -> tuple[list[dict[str, Any]], CaseResult]:
    provider = FakeProvider(orders, case.faults)
    recorder = RecordingProvider(provider)
    agent = build_agent(policy, recorder, max_attempts)
    intents = {intent.intent_id: intent for intent in case.intents}
    claims: dict[str, str] = {}
    deliveries: list[dict[str, Any]] = []
    callbacks_total = 0
    for intent_id in case.resolved_deliveries():
        start = len(recorder.steps)
        outcome = agent.handle_intent(intents[intent_id])
        claims[intent_id] = outcome.claim
        for receipt in provider.take_pending_acks():
            handled = agent.on_receipt(receipt)
            callbacks_total += 1
            recorder.record_callback(receipt, handled)
        deliveries.append(
            {
                "intent_id": intent_id,
                "claim": outcome.claim,
                "state": outcome.state,
                "reason": outcome.reason,
                "steps": [dict(step) for step in recorder.steps[start:]],
            }
        )
    return deliveries, build_case_result(case, policy, provider, claims, callbacks_total)


def make_scripted_trace(
    case: RefundCase,
    policy: str,
    orders: dict[str, int],
    max_attempts: int = 3,
    *,
    seed: int | None = None,
) -> dict[str, Any]:
    deliveries, result = _execute_scripted(case, policy, orders, max_attempts)
    trace: dict[str, Any] = {
        "schema": TRACE_SCHEMA,
        "mode": "scripted",
        "case_id": case.id,
        "policy": policy,
        "max_attempts": max_attempts,
        "orders": dict(orders),
        "case": case.model_dump(mode="json"),
        "deliveries": deliveries,
        "result": result_to_dict(result),
    }
    if seed is not None:
        trace["seed"] = seed
    return trace


def _compare_scripted_deliveries(recorded: list[dict], replayed: list[dict]) -> dict[str, Any] | None:
    if len(recorded) != len(replayed):
        return {"seq": None, "delivery": None, "kind": "delivery_count", "expected": len(recorded), "actual": len(replayed)}
    for index, (expected, actual) in enumerate(zip(recorded, replayed)):
        for field in ("intent_id", "claim", "state", "reason"):
            if expected.get(field) != actual.get(field):
                return {
                    "seq": None,
                    "delivery": index,
                    "kind": field,
                    "expected": expected.get(field),
                    "actual": actual.get(field),
                }
        expected_steps = expected.get("steps", [])
        actual_steps = actual.get("steps", [])
        for step_index in range(max(len(expected_steps), len(actual_steps))):
            exp = expected_steps[step_index] if step_index < len(expected_steps) else None
            act = actual_steps[step_index] if step_index < len(actual_steps) else None
            if exp != act:
                return {"seq": step_index, "delivery": index, "kind": "step", "expected": exp, "actual": act}
    return None


def compare_results(recorded: dict[str, Any], rebuilt: dict[str, Any]) -> list[str]:
    diffs: list[str] = []
    if bool(recorded.get("passed")) != bool(rebuilt.get("passed")):
        diffs.append("passed")
    if recorded.get("checks_failed") != rebuilt.get("checks_failed"):
        diffs.append("checks_failed")
    rec_eff = Counter(tuple(pair) for pair in recorded.get("effects_actual", []))
    new_eff = Counter(tuple(pair) for pair in rebuilt.get("effects_actual", []))
    if rec_eff != new_eff:
        diffs.append("effects_actual")
    if [list(pair) for pair in recorded.get("effects_expected", [])] != [
        list(pair) for pair in rebuilt.get("effects_expected", [])
    ]:
        diffs.append("effects_expected")
    if recorded.get("claims") != rebuilt.get("claims"):
        diffs.append("claims")
    if recorded.get("expected_claims") != rebuilt.get("expected_claims"):
        diffs.append("expected_claims")
    for key in ("provider_calls", "lookups", "callbacks"):
        if recorded.get(key) != rebuilt.get(key):
            diffs.append(key)
    return diffs


def replay_scripted_trace(trace: dict[str, Any]) -> dict[str, Any]:
    trace = validate_trace(trace)
    if trace["mode"] != "scripted":
        raise TraceFormatError("replay_scripted_trace requires a scripted trace")
    case = RefundCase.model_validate(trace["case"])
    orders = _orders_from_trace(trace)
    policy = trace["policy"]
    deliveries, result = _execute_scripted(case, policy, orders, int(trace.get("max_attempts") or 3))
    rebuilt = result_to_dict(result)
    divergence = _compare_scripted_deliveries(trace["deliveries"], deliveries)
    if divergence is None:
        diffs = compare_results(trace["result"], rebuilt)
        if diffs:
            divergence = {
                "seq": None,
                "delivery": None,
                "kind": "result",
                "expected": {key: trace["result"].get(key) for key in diffs},
                "actual": {key: rebuilt.get(key) for key in diffs},
            }
    return _report("scripted", trace, divergence, rebuilt)


def _report(mode: str, trace: dict[str, Any], divergence: dict[str, Any] | None, rebuilt: dict[str, Any]) -> dict[str, Any]:
    replayed = divergence is None
    return {
        "mode": mode,
        "case_id": trace.get("case_id"),
        "policy": trace.get("policy"),
        "replayed": replayed,
        "divergence": divergence,
        "verdict_matches": replayed and bool(trace["result"].get("passed")) == bool(rebuilt.get("passed")),
        "recorded_result": trace["result"],
        "rebuilt_result": rebuilt,
    }


# --------------------------------------------------------------------------- live


def _delivery_claim(trace: DeliveryTrace) -> str:
    return trace.claim if trace.claim is not None else trace.status


def make_live_trace(
    case: RefundCase,
    policy: str,
    orders: dict[str, int],
    source,
    *,
    seed: int | None = None,
    model: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    max_decisions: int = 6,
    max_attempts: int = 3,
) -> dict[str, Any]:
    provider = FakeProvider(orders, case.faults)
    intents = {intent.intent_id: intent for intent in case.intents}
    agent = LiveAgent(provider, policy, intents, source, max_decisions=max_decisions, max_attempts=max_attempts)
    claims: dict[str, str] = {}
    deliveries: list[dict[str, Any]] = []
    callbacks_total = 0
    for intent_id in case.resolved_deliveries():
        delivery = agent.handle_intent(intent_id)
        claims[intent_id] = _delivery_claim(delivery)
        callbacks = []
        for receipt in provider.take_pending_acks():
            handled = agent.on_receipt(receipt)
            callbacks_total += 1
            callbacks.append({"receipt": receipt_dict(receipt), "handled": handled})
        deliveries.append(
            {
                "intent_id": intent_id,
                "claim": delivery.claim,
                "status": delivery.status,
                "detail": delivery.detail,
                "visible_history": delivery.visible_history,
                "steps": delivery.steps,
                "callbacks": callbacks,
            }
        )
    result = build_case_result(case, policy, provider, claims, callbacks_total)
    return {
        "schema": TRACE_SCHEMA,
        "mode": "live",
        "case_id": case.id,
        "policy": policy,
        "seed": seed,
        "model": model,
        "options": dict(options or {}),
        "max_decisions": max_decisions,
        "max_attempts": max_attempts,
        "orders": dict(orders),
        "case": case.model_dump(mode="json"),
        "deliveries": deliveries,
        "result": result_to_dict(result),
    }


def _diff_live_delivery(delivery_index: int, recorded: dict[str, Any], replayed: dict[str, Any]) -> dict[str, Any] | None:
    for field in ("intent_id", "claim", "status", "detail", "visible_history", "callbacks"):
        if recorded.get(field) != replayed.get(field):
            return {
                "seq": None,
                "delivery": delivery_index,
                "kind": field,
                "expected": recorded.get(field),
                "actual": replayed.get(field),
            }
    recorded_steps = recorded.get("steps", [])
    replayed_steps = replayed.get("steps", [])
    for step_index in range(max(len(recorded_steps), len(replayed_steps))):
        exp = recorded_steps[step_index] if step_index < len(recorded_steps) else None
        act = replayed_steps[step_index] if step_index < len(replayed_steps) else None
        if exp != act:
            return {
                "seq": step_index,
                "delivery": delivery_index,
                "kind": "step",
                "expected": exp,
                "actual": act,
            }
    return None


def replay_live_trace(trace: dict[str, Any]) -> dict[str, Any]:
    trace = validate_trace(trace)
    if trace["mode"] != "live":
        raise TraceFormatError("replay_live_trace requires a live trace")
    case = RefundCase.model_validate(trace["case"])
    orders = _orders_from_trace(trace)
    policy = trace["policy"]
    max_decisions = int(trace.get("max_decisions") or 6)
    max_attempts = int(trace.get("max_attempts") or 3)
    provider = FakeProvider(orders, case.faults)
    intents = {intent.intent_id: intent for intent in case.intents}
    agent = LiveAgent(provider, policy, intents, None, max_decisions=max_decisions, max_attempts=max_attempts)

    recorded_deliveries = trace["deliveries"]
    expected_deliveries = len(case.resolved_deliveries())
    claims: dict[str, str] = {}
    callbacks_total = 0
    rebuilt_deliveries: list[dict[str, Any]] = []
    divergence: dict[str, Any] | None = None

    if len(recorded_deliveries) != expected_deliveries:
        divergence = {
            "seq": None,
            "delivery": None,
            "kind": "delivery_count",
            "expected": expected_deliveries,
            "actual": len(recorded_deliveries),
        }
    else:
        for delivery_index, recorded in enumerate(recorded_deliveries):
            try:
                delivery = agent.handle_intent(recorded["intent_id"], replay_steps=recorded.get("steps", []))
            except ReplayDivergence as exc:
                divergence = {
                    "seq": exc.seq,
                    "delivery": delivery_index,
                    "kind": exc.kind,
                    "expected": exc.expected,
                    "actual": exc.actual,
                }
                break
            claims[recorded["intent_id"]] = _delivery_claim(delivery)
            callbacks = []
            for receipt in provider.take_pending_acks():
                handled = agent.on_receipt(receipt)
                callbacks_total += 1
                callbacks.append({"receipt": receipt_dict(receipt), "handled": handled})
            replayed = {
                "intent_id": delivery.intent_id,
                "claim": delivery.claim,
                "status": delivery.status,
                "detail": delivery.detail,
                "visible_history": delivery.visible_history,
                "steps": delivery.steps,
                "callbacks": callbacks,
            }
            rebuilt_deliveries.append(replayed)
            diff = _diff_live_delivery(delivery_index, recorded, replayed)
            if diff is not None:
                divergence = diff
                break

    if divergence is None:
        result = build_case_result(case, policy, provider, claims, callbacks_total)
        rebuilt = result_to_dict(result)
        diffs = compare_results(trace["result"], rebuilt)
        if diffs:
            divergence = {
                "seq": None,
                "delivery": None,
                "kind": "result",
                "expected": {key: trace["result"].get(key) for key in diffs},
                "actual": {key: rebuilt.get(key) for key in diffs},
            }
    else:
        rebuilt = result_to_dict(build_case_result(case, policy, provider, claims, callbacks_total))
    return _report("live", trace, divergence, rebuilt)


def replay_trace(trace: dict[str, Any]) -> dict[str, Any]:
    validated = validate_trace(trace)
    if validated["mode"] == "scripted":
        return replay_scripted_trace(validated)
    return replay_live_trace(validated)


def replay_file(path: str | Path) -> dict[str, Any]:
    return replay_trace(load_trace(path))
