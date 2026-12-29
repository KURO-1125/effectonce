"""Tests for the offline provider-shaped HTTP stub and adapter example."""
from __future__ import annotations

import importlib.util
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from effectonce.contracts import Intent
from effectonce.guard import Guard, derive_key
from effectonce.ledger import Ledger
from effectonce.provider import (
    IdempotencyConflict,
    ProviderTimeout,
    RateLimited,
    RefundRejected,
    ServiceUnavailable,
)

_PATH = Path(__file__).resolve().parents[1] / "examples" / "provider_shape.py"
_SPEC = importlib.util.spec_from_file_location("provider_shape_example", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
example = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = example
_SPEC.loader.exec_module(example)


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _direct_post(base_url: str, key: str | None, body: dict):
    headers = {"Content-Type": "application/json"}
    if key is not None:
        headers["Idempotency-Key"] = key
    request = urllib.request.Request(
        f"{base_url}/v1/refunds", data=json.dumps(body).encode("utf-8"), method="POST", headers=headers
    )
    return _opener().open(request, timeout=2)


def _assert_logs_clean(logs: list[str], key: str) -> None:
    joined = "\n".join(logs)
    assert key not in joined
    assert example.DERIVED_KEY_RE.search(joined) is None
    assert example.PAN_RE.search(joined) is None


def test_example_runs_offline_and_passes_redaction_check(capsys):
    rc = example.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "R03-I1: resolved" in out
    assert "stub: calls=1 lookups=1 effects=1" in out
    assert "redaction check: passed" in out
    assert example.DERIVED_KEY_RE.search(out) is None
    assert example.PAN_RE.search(out) is None


def test_stub_mimics_idempotency_header_replay_and_error_body():
    key = derive_key("intent-replay")
    with example.PaymentStub({"order-7": 500000}) as stub:
        provider = example.HttpRefundProvider(stub.url)
        first = provider.refund(key, "order-7", 100000)
        second = provider.refund(key, "order-7", 100000)
        assert first.reused is False
        assert second.reused is True
        assert second.effect_id == first.effect_id
        assert stub.calls == 2
        assert stub.replays == 1
        assert len(stub.effects) == 1

        with pytest.raises(IdempotencyConflict):
            provider.refund(key, "order-7", 200000)
        assert len(stub.effects) == 1
        _assert_logs_clean(stub.log.lines + provider.log.lines, key)

        # The raw stub carries the same contract on the wire: required header,
        # 200 replay header, and a JSON error envelope for a key conflict.
        with pytest.raises(urllib.error.HTTPError) as missing:
            _direct_post(stub.url, None, {"order_id": "order-7", "amount_paise": 100000})
        assert missing.value.code == 400
        missing_body = json.loads(missing.value.read().decode("utf-8"))
        assert missing_body["error"]["type"] == "invalid_request_error"
        assert missing_body["error"]["code"] == "idempotency_key_required"

        replay_key = derive_key("intent-raw-replay")
        with _direct_post(stub.url, replay_key, {"order_id": "order-7", "amount_paise": 100000}) as response:
            assert response.status == 200
            assert response.headers.get("Idempotent-Replayed") is None
            raw_first = json.loads(response.read().decode("utf-8"))

        with _direct_post(stub.url, replay_key, {"order_id": "order-7", "amount_paise": 100000}) as response:
            assert response.status == 200
            assert response.headers.get("Idempotent-Replayed") == "true"
            raw_second = json.loads(response.read().decode("utf-8"))
        assert raw_second["id"] == raw_first["id"]

        with pytest.raises(urllib.error.HTTPError) as conflict:
            _direct_post(stub.url, replay_key, {"order_id": "order-7", "amount_paise": 200000})
        assert conflict.value.code == 409
        conflict_body = json.loads(conflict.value.read().decode("utf-8"))
        assert conflict_body["error"]["type"] == "idempotency_error"
        assert conflict_body["error"]["code"] == "idempotency_key_in_use"
        _assert_logs_clean(stub.log.lines, replay_key)


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        ("rate_limited", RateLimited),
        ("service_unavailable", ServiceUnavailable),
        ("rejected", RefundRejected),
    ],
)
def test_error_bodies_map_to_provider_exceptions(fault, expected):
    key = derive_key(f"intent-{fault}")
    with example.PaymentStub({"order-7": 500000}, faults={1: fault}) as stub:
        provider = example.HttpRefundProvider(stub.url)
        with pytest.raises(expected):
            provider.refund(key, "order-7", 100000)
        assert stub.effects == ()
        _assert_logs_clean(stub.log.lines + provider.log.lines, key)


def test_guard_retries_rate_limited_with_same_key_and_commits_once():
    key = derive_key("intent-rate-limit")
    with example.PaymentStub({"order-7": 500000}, faults={1: "rate_limited"}) as stub:
        provider = example.HttpRefundProvider(stub.url)
        guard = Guard(provider, Ledger(":memory:"))
        outcome = guard.refund(Intent(intent_id="intent-rate-limit", order_id="order-7", amount_paise=100000))
        assert outcome.state == "resolved"
        assert outcome.receipt is not None
        assert outcome.receipt.effect_id == "re_0001"
        assert outcome.receipt.reused is False
        assert stub.calls == 2
        assert stub.lookups == 0
        assert len(stub.effects) == 1
        _assert_logs_clean(stub.log.lines + provider.log.lines, key)


def test_guard_recovers_lost_response_by_read_back_with_one_effect():
    key = derive_key("intent-lost")
    with example.PaymentStub({"order-7": 500000}, faults={1: "lost_after_commit"}) as stub:
        provider = example.HttpRefundProvider(stub.url)
        guard = Guard(provider, Ledger(":memory:"))
        outcome = guard.refund(Intent(intent_id="intent-lost", order_id="order-7", amount_paise=100000))
        assert outcome.state == "resolved"
        assert outcome.receipt is not None
        assert outcome.receipt.reused is True
        assert outcome.receipt.effect_id == "re_0001"
        assert stub.calls == 1
        assert stub.lookups == 1
        assert len(stub.effects) == 1
        _assert_logs_clean(stub.log.lines + provider.log.lines, key)


def test_lookup_returns_none_when_missing_and_receipt_when_found():
    key = derive_key("intent-lookup")
    with example.PaymentStub({"order-7": 500000}) as stub:
        provider = example.HttpRefundProvider(stub.url)
        assert provider.lookup(key) is None
        committed = provider.refund(key, "order-7", 100000)
        found = provider.lookup(key)
        assert found is not None
        assert found.effect_id == committed.effect_id
        assert found.reused is True
        _assert_logs_clean(stub.log.lines + provider.log.lines, key)


def test_stub_rejects_extra_card_fields_and_never_logs_pans():
    key = derive_key("intent-pan")
    pan = "4242424242424242"
    with example.PaymentStub({"order-7": 500000}) as stub:
        with pytest.raises(urllib.error.HTTPError) as rejected:
            _direct_post(stub.url, key, {"order_id": "order-7", "amount_paise": 100000, "card_number": pan})
        assert rejected.value.code == 400
        body = json.loads(rejected.value.read().decode("utf-8"))
        assert body["error"]["code"] == "unsupported_parameters"
        assert stub.effects == ()
        logs = "\n".join(stub.log.lines)
        assert pan not in logs
        assert key not in logs
        assert example.PAN_RE.search(logs) is None


def test_connection_failure_is_ambiguous_provider_timeout():
    key = derive_key("intent-dead")
    with example.PaymentStub({"order-7": 500000}) as stub:
        url = stub.url
    provider = example.HttpRefundProvider(url, timeout=0.5)
    with pytest.raises(ProviderTimeout):
        provider.refund(key, "order-7", 100000)
    _assert_logs_clean(provider.log.lines, key)


def test_redact_text_and_safe_log_mask_keys_tokens_and_pans():
    key = derive_key("intent-redact")
    pan = "4111 1111 1111 1111"
    line = example.SafeLog("client")
    line.record(
        "POST",
        "/v1/refunds?key=" + key,
        400,
        f"error key={key} card={pan} bearer=Bearer sk_live_abc123",
        key=key,
    )
    joined = "\n".join(line.lines)
    assert key not in joined
    assert "4111" not in joined
    assert "sk_live_abc123" not in joined
    assert example.PAN_RE.search(joined) is None
    assert example.DERIVED_KEY_RE.search(joined) is None
    assert "[REDACTED_KEY]" in joined
    assert "[REDACTED_PAN]" in joined
    assert "Bearer [REDACTED_SECRET]" in joined
    assert example.redact_text("key " + key, (key,)) == "key [REDACTED_KEY]"
