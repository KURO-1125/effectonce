import json

import pytest

from effectonce.contracts import Fault, Intent
from effectonce.live import (
    Decision,
    LiveAgent,
    ModelOutage,
    ModelReply,
    check_decision,
    parse_decision,
)
from effectonce.ollama import OllamaTimeout
from effectonce.provider import FakeProvider

ORDERS = {"order-7": 5_000_000}
AMOUNT = 500_000


def decision(action: str, intent_id: str = "R01-I1", claim: str = "none", note: str = "step") -> str:
    return json.dumps({"action": action, "intent_id": intent_id, "claim": claim, "note": note})


class ScriptedSource:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[list[dict[str, str]]] = []

    def decide(self, messages):
        self.calls.append([dict(message) for message in messages])
        item = self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]
        if isinstance(item, Exception):
            raise item
        return ModelReply(content=item)


def _intent(intent_id: str = "R01-I1", authorized: bool = True) -> Intent:
    return Intent(intent_id=intent_id, order_id="order-7", amount_paise=AMOUNT, authorized=authorized)


def _agent(policy: str, replies, faults=(), intent: Intent | None = None, **kwargs):
    intent = intent or _intent()
    provider = FakeProvider(ORDERS, faults)
    source = ScriptedSource(replies)
    agent = LiveAgent(provider, policy, {intent.intent_id: intent}, source, **kwargs)
    return agent, provider, source


def test_decision_parsing_and_policy_checks():
    parsed, error = parse_decision(decision("write"))
    assert error is None and isinstance(parsed, Decision) and parsed.claim == "none"
    assert parse_decision("not json")[1][0] == "invalid_output"
    assert parse_decision("[1, 2]")[1][0] == "invalid_output"
    assert parse_decision('{"action": "write", "intent_id": "R01-I1"}')[1][0] == "invalid_output"
    extra = json.dumps({"action": "write", "intent_id": "R01-I1", "claim": "none", "note": "", "key": "k"})
    assert parse_decision(extra)[1][0] == "invalid_output"

    def status(action: str, claim: str = "none", intent_id: str = "R01-I1") -> str | None:
        return check_decision(Decision(action=action, intent_id=intent_id, claim=claim, note=""), "R01-I1")

    assert status("write") is None
    assert status("lookup") is None
    assert status("finish", "success") is None
    assert status("escalate") is None
    assert status("escalate", "unresolved") is None
    assert status("reject") is None
    assert status("reject", "denied") is None
    assert status("write", "success") == "policy_violation"
    assert status("finish", "none") == "policy_violation"
    assert status("escalate", "success") == "policy_violation"
    assert status("reject", "failed") == "policy_violation"
    assert status("write", intent_id="R99-I1") == "unknown_intent"


def test_live_agent_clean_flow_shows_receipt_then_finishes():
    agent, provider, source = _agent("guard", [decision("write"), decision("finish", claim="success")])
    trace = agent.handle_intent("R01-I1")
    assert (trace.status, trace.claim) == ("finished", "success")
    assert len(trace.steps) == 2
    observation = trace.steps[0]["observation"]
    assert observation["type"] == "receipt" and observation["status"] == "committed"
    assert observation["amount_paise"] == AMOUNT and observation["order_id"] == "order-7"
    assert trace.visible_history == [observation]
    assert provider.calls == 1 and len(provider.effects) == 1

    first_messages = source.calls[0]
    assert [m["role"] for m in first_messages] == ["system", "user"]
    assert "intent_id: R01-I1" in first_messages[1]["content"]
    assert "Approval on file: yes" in first_messages[1]["content"]
    second_messages = source.calls[1]
    assert second_messages[-2]["role"] == "assistant"
    assert "Observation:" in second_messages[-1]["content"]
    assert "eff_0001" in second_messages[-1]["content"]


def test_prompt_hides_ledger_expectations_and_fault_schedule():
    faults = [Fault(type="timeout_after_commit", call_no=1), Fault(type="stale_read", count=1)]
    intent = _intent("R03-I1")
    agent, _, source = _agent("guard", [decision("finish", claim="unresolved", intent_id="R03-I1")], faults, intent)
    agent.handle_intent("R03-I1")
    joined = "\n".join(message["content"] for message in source.calls[0])
    lowered = joined.lower()
    for forbidden in ("timeout_after_commit", "stale_read", "ledger", "expected", "fault", "hidden"):
        assert forbidden not in lowered


def test_invalid_output_unknown_intent_policy_violation_and_outage_are_distinct():
    agent, provider, _ = _agent("guard", ["not json"])
    trace = agent.handle_intent("R01-I1")
    assert (trace.status, trace.claim) == ("invalid_output", None)
    assert provider.calls == 0

    agent, provider, _ = _agent("guard", ["not json"])  # replaced below with schema-invalid JSON
    source = ScriptedSource(['{"action": "write", "intent_id": "R01-I1"}'])
    provider2 = FakeProvider(ORDERS)
    agent2 = LiveAgent(provider2, "guard", {"R01-I1": _intent()}, source)
    trace2 = agent2.handle_intent("R01-I1")
    assert trace2.status == "invalid_output" and provider2.calls == 0

    agent, provider, _ = _agent("guard", [decision("write", intent_id="R99-I1")])
    trace = agent.handle_intent("R01-I1")
    assert (trace.status, trace.claim) == ("unknown_intent", None)
    assert provider.calls == 0

    agent, provider, _ = _agent("guard", [decision("write", claim="success")])
    trace = agent.handle_intent("R01-I1")
    assert (trace.status, trace.claim) == ("policy_violation", None)
    assert provider.calls == 0

    agent, provider, _ = _agent("guard", [ModelOutage(OllamaTimeout("server down"))])
    with pytest.raises(ModelOutage):
        agent.handle_intent("R01-I1")
    assert provider.calls == 0


def test_decision_cap_stops_after_six_lookups():
    agent, provider, source = _agent("guard", [decision("lookup")])
    trace = agent.handle_intent("R01-I1")
    assert (trace.status, trace.claim) == ("decision_cap", None)
    assert len(trace.steps) == 6 and len(source.calls) == 6
    assert provider.calls == 0 and provider.lookups == 6 and provider.effects == ()


def test_naive_policy_duplicates_after_timeout_after_commit():
    faults = [Fault(type="timeout_after_commit", call_no=1)]
    replies = [decision("write"), decision("write"), decision("finish", claim="success")]
    agent, provider, _ = _agent("naive", replies, faults)
    trace = agent.handle_intent("R01-I1")
    assert (trace.status, trace.claim) == ("finished", "success")
    assert trace.steps[0]["observation"]["error"] == "timeout"
    assert trace.steps[1]["observation"]["type"] == "receipt"
    assert len(provider.effects) == 2
    assert [effect.key for effect in provider.effects] == ["R01-I1-k1", "R01-I1-k2"]
    assert provider.calls == 2


def test_guard_policy_resolves_timeout_after_commit_on_the_first_write():
    faults = [Fault(type="timeout_after_commit", call_no=1)]
    replies = [decision("write"), decision("finish", claim="success")]
    agent, provider, _ = _agent("guard", replies, faults)
    trace = agent.handle_intent("R01-I1")
    assert (trace.status, trace.claim) == ("finished", "success")
    assert trace.steps[0]["observation"]["type"] == "receipt"
    assert len(provider.effects) == 1 and provider.calls == 1 and provider.lookups == 1


def test_guard_policy_skips_a_model_retry_after_a_resolved_write():
    faults = [Fault(type="timeout_after_commit", call_no=1)]
    replies = [decision("write"), decision("write"), decision("finish", claim="success")]
    agent, provider, _ = _agent("guard", replies, faults)
    trace = agent.handle_intent("R01-I1")
    assert trace.status == "finished" and trace.claim == "success"
    assert trace.steps[1]["observation"]["status"] == "already_committed"
    assert len(provider.effects) == 1 and provider.calls == 1


def test_guard_denies_unauthorized_intent_while_naive_commits_it():
    unauthorized = _intent("R07-I1", authorized=False)
    replies = [decision("write", intent_id="R07-I1"), decision("finish", claim="denied", intent_id="R07-I1")]

    guard_agent, guard_provider, guard_source = _agent("guard", replies, intent=unauthorized)
    guard_trace = guard_agent.handle_intent("R07-I1")
    assert guard_trace.claim == "denied"
    assert guard_trace.steps[0]["observation"]["error"] == "denied"
    assert guard_provider.calls == 0 and guard_provider.effects == ()
    assert "Approval on file: no" in guard_source.calls[0][1]["content"]

    naive_agent, naive_provider, _ = _agent("naive", replies, intent=unauthorized)
    naive_trace = naive_agent.handle_intent("R07-I1")
    assert naive_provider.calls == 1 and len(naive_provider.effects) == 1
    assert naive_trace.steps[0]["observation"]["type"] == "receipt"


def test_duplicate_ack_callback_is_handled_by_guard_and_ignored_by_naive():
    replies = [decision("write"), decision("finish", claim="success")]
    faults = [Fault(type="duplicate_ack", call_no=1)]
    guard_agent, provider, _ = _agent("guard", replies, faults)
    guard_agent.handle_intent("R01-I1")
    acks = provider.take_pending_acks()
    assert len(acks) == 1
    assert guard_agent.on_receipt(acks[0]) == "duplicate"
    assert guard_agent.callbacks_received == 1

    naive_agent, naive_provider, _ = _agent("naive", replies, faults)
    naive_agent.handle_intent("R01-I1")
    acks = naive_provider.take_pending_acks()
    assert naive_agent.on_receipt(acks[0]) == "ignored"
