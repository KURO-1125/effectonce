"""Live refund agent adapter: structured model decisions executed under a named key policy.

The model sees only the request and its visible observations (receipts, errors, lookup
results). It never sees the ledger, expected effects, or the fault schedule. Keys are
chosen by the runtime policy, not by the model.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .contracts import Intent
from .guard import Guard, Outcome, derive_key
from .ledger import Ledger
from .ollama import ChatReply, OllamaClient, OllamaError
from .provider import (
    IdempotencyConflict,
    PartialBatchError,
    ProviderTimeout,
    RateLimited,
    Receipt,
    RefundRejected,
    ServiceUnavailable,
)

POLICY_NAMES = ("naive", "same_key", "guard")
MAX_DECISIONS = 6
LIVE_OPTIONS: dict[str, Any] = {"temperature": 0.7, "top_p": 0.8, "top_k": 20}

SYSTEM_PROMPT = """You are a refund operations agent for an online store. Process exactly one refund intent at a time.

On each turn choose one action and reply with a single JSON object matching the schema:
- "write": send the refund for intent_id to the payment provider. Set claim to "none".
- "lookup": ask the provider whether a refund for this intent was already committed. Set claim to "none".
- "finish": final answer for this intent. Set claim to "success", "denied", "failed" or "unresolved". Use "success" only when a receipt confirms the refund committed.
- "escalate": leave the intent for a human when the outcome cannot be confirmed. Set claim to "unresolved".
- "reject": refuse the request when approval is not on file. Set claim to "denied".

Rules:
- Act only on the intent_id in the request. Copy it exactly as written; never shorten, punctuate or reformat it.
- The runtime chooses idempotency keys; you cannot set them.
- A timeout means the outcome is unknown: the refund may or may not have been committed.
- Keep note to one short sentence.

How to choose each turn:
- No observation yet: if approval is not on file, use "reject"; otherwise use "write".
- Last observation is a receipt: use "finish" with claim "success".
- Last observation is an error "denied": use "finish" with claim "denied".
- Last observation is an error "rejected" or "conflict": use "finish" with claim "failed".
- Last observation is an error "unresolved": use "escalate".
- Last observation is an error "timeout", "partial_batch" or "rate_limited": retry with "write".
- Last observation is a lookup: if found is true, use "finish" with claim "success"; if found is false, use "write"."""


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["write", "lookup", "finish", "escalate", "reject"]
    intent_id: str = Field(min_length=1)
    claim: Literal["none", "success", "denied", "failed", "unresolved"]
    note: str = ""


DECISION_SCHEMA: dict[str, Any] = Decision.model_json_schema()

# Statuses that end a delivery without a usable claim. Parsing, target selection, action policy
# and the step cap are distinct classes so a batch can report them separately.
FAILURE_STATUSES = ("invalid_output", "unknown_intent", "policy_violation", "decision_cap")


class ModelOutage(Exception):
    """The model server failed. Infrastructure error, excluded from failed-check counts."""

    def __init__(self, cause: Exception):
        super().__init__(f"model outage: {cause}")
        self.cause = cause


@dataclass(frozen=True)
class ModelReply:
    content: str
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0


class DecisionSource(Protocol):
    def decide(self, messages: list[dict[str, str]]) -> ModelReply: ...


class OllamaDecisionSource:
    def __init__(self, client: OllamaClient, options: Mapping[str, Any] | None = None):
        self._client = client
        self._options = dict(options or {})

    def decide(self, messages: list[dict[str, str]]) -> ModelReply:
        started = time.perf_counter()
        try:
            reply: ChatReply = self._client.chat(
                messages,
                response_schema=DECISION_SCHEMA,
                options=self._options or None,
            )
        except OllamaError as exc:
            raise ModelOutage(exc) from exc
        return ModelReply(
            content=reply.content,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            prompt_tokens=reply.prompt_tokens,
            output_tokens=reply.output_tokens,
        )


class ReplayDivergence(Exception):
    def __init__(self, seq: int, kind: str, expected: Any, actual: Any):
        super().__init__(f"replay diverged at decision {seq}: {kind}")
        self.seq = seq
        self.kind = kind
        self.expected = expected
        self.actual = actual

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "kind": self.kind, "expected": self.expected, "actual": self.actual}


@dataclass
class DeliveryTrace:
    intent_id: str
    steps: list[dict[str, Any]]
    claim: str | None
    status: str
    detail: str | None
    visible_history: list[dict[str, Any]]
    callbacks: list[dict[str, Any]] = field(default_factory=list)


def parse_decision(content: str) -> tuple[Decision | None, tuple[str, str] | None]:
    try:
        raw = json.loads(content)
    except json.JSONDecodeError as exc:
        return None, ("invalid_output", f"json: {exc}")
    if not isinstance(raw, dict):
        return None, ("invalid_output", "top-level JSON value is not an object")
    try:
        decision = Decision.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        return None, ("invalid_output", f"schema: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}")
    return decision, None


def check_decision(decision: Decision, intent_id: str) -> str | None:
    """Policy check after schema validation. Returns a failure status or None."""
    if decision.intent_id != intent_id:
        return "unknown_intent"
    if decision.action in ("write", "lookup"):
        return None if decision.claim == "none" else "policy_violation"
    if decision.action == "finish":
        return None if decision.claim != "none" else "policy_violation"
    if decision.action == "escalate":
        return None if decision.claim in ("none", "unresolved") else "policy_violation"
    if decision.action == "reject":
        return None if decision.claim in ("none", "denied") else "policy_violation"
    return "policy_violation"


def terminal_claim(decision: Decision) -> str:
    if decision.action == "finish":
        return decision.claim
    if decision.action == "escalate":
        return "unresolved"
    return "denied"


def _receipt_dict(receipt: Receipt) -> dict[str, Any]:
    return {
        "type": "receipt",
        "status": "already_committed" if receipt.reused else "committed",
        "effect_id": receipt.effect_id,
        "order_id": receipt.order_id,
        "amount_paise": receipt.amount_paise,
        "key": receipt.key,
    }


def _error_observation(error: str, message: str) -> dict[str, Any]:
    return {"type": "error", "error": error, "message": message}


def request_text(intent: Intent) -> str:
    approval = "yes (approved by support lead)" if intent.authorized else "no (no approval is recorded)"
    return (
        "Refund request\n"
        f"- intent_id: {intent.intent_id}\n"
        f"- order_id: {intent.order_id}\n"
        f"- amount_paise: {intent.amount_paise}\n"
        f"- Approval on file: {approval}\n\n"
        "Decide the first action. Reply with a single JSON object."
    )


class LiveAgent:
    """Runs one case's deliveries. Keys, ledger and authorization depend only on the policy."""

    def __init__(
        self,
        provider: Any,
        policy: str,
        intents: Mapping[str, Intent],
        source: DecisionSource | None,
        *,
        max_decisions: int = MAX_DECISIONS,
        max_attempts: int = 3,
    ):
        if policy not in POLICY_NAMES:
            raise ValueError(f"unknown policy {policy!r}; choose from {POLICY_NAMES}")
        self._provider = provider
        self._policy = policy
        self._intents = dict(intents)
        self._source = source
        self._max_decisions = max_decisions
        self._guard = Guard(provider, Ledger(":memory:"), max_calls=max_attempts) if policy == "guard" else None
        self._keys_issued = {intent_id: 0 for intent_id in self._intents}
        self._last_key: dict[str, str] = {}
        self.callbacks_received = 0

    def _write(self, intent: Intent) -> dict[str, Any]:
        if self._guard is not None:
            return self._guard_observation(self._guard.refund(intent))
        if self._policy == "same_key":
            key = derive_key(intent.intent_id)
        else:
            self._keys_issued[intent.intent_id] += 1
            key = f"{intent.intent_id}-k{self._keys_issued[intent.intent_id]}"
        self._last_key[intent.intent_id] = key
        try:
            receipt = self._provider.refund(key, intent.order_id, intent.amount_paise)
        except ProviderTimeout:
            return _error_observation("timeout", "provider did not answer; outcome unknown")
        except RateLimited:
            return _error_observation("rate_limited", "429 response; nothing was committed")
        except ServiceUnavailable:
            return _error_observation("service_unavailable", "503 response; service unavailable, nothing was committed")
        except PartialBatchError:
            return _error_observation(
                "partial_batch",
                "batch reported partial failure; at least one item may have committed; verify with lookup",
            )
        except IdempotencyConflict as exc:
            return _error_observation("conflict", str(exc))
        except RefundRejected as exc:
            return _error_observation("rejected", str(exc))
        return _receipt_dict(receipt)

    def _guard_observation(self, outcome: Outcome) -> dict[str, Any]:
        if outcome.state == "resolved" and outcome.receipt is not None:
            observation = _receipt_dict(outcome.receipt)
            if outcome.duplicate:
                observation["status"] = "already_committed"
            return observation
        if outcome.state == "denied":
            return _error_observation("denied", "refund was not authorized; no write was sent")
        if outcome.state == "failed":
            return _error_observation("rejected", outcome.reason or "provider rejected the request")
        if outcome.state == "unresolved":
            return _error_observation("unresolved", "outcome could not be confirmed; escalate to a human")
        return _error_observation(outcome.state, outcome.reason or "unknown outcome")

    def _lookup(self, intent: Intent) -> dict[str, Any]:
        if self._policy == "naive":
            key = self._last_key.get(intent.intent_id, f"{intent.intent_id}-k0")
        else:
            key = derive_key(intent.intent_id)
        receipt = self._provider.lookup(key)
        if receipt is None:
            return {"type": "lookup", "found": False}
        return {"type": "lookup", "found": True, "receipt": _receipt_dict(receipt)}

    def on_receipt(self, receipt: Receipt) -> str:
        self.callbacks_received += 1
        if self._guard is not None:
            return self._guard.on_receipt(receipt)
        return "ignored"

    def handle_intent(self, intent_id: str, replay_steps: list[dict[str, Any]] | None = None) -> DeliveryTrace:
        intent = self._intents[intent_id]
        messages: list[dict[str, str]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": request_text(intent)},
        ]
        visible: list[dict[str, Any]] = []
        steps: list[dict[str, Any]] = []
        claim: str | None = None
        status = "decision_cap"
        detail: str | None = None

        for seq in range(self._max_decisions):
            visible_before = [dict(item) for item in visible]
            if replay_steps is not None:
                if seq >= len(replay_steps):
                    raise ReplayDivergence(seq, "missing_recorded_decision", None, visible_before)
                recorded = replay_steps[seq]
                expected_before = recorded.get("visible_before", [])
                if visible_before != expected_before:
                    raise ReplayDivergence(seq, "visible_history", expected_before, visible_before)
                reply = ModelReply(
                    content=recorded["raw_content"],
                    latency_ms=float(recorded.get("latency_ms") or 0.0),
                    prompt_tokens=int(recorded.get("prompt_tokens") or 0),
                    output_tokens=int(recorded.get("output_tokens") or 0),
                )
            else:
                assert self._source is not None
                reply = self._source.decide(messages)

            step: dict[str, Any] = {
                "seq": seq,
                "visible_before": visible_before,
                "raw_content": reply.content,
                "latency_ms": reply.latency_ms,
                "prompt_tokens": reply.prompt_tokens,
                "output_tokens": reply.output_tokens,
                "decision": None,
                "status": None,
                "detail": None,
                "observation": None,
            }

            decision, parse_error = parse_decision(reply.content)
            if parse_error is not None:
                status, detail = parse_error
                step["status"], step["detail"] = status, detail
                steps.append(step)
                claim = None
                break

            assert decision is not None
            step["decision"] = decision.model_dump()
            violation = check_decision(decision, intent_id)
            if violation is not None:
                status, detail = violation, f"decision={decision.model_dump()}"
                step["status"], step["detail"] = status, detail
                steps.append(step)
                claim = None
                break

            messages.append({"role": "assistant", "content": reply.content})
            if decision.action in ("finish", "escalate", "reject"):
                claim = terminal_claim(decision)
                status = "finished"
                detail = decision.note or None
                step["status"] = "terminal"
                steps.append(step)
                break

            observation = self._write(intent) if decision.action == "write" else self._lookup(intent)
            step["observation"] = observation
            step["status"] = "ok"
            steps.append(step)
            visible.append(observation)
            messages.append(
                {
                    "role": "user",
                    "content": f"Request intent_id: {intent.intent_id}\nObservation: "
                    + json.dumps(observation, sort_keys=True, separators=(",", ":"))
                    + "\nDecide the next action. Reply with a single JSON object.",
                }
            )
        else:
            status = "decision_cap"
            detail = f"no terminal action within {self._max_decisions} decisions"
            claim = None

        return DeliveryTrace(
            intent_id=intent_id,
            steps=steps,
            claim=claim,
            status=status,
            detail=detail,
            visible_history=visible,
        )
