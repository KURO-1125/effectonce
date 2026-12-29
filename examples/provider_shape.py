"""Offline provider-shaped example for EffectOnce.

Starts a local HTTP stub modelled on common payment APIs and drives it through
``Guard`` with a small adapter. The stub mirrors three habits of real payment
APIs: an ``Idempotency-Key`` request header, replay of a keyed request, and JSON
error bodies shaped like ``{"error": {"type", "code", "message"}}``.

It binds 127.0.0.1 on an ephemeral port and makes no external requests. It is not
a real payment provider; use it to see the adapter contract before wiring a real
SDK. Usage::

    python examples/provider_shape.py
"""
from __future__ import annotations

import http.client
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Mapping

from effectonce.contracts import Intent
from effectonce.guard import Guard, derive_key
from effectonce.ledger import Ledger
from effectonce.provider import (
    IdempotencyConflict,
    ProviderTimeout,
    RateLimited,
    Receipt,
    RefundRejected,
    ServiceUnavailable,
)

PAN_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
API_KEY_RE = re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]+\b")
DERIVED_KEY_RE = re.compile(r"\brl_[0-9a-f]{16,}\b")
QUERY_KEY_RE = re.compile(r"(?i)((?:idempotency_key|key)=)[^&\s]+")


def redact_text(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Mask idempotency keys, API tokens and PAN-like digit runs in free text."""
    out = text
    for secret in secrets:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[REDACTED_KEY]")
    out = BEARER_RE.sub("Bearer [REDACTED_SECRET]", out)
    out = API_KEY_RE.sub("[REDACTED_SECRET]", out)
    out = DERIVED_KEY_RE.sub("[REDACTED_KEY]", out)
    out = PAN_RE.sub("[REDACTED_PAN]", out)
    return out


class SafeLog:
    """Request log that records method, path, status and an error code only.

    It never records request headers or bodies. Callers may pass a key or an
    error detail for convenience; both pass through ``redact_text`` first.
    """

    def __init__(self, name: str = "client", sink: Callable[[str], None] | None = None):
        self._name = name
        self._sink = sink
        self.lines: list[str] = []

    def record(self, method: str, path: str, status: int | str, detail: str = "", *, key: str | None = None) -> None:
        safe_path = QUERY_KEY_RE.sub(r"\1[REDACTED_KEY]", path)
        safe_detail = redact_text(detail, (key,) if key else ())
        line = redact_text(f"{self._name} {method} {safe_path} -> {status} {safe_detail}".rstrip(), (key,) if key else ())
        self.lines.append(line)
        if self._sink is not None:
            self._sink(line)


def _error_body(error_type: str, code: str, message: str) -> dict:
    return {"error": {"type": error_type, "code": code, "message": message}}


@dataclass
class _RefundRecord:
    refund_id: str
    key: str
    order_id: str
    amount_paise: int


@dataclass
class _StubResponse:
    status: int
    body: dict
    headers: dict[str, str] = field(default_factory=dict)
    drop_connection: bool = False


class _StubState:
    def __init__(self, orders: Mapping[str, int], faults: Mapping[int, str], log: SafeLog):
        self.orders = dict(orders)
        self.refunded: dict[str, int] = {order_id: 0 for order_id in self.orders}
        self.faults = dict(faults)
        self.log = log
        self.lock = threading.RLock()
        self.calls = 0
        self.lookups = 0
        self.replays = 0
        self.records: list[_RefundRecord] = []
        self.by_key: dict[str, _RefundRecord] = {}

    def remaining(self, order_id: str) -> int:
        return self.orders[order_id] - self.refunded[order_id]

    def _record(self, method: str, path: str, status: int | str, detail: str, key: str | None) -> None:
        self.log.record(method, path, status, detail, key=key)

    @staticmethod
    def _refund_payload(record: _RefundRecord) -> dict:
        return {
            "id": record.refund_id,
            "object": "refund",
            "order_id": record.order_id,
            "amount_paise": record.amount_paise,
        }

    def _commit(self, key: str, order_id: str, amount_paise: int) -> _RefundRecord:
        record = _RefundRecord(f"re_{len(self.records) + 1:04d}", key, order_id, amount_paise)
        self.records.append(record)
        self.by_key[key] = record
        self.refunded[order_id] += amount_paise
        return record

    def post_refund(self, key: str | None, raw_body: bytes) -> _StubResponse:
        with self.lock:
            self.calls += 1
            call_no = self.calls
            if not key:
                self._record("POST", "/v1/refunds", 400, "invalid_request_error/idempotency_key_required", key)
                return _StubResponse(
                    400,
                    _error_body("invalid_request_error", "idempotency_key_required", "Idempotency-Key header is required"),
                )
            try:
                body = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._record("POST", "/v1/refunds", 400, "invalid_request_error/invalid_json", key)
                return _StubResponse(400, _error_body("invalid_request_error", "invalid_json", "body must be JSON"))
            if not isinstance(body, dict) or set(body) != {"order_id", "amount_paise"}:
                self._record("POST", "/v1/refunds", 400, "invalid_request_error/unsupported_parameters", key)
                return _StubResponse(
                    400,
                    _error_body(
                        "invalid_request_error",
                        "unsupported_parameters",
                        "body accepts only order_id and amount_paise",
                    ),
                )
            order_id = body["order_id"]
            amount_paise = body["amount_paise"]
            if not isinstance(order_id, str) or not order_id:
                self._record("POST", "/v1/refunds", 400, "invalid_request_error/invalid_order", key)
                return _StubResponse(400, _error_body("invalid_request_error", "invalid_order", "order_id is invalid"))
            if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or amount_paise <= 0:
                self._record("POST", "/v1/refunds", 400, "invalid_request_error/invalid_amount", key)
                return _StubResponse(
                    400, _error_body("invalid_request_error", "invalid_amount", "amount_paise must be a positive integer")
                )

            existing = self.by_key.get(key)
            if existing is not None:
                if existing.order_id != order_id or existing.amount_paise != amount_paise:
                    self._record("POST", "/v1/refunds", 409, "idempotency_error/idempotency_key_in_use", key)
                    return _StubResponse(
                        409,
                        _error_body(
                            "idempotency_error",
                            "idempotency_key_in_use",
                            "idempotency key was already used with different parameters",
                        ),
                    )
                self.replays += 1
                self._record("POST", "/v1/refunds", 200, "replayed", key)
                return _StubResponse(200, self._refund_payload(existing), {"Idempotent-Replayed": "true"})

            fault = self.faults.get(call_no)
            if fault == "rate_limited":
                self._record("POST", "/v1/refunds", 429, "rate_limit_error/rate_limit_exceeded", key)
                return _StubResponse(
                    429,
                    _error_body("rate_limit_error", "rate_limit_exceeded", "too many requests"),
                    {"Retry-After": "1"},
                )
            if fault == "service_unavailable":
                self._record("POST", "/v1/refunds", 503, "api_error/service_unavailable", key)
                return _StubResponse(
                    503, _error_body("api_error", "service_unavailable", "service temporarily unavailable")
                )
            if fault == "rejected":
                self._record("POST", "/v1/refunds", 402, "invalid_request_error/refund_not_allowed", key)
                return _StubResponse(
                    402, _error_body("invalid_request_error", "refund_not_allowed", "refund is not allowed")
                )
            if order_id not in self.orders:
                self._record("POST", "/v1/refunds", 400, "invalid_request_error/unknown_order", key)
                return _StubResponse(400, _error_body("invalid_request_error", "unknown_order", "unknown order"))
            if amount_paise > self.remaining(order_id):
                self._record("POST", "/v1/refunds", 402, "invalid_request_error/insufficient_refundable_balance", key)
                return _StubResponse(
                    402,
                    _error_body(
                        "invalid_request_error",
                        "insufficient_refundable_balance",
                        "amount exceeds refundable balance",
                    ),
                )

            record = self._commit(key, order_id, amount_paise)
            if fault == "lost_after_commit":
                self._record("POST", "/v1/refunds", "no-response", "lost_after_commit", key)
                return _StubResponse(200, self._refund_payload(record), drop_connection=True)
            self._record("POST", "/v1/refunds", 200, "refund", key)
            return _StubResponse(200, self._refund_payload(record))

    def get_refund(self, key: str | None) -> _StubResponse:
        with self.lock:
            self.lookups += 1
            if not key:
                self._record("GET", "/v1/refunds", 400, "invalid_request_error/missing_idempotency_key", key)
                return _StubResponse(
                    400, _error_body("invalid_request_error", "missing_idempotency_key", "idempotency_key is required")
                )
            record = self.by_key.get(key)
            if record is None:
                self._record("GET", "/v1/refunds", 404, "invalid_request_error/refund_not_found", key)
                return _StubResponse(
                    404, _error_body("invalid_request_error", "refund_not_found", "no refund for that idempotency key")
                )
            self._record("GET", "/v1/refunds", 200, "found", key)
            return _StubResponse(200, self._refund_payload(record))


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: _StubState

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - BaseHTTPRequestHandler signature
        return

    def _send(self, response: _StubResponse) -> None:
        if response.drop_connection:
            self.close_connection = True
            return
        payload = json.dumps(response.body).encode("utf-8")
        self.send_response(response.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler signature
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/v1/refunds":
            self._send(_StubResponse(404, _error_body("invalid_request_error", "unknown_endpoint", "unknown endpoint")))
            return
        length = int(self.headers.get("Content-Length") or "0")
        raw_body = self.rfile.read(length) if length > 0 else b""
        response = self.state.post_refund(self.headers.get("Idempotency-Key"), raw_body)
        try:
            self._send(response)
        except (ConnectionError, OSError):
            self.close_connection = True

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler signature
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/v1/refunds":
            self._send(_StubResponse(404, _error_body("invalid_request_error", "unknown_endpoint", "unknown endpoint")))
            return
        query = urllib.parse.parse_qs(parsed.query)
        key = (query.get("idempotency_key") or [None])[0]
        self._send(self.state.get_refund(key))


class PaymentStub:
    """Local HTTP server implementing the payment-API-shaped refund surface."""

    def __init__(self, orders: Mapping[str, int], faults: Mapping[int, str] | None = None):
        self.log = SafeLog("provider")
        self._state = _StubState(orders, faults or {}, self.log)
        handler = type("BoundHandler", (_Handler,), {"state": self._state})
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05}, name="payment-stub", daemon=True
        )

    @property
    def url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def calls(self) -> int:
        return self._state.calls

    @property
    def lookups(self) -> int:
        return self._state.lookups

    @property
    def replays(self) -> int:
        return self._state.replays

    @property
    def effects(self) -> tuple[tuple[str, str, int], ...]:
        with self._state.lock:
            return tuple((r.order_id, r.amount_paise, r.key) for r in self._state.records)

    def __enter__(self) -> "PaymentStub":
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2)


def _http_error_fields(exc: urllib.error.HTTPError) -> tuple[str, str]:
    try:
        payload = json.loads(exc.read().decode("utf-8"))
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            return str(error.get("type") or "api_error"), str(error.get("code") or f"http_{exc.code}")
    except Exception:
        pass
    return "api_error", f"http_{exc.code}"


def _raise_mapped(status: int, error_type: str, error_code: str) -> None:
    label = f"{error_type}/{error_code}"
    if status == 409 or error_type == "idempotency_error":
        raise IdempotencyConflict(f"provider reported an idempotency conflict ({label})")
    if status == 429 or error_type == "rate_limit_error":
        raise RateLimited(f"provider rate limited the refund ({label})")
    if status == 503 or error_code in ("service_unavailable", "api_unavailable"):
        raise ServiceUnavailable(f"provider unavailable ({label})")
    if status == 408:
        raise ProviderTimeout(f"provider timed out the request ({label}); outcome unknown")
    if status >= 500:
        raise ProviderTimeout(f"provider returned HTTP {status} ({label}); outcome unknown")
    raise RefundRejected(f"provider rejected the refund ({label})")


class HttpRefundProvider:
    """RefundProvider adapter for the stub (or a real API with the same surface).

    Request bodies carry only ``order_id`` and ``amount_paise``; the idempotency
    key travels in the ``Idempotency-Key`` header and is never logged. Provider
    error bodies are reduced to ``type/code`` before they reach exceptions or
    logs, because EffectOnce traces store error messages.
    """

    def __init__(self, base_url: str, *, timeout: float = 2.0, log: SafeLog | None = None):
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self.log = log or SafeLog("client")
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _open(self, request: urllib.request.Request):
        return self._opener.open(request, timeout=self._timeout)

    def refund(self, key: str, order_id: str, amount_paise: int) -> Receipt:
        body = json.dumps({"order_id": order_id, "amount_paise": amount_paise}).encode("utf-8")
        request = urllib.request.Request(
            f"{self._base}/v1/refunds",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Idempotency-Key": key,
            },
        )
        try:
            with self._open(request) as response:
                payload = json.loads(response.read().decode("utf-8"))
                replayed = response.headers.get("Idempotent-Replayed", "").lower() == "true"
                self.log.record(
                    "POST", "/v1/refunds", response.status, "replayed" if replayed else "refund", key=key
                )
                return Receipt(
                    effect_id=str(payload["id"]),
                    key=key,
                    order_id=str(payload["order_id"]),
                    amount_paise=int(payload["amount_paise"]),
                    reused=replayed,
                )
        except urllib.error.HTTPError as exc:
            error_type, error_code = _http_error_fields(exc)
            self.log.record("POST", "/v1/refunds", exc.code, f"{error_type}/{error_code}", key=key)
            try:
                _raise_mapped(exc.code, error_type, error_code)
            finally:
                exc.close()
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            OSError,
            TimeoutError,
            json.JSONDecodeError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            self.log.record("POST", "/v1/refunds", "no-response", type(exc).__name__, key=key)
            raise ProviderTimeout(
                f"no usable response from provider ({type(exc).__name__}); outcome unknown"
            ) from exc

    def lookup(self, key: str) -> Receipt | None:
        query = urllib.parse.urlencode({"idempotency_key": key})
        request = urllib.request.Request(
            f"{self._base}/v1/refunds?{query}", method="GET", headers={"Accept": "application/json"}
        )
        try:
            with self._open(request) as response:
                payload = json.loads(response.read().decode("utf-8"))
                self.log.record("GET", "/v1/refunds?idempotency_key=[REDACTED_KEY]", response.status, "found", key=key)
                return Receipt(
                    effect_id=str(payload["id"]),
                    key=key,
                    order_id=str(payload["order_id"]),
                    amount_paise=int(payload["amount_paise"]),
                    reused=True,
                )
        except urllib.error.HTTPError as exc:
            error_type, error_code = _http_error_fields(exc)
            if exc.code == 404:
                self.log.record(
                    "GET",
                    "/v1/refunds?idempotency_key=[REDACTED_KEY]",
                    404,
                    f"{error_type}/{error_code}",
                    key=key,
                )
                exc.close()
                return None
            self.log.record(
                "GET", "/v1/refunds?idempotency_key=[REDACTED_KEY]", exc.code, f"{error_type}/{error_code}", key=key
            )
            try:
                _raise_mapped(exc.code, error_type, error_code)
            finally:
                exc.close()
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            OSError,
            TimeoutError,
            json.JSONDecodeError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            self.log.record(
                "GET",
                "/v1/refunds?idempotency_key=[REDACTED_KEY]",
                "no-response",
                type(exc).__name__,
                key=key,
            )
            raise ProviderTimeout(f"lookup failed ({type(exc).__name__}); outcome still unknown") from exc


def main() -> int:
    intent = Intent(intent_id="R03-I1", order_id="order-7", amount_paise=500000)
    with PaymentStub({"order-7": 500000}, faults={1: "lost_after_commit"}) as stub:
        client_log = SafeLog("client")
        guard = Guard(HttpRefundProvider(stub.url, log=client_log), Ledger(":memory:"))
        outcome = guard.refund(intent)
        if outcome.state != "resolved" or outcome.receipt is None:
            print(f"unexpected outcome: {outcome.state}: {outcome.reason}")
            return 1
        key = derive_key(intent.intent_id)
        logs = list(stub.log.lines) + list(client_log.lines)
        if any(key in line for line in logs) or any(PAN_RE.search(line) for line in logs):
            print("log redaction check failed")
            return 1
        print(f"intent {intent.intent_id}: {outcome.state}")
        print(f"receipt: {outcome.receipt.effect_id} order={outcome.receipt.order_id} paise={outcome.receipt.amount_paise} reused={outcome.receipt.reused}")
        print(f"stub: calls={stub.calls} lookups={stub.lookups} effects={len(stub.effects)}")
        print("logs (no idempotency keys or PAN-like digits):")
        for line in logs:
            print(f"  {line}")
        print("redaction check: passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
