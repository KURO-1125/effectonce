# Provider-shaped example: adapt an SDK without leaking secrets

[`examples/provider_shape.py`](../examples/provider_shape.py) is an offline example that
puts an HTTP payment-API stub behind `Guard` through a small adapter. It answers one
question before you point EffectOnce at a real SDK: what does a provider need to look like,
and where do keys and card data have to stay?

It is a teaching stub, not a payment provider and not affiliated with any payment company.

## Run it offline

From the repository root, in an environment where `effectonce` is installed (editable or
from the wheel):

```powershell
.venv\Scripts\python examples\provider_shape.py
```

No API key, network service or model is used. The stub binds `127.0.0.1` on an ephemeral
port and the adapter disables HTTP proxies, so the example makes no outbound requests. It
sends one refund, loses the response after the provider commits, and lets `Guard` recover
by reading back with the same key. Expected output (exit code 0):

```text
intent R03-I1: resolved
receipt: re_0001 order=order-7 paise=500000 reused=True
stub: calls=1 lookups=1 effects=1
logs (no idempotency keys or PAN-like digits):
  provider POST /v1/refunds -> no-response lost_after_commit
  provider GET /v1/refunds -> 200 found
  client POST /v1/refunds -> no-response RemoteDisconnected
  client GET /v1/refunds?idempotency_key=[REDACTED_KEY] -> 200 found
redaction check: passed
```

The one committed write, the one read-back and the redacted log lines are the proof for
session 5.3. `tests/test_provider_example.py` pins that output plus the wire behavior below.

## What the stub mimics

The stub follows the habits common to real payment APIs: an idempotency header on writes,
replay of a repeated key, lookup of a keyed result, and JSON error envelopes.

| Surface | Behavior |
|---|---|
| `POST /v1/refunds` | Requires `Idempotency-Key`; body is exactly `{"order_id": ..., "amount_paise": ...}` (integer paise, no extra fields such as card data) |
| `GET /v1/refunds?idempotency_key=...` | Returns the stored receipt or `404` `refund_not_found` |
| Same key + same body | `200` with the stored receipt and header `Idempotent-Replayed: true`; no second effect |
| Same key + different body | `409` with `{"error": {"type": "idempotency_error", "code": "idempotency_key_in_use", ...}}` |
| Missing/invalid request | `400` `invalid_request_error` (`idempotency_key_required`, `unsupported_parameters`, ...) |
| Business rejection | `402` `invalid_request_error` (`refund_not_allowed`, `insufficient_refundable_balance`) |
| Fault injection on a chosen call | `rate_limited` → `429 rate_limit_error/rate_limit_exceeded` with `Retry-After`; `service_unavailable` → `503 api_error/service_unavailable`; `rejected` → `402`; `lost_after_commit` commits and closes the connection without a response |

Error bodies always use `{"error": {"type", "code", "message"}}`. The adapter never puts
the raw provider `message`, headers or body into an exception; EffectOnce traces record
error messages, so only `type/code` is propagated.

## How the adapter maps to EffectOnce

`HttpRefundProvider` implements `RefundProvider.refund(key, order_id, amount_paise)` and
`lookup(key)` using only the standard library.

| Provider result | EffectOnce exception / return |
|---|---|
| `200` refund (with or without `Idempotent-Replayed: true`) | `Receipt(..., reused=<replayed>)` |
| `409` or `error.type == "idempotency_error"` | `IdempotencyConflict` (definite failure) |
| `429` or `error.type == "rate_limit_error"` | `RateLimited` (definite non-commit; same-key retry is safe) |
| `503` or `error.code == "service_unavailable"` | `ServiceUnavailable` (definite non-commit) |
| Other `5xx` or `408` | `ProviderTimeout` (ambiguous: outcome unknown) |
| Other `4xx` on write | `RefundRejected` (definite failure) |
| Connection refused/reset, timeout, malformed success body | `ProviderTimeout` (ambiguous) |
| `GET` lookup `404` | `None`; any other lookup error maps as above |

The adapter passes the `key` argument unchanged as the `Idempotency-Key` header. It never
mints a key; `Guard` already derived one from the intent ID and wrote it to the ledger
before calling the provider.

## Adapting a real payment SDK

Install the provider SDK in your application, not in EffectOnce. Wrap it in an adapter
shaped like `HttpRefundProvider`:

1. **Keep credentials out of code and arguments.** Read `PAYMENT_API_KEY` from the
   environment or your secret manager, configure the SDK client once, and never put the key
   in an `Intent`, ledger row, trace or log. `Guard.refund(intent)` only needs business
   arguments (`intent_id`, `order_id`, `amount_paise`).
2. **Pass `key` straight to the SDK's idempotency header.** Do not let the SDK or adapter
   generate a fresh key per attempt. Same business intent must reuse the same key.
3. **Implement `lookup` with the provider's authoritative read path.** Some APIs retrieve
   by your idempotency key or let you search by metadata; others need you to persist the
   provider refund ID after the first response. Return `None` only on a definite not-found.
   A timeout, reset or `5xx` during lookup is still ambiguous: raise `ProviderTimeout`.
   Note that `Guard.refund` currently calls `lookup` without catching transport errors, so
   a failing lookup propagates out of the call; either make lookup reliable with bounded
   retries inside the adapter, or catch around `Guard.refund` and leave the ledger row
   ambiguous for a later attempt. Never turn a failed lookup into `None` as a shortcut.
4. **Map status codes and SDK exception classes explicitly.** Ambiguous errors (timeout,
   connection reset, unknown `5xx`) must become `ProviderTimeout`; only definite
   non-commits become `RateLimited`, `ServiceUnavailable` or `RefundRejected`. A batch API
   that reports partial failure after committing some items should raise
   `PartialBatchError`. Raise `IdempotencyConflict` on key reuse with changed arguments.
5. **Keep trace-observable messages sanitized.** Traces store the error type and message
   string (`{"error": kind, "type": ..., "message": str(exc)}`). Build messages from status
   and error code only; do not echo raw provider bodies, headers or SDK exceptions that may
   contain keys or card data.
6. **Send only refund business fields.** Refund tools need order and amount; card PANs,
   CVV and raw payment credentials should not be model arguments or trace fields. If your
   provider needs a payment-method token, resolve it inside your backend from the order
   record and log only its type.
7. **Check idempotency retention and timeouts.** A provider key window shorter than your
   retry horizon can allow a retry with the same key to commit twice. Confirm the SDK
   timeout is shorter than the guard's recovery patience, keep `max_calls` small, and use
   the durable SQLite ledger in production so a crash between commit and response still
   has the key written ahead of the call.
8. **Log through a redacting logger like `SafeLog`.** Prefer logging method, path, status
   and error code only. Never log request headers (`Idempotency-Key`, `Authorization`) or
   request/response bodies. Use `redact_text` as a second line of defense for keys,
   bearer/API tokens and PAN-like 13–19 digit runs.

Pseudo-code outline for an SDK adapter:

```python
class SdkRefundProvider:
    def __init__(self, client):          # client built from env credentials elsewhere
        self._client = client

    def refund(self, key, order_id, amount_paise):
        try:
            refund = self._client.refunds.create(
                order_id=order_id,
                amount_paise=amount_paise,
                idempotency_key=key,     # Guard's key, never a fresh one
            )
        except SdkConflict as exc:
            raise IdempotencyConflict("provider reported idempotency conflict") from exc
        except SdkRateLimited as exc:
            raise RateLimited("provider rate limited the refund") from exc
        except SdkUnavailable as exc:
            raise ServiceUnavailable("provider unavailable") from exc
        except SdkRejected as exc:
            raise RefundRejected("provider rejected the refund") from exc
        except SdkTimeout as exc:
            raise ProviderTimeout("provider outcome unknown") from exc
        return Receipt(str(refund.id), key, order_id, amount_paise, reused=bool(refund.replayed))

    def lookup(self, key):
        try:
            refund = self._client.refunds.search(idempotency_key=key)
        except SdkNotFound as exc:
            return None
        except SdkTimeout as exc:
            raise ProviderTimeout("lookup timed out; outcome still unknown") from exc
        if refund is None:
            return None
        return Receipt(str(refund.id), key, refund.order_id, refund.amount_paise, reused=True)
```

## Keeping secrets out of traces and logs

EffectOnce traces are local JSON (`.effectonce/` is git-ignored) containing intent IDs,
order IDs, amounts, derived keys (`rl_...`), observations, receipts, error type/message and
verdicts. They do not contain HTTP headers, request bodies or credentials by design. They
can still contain customer identifiers or sensitive text if you supply them, so:

- Do not put API keys, passwords, bearer tokens, PANs or CVVs in `intent_id`, `order_id`,
  `amount_paise` or exception messages. The trace schema has no field for them.
- Treat derived `rl_...` keys as sensitive capability tokens even though they are not API
  credentials; the example's `SafeLog` and `redact_text` mask them anyway.
- Never commit real traces or logs. Published artifacts under `benchmarks/published/` use
  synthetic orders and the in-process `FakeProvider`.
- The redactor is pattern-based defense in depth, not a guarantee: it masks explicit
  secrets you pass, `Bearer` tokens, `sk_`/`pk_`/`rk_` live/test tokens, `rl_...` keys and
  13–19 digit PAN-like runs (with optional spaces/hyphens). Arbitrary secret formats still
  require you not to log them in the first place.
- If a credential is ever written to a file or log, rotate it with the provider; masking
  after the fact is not remediation.

## Limits

- The stub implements two endpoints and in-memory state only; it has no auth, TLS,
  webhooks, retries, batch endpoints or partial-batch faults.
- Lookup by idempotency key is a simplified convenience. Real providers differ; adapt the
  lookup strategy to what your SDK supports.
- The example uses stdlib `urllib`, not a vendor SDK; tested only offline on the
  development laptop.
- `Guard` assumes a reliable `lookup`; see step 3 above before wiring a network lookup.
