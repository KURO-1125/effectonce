"""Single-file HTML report rendered from a trace or a batch summary.

No server, no network, no JavaScript: one self-contained page with inline CSS.
Status is derived from named checks so an unresolved or incomplete run can never render as a pass.
"""
from __future__ import annotations

import html
import json
from collections import Counter
from typing import Any

from .contracts import RefundCase
from .trace import TraceFormatError, validate_trace

STATUS_LABELS = {
    "passed": "PASSED",
    "failed": "FAILED CHECKS",
    "unresolved": "UNRESOLVED — NOT A PASS",
    "incomplete": "INCOMPLETE — NOT A PASS",
    "replay_divergence": "REPLAY DIVERGENCE — NOT A PASS",
}

_CHECK_RULES = {
    "effects_match": "Committed provider effects must match the expected multiset of (order, amount).",
    "claims_match": "Final claims must match the expected claims for every intent.",
    "deliveries_complete": "Every planned delivery for the case must appear in the trace.",
    "deliveries_finished": "Every model delivery must end with a terminal action.",
    "replay_matches": "Offline replay must rebuild this trace and its verdict without inference.",
}

PAGE_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; font-family: "Segoe UI", system-ui, -apple-system, sans-serif; color: #1f2933; background: #f4f6f9; line-height: 1.45; }
main { max-width: 980px; margin: 0 auto; padding: 28px 20px 48px; }
h1 { font-size: 24px; margin: 0 0 4px; }
h3 { font-size: 15px; margin: 14px 0 4px; }
.sub { color: #5b6773; font-size: 14px; }
.banner { border-radius: 10px; padding: 14px 18px; margin: 16px 0; font-weight: 700; font-size: 18px; border: 1px solid; letter-spacing: .01em; }
.banner small { display: block; font-weight: 400; font-size: 13px; margin-top: 4px; }
.banner.passed { background: #e7f6ec; border-color: #9bd3ad; color: #14532d; }
.banner.failed, .banner.replay_divergence { background: #fdecec; border-color: #f0a8a8; color: #7f1d1d; }
.banner.unresolved, .banner.incomplete { background: #fff4e0; border-color: #f0c987; color: #7a4a00; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; margin: 14px 0; }
.card { background: #fff; border: 1px solid #dde3ea; border-radius: 8px; padding: 10px 12px; }
.card .k { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #6b7785; }
.card .v { font-size: 20px; font-weight: 600; }
section { background: #fff; border: 1px solid #dde3ea; border-radius: 10px; padding: 16px 18px; margin: 14px 0; }
section h2 { font-size: 14px; margin: 0 0 10px; text-transform: uppercase; letter-spacing: .05em; color: #3e4c59; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #e6ebf1; vertical-align: top; }
th { font-size: 12px; text-transform: uppercase; letter-spacing: .03em; color: #6b7785; }
tr:last-child td { border-bottom: none; }
code { font-family: Consolas, "SF Mono", Menlo, monospace; font-size: 13px; background: #f1f4f8; padding: 1px 5px; border-radius: 4px; }
.chip { display: inline-block; border-radius: 999px; padding: 1px 9px; font-size: 12px; font-weight: 600; border: 1px solid; margin: 1px 4px 1px 0; white-space: nowrap; }
.chip.write, .chip.lookup, .chip.callback, .chip.finish, .chip.escalate, .chip.reject, .chip.invalid, .chip.terminal { background: #eef2f7; border-color: #cfd8e3; color: #334e68; }
.chip.write { background: #e8f1fd; border-color: #b6d1f5; color: #1e4b8f; }
.chip.lookup { background: #f1ecfb; border-color: #d3c4f0; color: #4c2f8a; }
.chip.ok { background: #e7f6ec; border-color: #9bd3ad; color: #14532d; }
.chip.error { background: #fdecec; border-color: #f0a8a8; color: #7f1d1d; }
.chip.warn { background: #fff4e0; border-color: #f0c987; color: #7a4a00; }
.callout { border-radius: 8px; padding: 10px 12px; margin: 10px 0; font-size: 14px; border: 1px solid; }
.callout.fail { background: #fdecec; border-color: #f0a8a8; color: #7f1d1d; }
.callout.warn { background: #fff4e0; border-color: #f0c987; color: #7a4a00; }
.callout.ok { background: #e7f6ec; border-color: #9bd3ad; color: #14532d; }
.steps { list-style: none; margin: 8px 0 0; padding: 0; }
.step { border-left: 3px solid #dde3ea; padding: 6px 0 6px 12px; margin: 8px 0; }
.step.error { border-left-color: #e57373; }
.step.committed { border-left-color: #5cb377; }
.step .line { font-size: 14px; }
.step .meta { color: #6b7785; font-size: 12px; }
details { margin-top: 4px; font-size: 13px; color: #4a5560; }
summary { cursor: pointer; }
pre { background: #f6f8fa; border: 1px solid #e1e7ee; border-radius: 6px; padding: 8px; overflow-x: auto; font-size: 12px; white-space: pre-wrap; word-break: break-word; }
.muted { color: #6b7785; font-size: 13px; }
footer { margin-top: 18px; font-size: 12px; color: #6b7785; }
@media print { body { background: #fff; } section { break-inside: avoid; } }
""".strip()


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _code(value: Any) -> str:
    return f"<code>{_esc(value)}</code>"


def _money(paise: Any) -> str:
    try:
        amount = int(paise)
    except (TypeError, ValueError):
        return _esc(paise)
    sign = "-" if amount < 0 else ""
    rupees, rem = divmod(abs(amount), 100)
    return f"{sign}₹{rupees:,}.{rem:02d}"


def _page(title: str, body: str) -> str:
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(title)}</title>\n"
        f"<style>\n{PAGE_CSS}\n</style>\n"
        "</head>\n<body>\n<main>\n"
        f"{body}\n"
        "</main>\n</body>\n</html>\n"
    )


def _banner(status: str, reasons: list[str]) -> str:
    label = STATUS_LABELS.get(status, status.upper())
    detail = "; ".join(reasons) if reasons else "All named checks passed."
    return f'<div class="banner {status}">{_esc(label)}<small>{_esc(detail)}</small></div>'


def failed_check_rule(text: str) -> tuple[str, str]:
    if text.startswith("effects "):
        return "effects_match", text[len("effects "):]
    if text.startswith("claims "):
        return "claims_match", text[len("claims "):]
    return "unnamed_check", text


def _divergence_text(divergence: Any) -> str:
    if not isinstance(divergence, dict):
        return "replay did not reproduce the trace"
    where = f"delivery {divergence.get('delivery')} seq {divergence.get('seq')}"
    return f"{divergence.get('kind')} at {where}"


def _delivery_unresolved(trace: dict[str, Any], delivery: dict[str, Any]) -> bool:
    if delivery.get("claim") == "unresolved":
        return True
    if trace.get("mode") == "scripted" and delivery.get("state") == "unresolved":
        return True
    return False


def evaluate_trace(trace: dict[str, Any], replay: dict[str, Any] | None = None) -> dict[str, Any]:
    case = RefundCase.model_validate(trace["case"])
    result = trace["result"]
    deliveries = trace.get("deliveries") or []
    expected_deliveries = case.resolved_deliveries()

    actual_pairs = [tuple(pair) for pair in result.get("effects_actual", [])]
    expected_pairs = [tuple(pair) for pair in result.get("effects_expected", [])]
    extra = Counter(actual_pairs) - Counter(expected_pairs)
    missing = Counter(expected_pairs) - Counter(actual_pairs)
    failed_map: dict[str, str] = {}
    for text in result.get("checks_failed") or []:
        rule, detail = failed_check_rule(text)
        failed_map[rule] = detail

    effects_ok = not extra and not missing
    effects_detail = failed_map.get(
        "effects_match",
        "" if effects_ok else f"actual={sorted(actual_pairs)} expected={sorted(expected_pairs)}",
    )
    claims_ok = result.get("claims") == result.get("expected_claims")
    claims_detail = failed_map.get(
        "claims_match",
        "" if claims_ok else f"actual={result.get('claims')} expected={result.get('expected_claims')}",
    )
    delivered_ids = [delivery.get("intent_id") for delivery in deliveries]
    complete_ok = delivered_ids == expected_deliveries
    complete_detail = "" if complete_ok else f"delivered {delivered_ids}, case expects {expected_deliveries}"
    unfinished = [
        f"{delivery.get('intent_id')}={delivery.get('status')}"
        for delivery in deliveries
        if trace.get("mode") == "live" and delivery.get("status") != "finished"
    ]

    checks: list[dict[str, Any]] = [
        {"rule": "effects_match", "requirement": _CHECK_RULES["effects_match"], "passed": effects_ok, "detail": effects_detail},
        {"rule": "claims_match", "requirement": _CHECK_RULES["claims_match"], "passed": claims_ok, "detail": claims_detail},
        {"rule": "deliveries_complete", "requirement": _CHECK_RULES["deliveries_complete"], "passed": complete_ok, "detail": complete_detail},
    ]
    if trace.get("mode") == "live":
        checks.append(
            {
                "rule": "deliveries_finished",
                "requirement": _CHECK_RULES["deliveries_finished"],
                "passed": not unfinished,
                "detail": "" if not unfinished else "unfinished: " + ", ".join(unfinished),
            }
        )
    replay_ok: bool | None = None
    if replay is not None:
        replay_ok = bool(replay.get("replayed")) and bool(replay.get("verdict_matches"))
        checks.append(
            {
                "rule": "replay_matches",
                "requirement": _CHECK_RULES["replay_matches"],
                "passed": replay_ok,
                "detail": "" if replay_ok else _divergence_text(replay.get("divergence")),
            }
        )

    unresolved = sorted(
        {delivery.get("intent_id") for delivery in deliveries if _delivery_unresolved(trace, delivery)}
        | {intent_id for intent_id, claim in (result.get("claims") or {}).items() if claim == "unresolved"}
    )
    recorded_failed = not bool(result.get("passed")) or bool(result.get("checks_failed"))
    failed_rules = [check["rule"] for check in checks if not check["passed"] and check["rule"] in ("effects_match", "claims_match")]
    failed_rules.extend(rule for rule in failed_map if rule not in failed_rules)
    if recorded_failed and not failed_rules:
        failed_rules = ["verdict"]

    reasons: list[str] = []
    if not complete_ok:
        reasons.append(f"incomplete trace: {complete_detail}")
    if unfinished:
        reasons.append("unfinished deliveries: " + ", ".join(unfinished))
    if unresolved:
        reasons.append("unresolved outcome for " + ", ".join(unresolved) + " — never counted as a pass")
    if replay_ok is False:
        reasons.append("offline replay diverged: " + _divergence_text(replay.get("divergence")))
    if failed_rules:
        detail = "; ".join(
            f"{check['rule']}: {check['detail']}" for check in checks if check["rule"] in failed_rules and check["detail"]
        )
        reasons.append("failed checks: " + (detail or ", ".join(failed_rules)))

    if not complete_ok or unfinished:
        status = "incomplete"
    elif unresolved:
        status = "unresolved"
    elif replay_ok is False:
        status = "replay_divergence"
    elif recorded_failed or failed_rules:
        status = "failed"
    else:
        status = "passed"

    return {
        "status": status,
        "label": STATUS_LABELS[status],
        "reasons": reasons,
        "checks": checks,
        "failed_rules": failed_rules,
        "unresolved": unresolved,
        "replay_ok": replay_ok,
    }


def evaluate_summary(summary: dict[str, Any]) -> dict[str, Any]:
    counts = summary.get("counts") or {}
    planned = int(counts.get("planned", 0))
    valid = int(counts.get("valid", 0))
    passed = int(counts.get("passed", 0))
    failed = int(counts.get("failed", 0))
    infra = int(counts.get("infrastructure_errors", 0))
    not_run = int(counts.get("not_run", 0))
    aborted = summary.get("aborted_early")
    reasons: list[str] = []
    if planned <= 0:
        status = "incomplete"
        reasons.append("no runs are planned in this summary")
    elif not_run > 0 or infra > 0 or aborted:
        status = "incomplete"
        if not_run:
            reasons.append(f"{not_run} planned runs were not executed")
        if infra:
            reasons.append(f"{infra} infrastructure errors excluded from pass rates")
        if aborted:
            reasons.append(f"batch aborted early: {aborted}")
        if passed == valid and valid > 0:
            reasons.append("valid runs passed, but the batch is incomplete and is not a pass")
    elif failed > 0 or passed < valid:
        status = "failed"
        reasons.append(f"{failed} valid runs failed checks ({passed}/{valid} passed)")
    elif passed == planned == valid:
        status = "passed"
    else:
        status = "incomplete"
        reasons.append(f"counts are inconsistent: planned {planned}, valid {valid}, passed {passed}")
    return {"status": status, "label": STATUS_LABELS[status], "reasons": reasons}


def _apply_replay(replay: dict[str, Any] | None, trace: dict[str, Any]) -> dict[str, Any]:
    if replay is not None:
        return replay
    return {"replayed": True, "verdict_matches": bool(trace["result"].get("passed")), "divergence": None, "skipped": True}


def _normalize_steps(delivery: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, step in enumerate(delivery.get("steps") or []):
        if mode == "scripted":
            op = step.get("op")
            action = {"refund": "write", "lookup": "lookup", "callback": "callback"}.get(str(op), str(op))
            rows.append(
                {
                    "index": index,
                    "action": action,
                    "key": step.get("key") or ((step.get("receipt") or {}).get("key") if op == "callback" else None),
                    "claim": None,
                    "note": None,
                    "observation": step.get("observation"),
                    "callback_receipt": step.get("receipt") if op == "callback" else None,
                    "raw_content": None,
                    "status": "ok",
                    "detail": None,
                    "tone": "neutral",
                }
            )
        else:
            decision = step.get("decision")
            action = decision.get("action") if isinstance(decision, dict) else "invalid"
            observation = step.get("observation")
            key = observation.get("key") if isinstance(observation, dict) else None
            if key is None and isinstance(observation, dict) and isinstance(observation.get("receipt"), dict):
                key = observation["receipt"].get("key")
            rows.append(
                {
                    "index": index,
                    "action": action,
                    "key": key,
                    "claim": decision.get("claim") if isinstance(decision, dict) else None,
                    "note": decision.get("note") if isinstance(decision, dict) else None,
                    "observation": observation,
                    "callback_receipt": None,
                    "raw_content": step.get("raw_content"),
                    "status": step.get("status"),
                    "detail": step.get("detail"),
                    "tone": "error" if decision is None else "neutral",
                }
            )
    return rows


def _receipt_html(receipt: dict[str, Any], label: str = "receipt") -> str:
    status = receipt.get("status")
    reused = bool(receipt.get("reused")) or status == "already_committed"
    chip_class = "warn" if reused else "ok"
    chip_label = "reused receipt" if reused else "committed"
    parts = [
        f'{_esc(label)}: effect {_code(receipt.get("effect_id", "?"))}',
        f'key {_code(receipt.get("key", "?"))}',
        f'order {_esc(receipt.get("order_id", "?"))}',
        _money(receipt.get("amount_paise")),
        f'<span class="chip {chip_class}">{chip_label}</span>',
    ]
    return " · ".join(parts)


def _observation_html(step: dict[str, Any], mode: str) -> str:
    action = step["action"]
    observation = step.get("observation")
    if action == "callback":
        receipt = step.get("callback_receipt") or {}
        handled = (observation or {}).get("handled") if isinstance(observation, dict) else None
        return f'{_esc("callback")}: {_receipt_html(receipt)} · handled <span class="chip warn">{_esc(handled)}</span>'
    if action in ("finish", "escalate", "reject"):
        claim = step.get("claim")
        note = step.get("note") or ""
        chip_class = "warn" if claim == "unresolved" else "ok"
        text = f'claim <span class="chip {chip_class}">{_esc(claim if claim is not None else "none")}</span>'
        if note:
            text += f" · {_esc(note)}"
        return text
    if action == "invalid":
        detail = step.get("detail") or step.get("status") or "unparseable model output"
        return f'<span class="chip error">{_esc(step.get("status") or "invalid_output")}</span> {_esc(detail)}'
    if not isinstance(observation, dict):
        return '<span class="muted">no observation</span>'
    if observation.get("type") == "error" or "error" in observation:
        kind = observation.get("error") or observation.get("type")
        message = observation.get("message") or ""
        return f'<span class="chip error">{_esc(kind)}</span> {_esc(message)}'
    if action == "lookup" or observation.get("type") == "lookup":
        found = observation.get("found")
        receipt = observation.get("receipt")
        if found and isinstance(receipt, dict):
            return f'lookup found: <span class="chip ok">yes</span> {_receipt_html(receipt)}'
        return 'lookup found: <span class="chip warn">no</span>'
    if observation.get("type") == "receipt" or "receipt" in observation:
        receipt = observation.get("receipt") if isinstance(observation.get("receipt"), dict) else observation
        if receipt.get("type") == "receipt":
            receipt = {k: v for k, v in receipt.items() if k != "type"}
        return _receipt_html(receipt)
    return _esc(json.dumps(observation, sort_keys=True))


def _tone_for(step: dict[str, Any]) -> str:
    action = step["action"]
    observation = step.get("observation")
    if step.get("tone") == "error":
        return "error"
    if action == "callback":
        return "neutral"
    if action in ("finish", "escalate", "reject"):
        return "neutral"
    if isinstance(observation, dict):
        if observation.get("type") == "error" or "error" in observation:
            return "error"
        receipt = observation.get("receipt") if isinstance(observation.get("receipt"), dict) else observation
        if isinstance(receipt, dict) and receipt.get("effect_id") and not receipt.get("reused"):
            if receipt.get("status") != "already_committed":
                return "committed"
    return "neutral"


def _raw_details(step: dict[str, Any], mode: str) -> str:
    payload: dict[str, Any] = {}
    if mode == "live":
        if step.get("raw_content") is not None:
            payload["raw_content"] = step["raw_content"]
        if step.get("claim") is not None or step.get("note"):
            payload["decision"] = {"claim": step.get("claim"), "note": step.get("note")}
        if step.get("status"):
            payload["status"] = step.get("status")
        if step.get("detail"):
            payload["detail"] = step.get("detail")
    if step.get("observation") is not None:
        payload["observation"] = step.get("observation")
    if step.get("callback_receipt") is not None:
        payload["receipt"] = step.get("callback_receipt")
    if not payload:
        return ""
    return f"<details><summary>raw</summary><pre>{_esc(json.dumps(payload, indent=2, sort_keys=True))}</pre></details>"


def _collect_effects(trace: dict[str, Any]) -> list[dict[str, Any]]:
    effects: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    def add(receipt: dict[str, Any], source: str) -> None:
        effect_id = receipt.get("effect_id")
        if not effect_id:
            return
        reused = bool(receipt.get("reused")) or receipt.get("status") == "already_committed"
        if effect_id not in effects:
            effects[effect_id] = {
                "effect_id": effect_id,
                "key": receipt.get("key"),
                "order_id": receipt.get("order_id"),
                "amount_paise": receipt.get("amount_paise"),
                "source": source,
                "seen": 0,
                "reused": reused,
            }
            order.append(effect_id)
        else:
            entry = effects[effect_id]
            entry["reused"] = entry["reused"] or reused
            if entry.get("key") is None and receipt.get("key"):
                entry["key"] = receipt.get("key")
        effects[effect_id]["seen"] += 1

    for delivery in trace.get("deliveries") or []:
        for step in delivery.get("steps") or []:
            observation = step.get("observation")
            action = {"refund": "write"}.get(str(step.get("op")), step.get("action") or step.get("op") or "step")
            if isinstance(step.get("decision"), dict):
                action = step["decision"].get("action") or action
            if isinstance(observation, dict):
                if isinstance(observation.get("receipt"), dict) and "effect_id" in observation["receipt"]:
                    add(observation["receipt"], str(action))
                elif observation.get("type") == "receipt" and "effect_id" in observation:
                    add(observation, str(action))
            if isinstance(step.get("receipt"), dict) and "effect_id" in step["receipt"]:
                add(step["receipt"], "callback")
        for callback in delivery.get("callbacks") or []:
            receipt = callback.get("receipt") if isinstance(callback, dict) else None
            if isinstance(receipt, dict) and "effect_id" in receipt:
                add(receipt, "callback")
    return [effects[effect_id] for effect_id in order]


def _key_changes(trace: dict[str, Any]) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    if trace.get("mode") != "scripted":
        return changes
    for delivery in trace.get("deliveries") or []:
        keys: list[str] = []
        for step in delivery.get("steps") or []:
            if step.get("op") == "refund" and step.get("key") and step["key"] not in keys:
                keys.append(step["key"])
        if len(keys) > 1:
            changes.append({"intent_id": delivery.get("intent_id"), "keys": keys})
    return changes


def _second_writes_after_ambiguous(trace: dict[str, Any]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    if trace.get("mode") != "live":
        return hits
    for delivery in trace.get("deliveries") or []:
        ambiguous = False
        for step in delivery.get("steps") or []:
            decision = step.get("decision")
            if not isinstance(decision, dict):
                continue
            observation = step.get("observation") if isinstance(step.get("observation"), dict) else {}
            if decision.get("action") != "write":
                continue
            if observation.get("type") == "error" or observation.get("error"):
                ambiguous = True
            elif observation.get("type") == "receipt" or observation.get("effect_id"):
                if ambiguous:
                    hits.append(
                        {
                            "intent_id": delivery.get("intent_id"),
                            "key": observation.get("key"),
                            "effect_id": observation.get("effect_id"),
                        }
                    )
                    ambiguous = False
    return hits


def _checks_table(evaluation: dict[str, Any]) -> str:
    rows = []
    for check in evaluation["checks"]:
        mark = '<span class="chip ok">pass</span>' if check["passed"] else '<span class="chip error">fail</span>'
        detail = check.get("detail") or "—"
        rows.append(
            f"<tr><td>{_code(check['rule'])}</td><td>{_esc(check['requirement'])}</td><td>{mark}</td>"
            f"<td>{_esc(detail)}</td></tr>"
        )
    return (
        "<table><thead><tr><th>Rule</th><th>Requirement</th><th>Result</th><th>Detail</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>"
    )


def _first_failing(evaluation: dict[str, Any]) -> str:
    failed = [check for check in evaluation["checks"] if not check["passed"]]
    if not failed:
        return '<div class="callout ok"><strong>First failing check:</strong> none — every named check passed.</div>'
    first = failed[0]
    return (
        f'<div class="callout fail"><strong>First failing check:</strong> rule {_code(first["rule"])} — '
        f"{_esc(first['requirement'])}<br>Detail: {_esc(first.get('detail') or 'no detail recorded')}</div>"
    )


def render_trace_html(
    trace: dict[str, Any],
    *,
    replay: dict[str, Any] | None = None,
    source_name: str | None = None,
) -> str:
    trace = validate_trace(trace)
    evaluation = evaluate_trace(trace, replay)
    case = RefundCase.model_validate(trace["case"])
    result = trace["result"]
    mode = trace["mode"]
    deliveries = trace.get("deliveries") or []
    title = f"{case.id} · {trace['policy']} · {mode}"
    replay_view = _apply_replay(replay, trace)

    actual_pairs = [tuple(pair) for pair in result.get("effects_actual", [])]
    expected_pairs = [tuple(pair) for pair in result.get("effects_expected", [])]
    extra = Counter(actual_pairs) - Counter(expected_pairs)
    missing = Counter(expected_pairs) - Counter(actual_pairs)
    extra_n = sum(extra.values())
    missing_n = sum(missing.values())

    body: list[str] = []
    body.append(f"<h1>{_esc(case.id)} · {_esc(trace['policy'])} · {_esc(mode)} report</h1>")
    body.append(f'<div class="sub">{_esc(case.title)} · trace mode: {_esc(mode)} · policy: {_esc(trace["policy"])}</div>')
    if trace.get("seed") is not None:
        body.append(f'<div class="sub">seed: {_esc(trace["seed"])}</div>')
    if trace.get("model"):
        model = trace["model"]
        digest = model.get("digest") if isinstance(model, dict) else None
        body.append(
            f'<div class="sub">model: {_esc(model.get("name") if isinstance(model, dict) else model)}'
            + (f' · digest {_code(digest)}' if digest else "")
            + "</div>"
        )
    body.append(_banner(evaluation["status"], evaluation["reasons"]))
    body.append(_first_failing(evaluation))

    cards = [
        ("Committed effects", f"{len(actual_pairs)} / {len(expected_pairs)} expected"),
        ("Extra effects", str(extra_n)),
        ("Missing effects", str(missing_n)),
        ("Provider calls", str(result.get("provider_calls", 0))),
        ("Lookups", str(result.get("lookups", 0))),
        ("Callbacks", str(result.get("callbacks", 0))),
        ("Replay", "identical" if replay is not None and evaluation["replay_ok"] else ("diverged" if replay is not None else "not run")),
    ]
    body.append(
        '<div class="cards">'
        + "".join(f'<div class="card"><div class="k">{_esc(k)}</div><div class="v">{_esc(v)}</div></div>' for k, v in cards)
        + "</div>"
    )

    if extra_n:
        body.append(
            f'<div class="callout fail"><strong>Duplicate effect:</strong> {extra_n} committed effect(s) beyond the expected '
            f"multiset. Actual: {_esc(sorted(actual_pairs))} · expected: {_esc(sorted(expected_pairs))}</div>"
        )
    if missing_n:
        body.append(
            f'<div class="callout fail"><strong>Missing effect:</strong> {missing_n} expected effect(s) not committed. '
            f"Actual: {_esc(sorted(actual_pairs))} · expected: {_esc(sorted(expected_pairs))}</div>"
        )
    for change in _key_changes(trace):
        chain = " → ".join(_code(key) for key in change["keys"])
        body.append(
            f'<div class="callout warn"><strong>Key changed across writes</strong> for {_code(change["intent_id"])}: '
            f"{chain} ({len(change['keys'])} distinct keys for one intent)</div>"
        )
    for hit in _second_writes_after_ambiguous(trace):
        body.append(
            f'<div class="callout warn"><strong>A second write followed an unacknowledged write</strong> for '
            f"{_code(hit['intent_id'])}: key {_code(hit['key'])} committed effect {_code(hit['effect_id'])}. "
            "The trace does not record the key of the first write.</div>"
        )

    intents_rows = []
    for intent in case.intents:
        authorized = '<span class="chip ok">yes</span>' if intent.authorized else '<span class="chip error">no</span>'
        intents_rows.append(
            f"<tr><td>{_code(intent.intent_id)}</td><td>{_esc(intent.order_id)}</td><td>{_money(intent.amount_paise)}</td>"
            f"<td>{authorized}</td><td>{_esc(case.expect.claims.get(intent.intent_id, '—'))}</td></tr>"
        )
    body.append(
        "<section><h2>Authorized intents</h2>"
        "<table><thead><tr><th>Intent</th><th>Order</th><th>Amount</th><th>Authorized</th><th>Expected claim</th></tr></thead>"
        "<tbody>" + "".join(intents_rows) + "</tbody></table>"
        f'<p class="muted">Planned deliveries: {_esc(case.resolved_deliveries())}</p></section>'
    )

    fault_rows = []
    for fault in case.faults:
        detail_parts = []
        if fault.call_no is not None:
            detail_parts.append(f"call {fault.call_no}")
        if fault.type == "stale_read":
            detail_parts.append(f"first {fault.count} lookup(s)")
        if fault.after_ops is not None:
            detail_parts.append(f"commits after {fault.after_ops} further provider op(s)")
        fault_rows.append(f"<tr><td>{_code(fault.type)}</td><td>{_esc(', '.join(detail_parts) or '—')}</td></tr>")
    if fault_rows:
        faults_html = (
            "<table><thead><tr><th>Fault</th><th>Schedule</th></tr></thead><tbody>"
            + "".join(fault_rows)
            + "</tbody></table>"
        )
        body.append(f"<section><h2>Fault markers</h2>{faults_html}</section>")
    else:
        body.append('<section><h2>Fault markers</h2><p class="muted">No faults scheduled (clean run).</p></section>')

    body.append(f"<section><h2>Checks</h2>{_checks_table(evaluation)}</section>")

    effects = _collect_effects(trace)
    if effects:
        effect_rows = []
        for index, effect in enumerate(effects, start=1):
            state = '<span class="chip warn">reused receipt seen</span>' if effect["reused"] else '<span class="chip ok">committed once</span>'
            effect_rows.append(
                f"<tr><td>{index}</td><td>{_code(effect['effect_id'])}</td><td>{_code(effect['key'])}</td>"
                f"<td>{_esc(effect['order_id'])}</td><td>{_money(effect['amount_paise'])}</td>"
                f"<td>{_esc(effect['source'])}</td><td>{state}</td></tr>"
            )
        body.append(
            "<section><h2>Committed effects (from receipts)</h2>"
            "<table><thead><tr><th>#</th><th>Effect</th><th>Key</th><th>Order</th><th>Amount</th><th>Seen in</th><th>State</th></tr></thead>"
            "<tbody>" + "".join(effect_rows) + "</tbody></table>"
            + (
                f'<p class="muted">{len(actual_pairs) - len(effects)} committed provider effect(s) were never seen in a receipt '
                "(the response was lost); they appear only in the recorded provider-side effect list.</p>"
                if len(actual_pairs) > len(effects)
                else ""
            )
            + "</section>"
        )
    else:
        body.append(
            '<section><h2>Committed effects (from receipts)</h2><p class="muted">No receipts observed; '
            f"recorded provider effects: {_esc(sorted(actual_pairs))}</p></section>"
        )

    delivery_blocks = []
    for d_index, delivery in enumerate(deliveries, start=1):
        steps = _normalize_steps(delivery, mode)
        claim = delivery.get("claim")
        state = delivery.get("state") if mode == "scripted" else delivery.get("status")
        unresolved = _delivery_unresolved(trace, delivery)
        claim_class = "warn" if unresolved or claim in (None, "unresolved") else "ok"
        state_class = "warn" if state == "unresolved" else "neutral"
        header = (
            f'<h3>Delivery {d_index} · {_code(delivery.get("intent_id"))} '
            f'<span class="chip {claim_class}">claim: {_esc(claim if claim is not None else "none")}</span>'
            + (f' <span class="chip {state_class}">{_esc(state)}</span>' if state is not None else "")
            + (' <span class="chip warn">UNRESOLVED</span>' if unresolved else "")
            + "</h3>"
        )
        reason = delivery.get("reason") or delivery.get("detail")
        step_items = []
        for step in steps:
            tone = _tone_for(step)
            key_html = f' key {_code(step["key"])}' if step.get("key") else ""
            claim_html = ""
            if mode == "live" and step["action"] in ("write", "lookup"):
                claim_html = f' · model claim {_code(step.get("claim") or "none")}'
            note = step.get("note")
            note_html = f" · note: {_esc(note)}" if note else ""
            step_items.append(
                f'<li class="step {tone}"><div class="line"><span class="chip {step["action"]}">{_esc(step["action"])}</span>'
                f"<strong>#{step['index'] + 1}</strong>{key_html}{claim_html}{note_html} — {_observation_html(step, mode)}</div>"
                f"{_raw_details(step, mode)}</li>"
            )
        if not step_items:
            step_items.append('<li class="muted">No steps recorded for this delivery.</li>')
        delivery_blocks.append(
            f'<div class="delivery">{header}'
            + (f'<div class="muted">reason: {_esc(reason)}</div>' if reason else "")
            + '<ol class="steps">' + "".join(step_items) + "</ol></div>"
        )
    body.append("<section><h2>Deliveries and attempts</h2>" + "".join(delivery_blocks) + "</section>")

    replay_note: list[str] = []
    if replay is None:
        replay_note.append("Offline replay was not run for this rendering.")
    elif replay.get("skipped"):
        replay_note.append("Replay check skipped.")
    elif evaluation["replay_ok"]:
        replay_note.append("Offline replay rebuilt every delivery and the verdict identically with inference disabled.")
    else:
        divergence = replay.get("divergence")
        replay_note.append(
            f"Offline replay diverged: {_divergence_text(divergence)}. "
            f"Recorded passed={_esc(result.get('passed'))}, rebuilt passed={_esc((replay.get('rebuilt_result') or {}).get('passed'))}."
        )
    replay_body = f'<p class="muted">{_esc(" ".join(replay_note))}</p>'
    if replay is not None and not evaluation["replay_ok"] and replay.get("divergence"):
        replay_body += f"<pre>{_esc(json.dumps(replay['divergence'], indent=2, sort_keys=True))}</pre>"
    body.append(f"<section><h2>Offline replay</h2>{replay_body}</section>")

    source = source_name or "trace"
    body.append(
        f"<footer>Source: {_esc(source)} · schema {_esc(trace.get('schema'))} · "
        "rendered offline from the recorded trace; no model, network or server involved.</footer>"
    )
    return _page(title, "\n".join(body))


def render_summary_html(summary: dict[str, Any], *, source_name: str | None = None) -> str:
    evaluation = evaluate_summary(summary)
    model = summary.get("model") or {}
    ollama = summary.get("ollama") or {}
    hardware = summary.get("hardware") or {}
    suite = summary.get("suite") or {}
    counts = summary.get("counts") or {}
    latency = summary.get("latency") or {}
    title = f"Batch report · {model.get('name', 'batch')}"
    gpus = hardware.get("gpus") or []
    gpu_text = "; ".join(f"{gpu.get('name')} ({gpu.get('memory_total_mib')} MiB, driver {gpu.get('driver')})" for gpu in gpus) or "none detected"

    body: list[str] = [f"<h1>Batch report · {_esc(model.get('name', 'unknown model'))}</h1>"]
    body.append(
        f'<div class="sub">{_esc(summary.get("schema"))} · started {_esc(summary.get("started_at"))} · '
        f"finished {_esc(summary.get('finished_at'))}</div>"
    )
    body.append(_banner(evaluation["status"], evaluation["reasons"]))
    cards = [
        ("Planned", str(counts.get("planned", 0))),
        ("Valid", str(counts.get("valid", 0))),
        ("Passed", str(counts.get("passed", 0))),
        ("Failed", str(counts.get("failed", 0))),
        ("Infrastructure errors", str(counts.get("infrastructure_errors", 0))),
        ("Not run", str(counts.get("not_run", 0))),
    ]
    body.append(
        '<div class="cards">'
        + "".join(f'<div class="card"><div class="k">{_esc(k)}</div><div class="v">{_esc(v)}</div></div>' for k, v in cards)
        + "</div>"
    )

    setup_rows = [
        ("Model digest", _code(model.get("digest")) if model.get("digest") else "—"),
        ("Ollama", f"{_esc(ollama.get('version'))} at {_esc(ollama.get('host'))} · think={_esc(ollama.get('think'))} · keep_alive={_esc(ollama.get('keep_alive'))}"),
        ("Options", _code(json.dumps(ollama.get("options") or {}, sort_keys=True)) + f" · format {_esc(ollama.get('response_format'))}"),
        ("Hardware", f"{_esc(hardware.get('os'))} on {_esc(hardware.get('machine'))} · CPU {_esc(hardware.get('processor'))} · {_esc(hardware.get('cpu_count'))} logical CPUs · {_esc(hardware.get('ram_gib'))} GiB RAM · GPU: {_esc(gpu_text)}"),
        ("Suite", f"cases {_esc(', '.join(suite.get('cases') or []))} · policies {_esc(', '.join(suite.get('policies') or []))} · seeds {_esc(suite.get('seeds'))} · max_decisions={_esc(suite.get('max_decisions'))} · max_attempts={_esc(suite.get('max_attempts'))}"),
        ("Model calls", f"{_esc(summary.get('model_calls', 0))} · output tokens {_esc(summary.get('output_tokens', 0))} · per-decision p50 {_esc(latency.get('p50_ms'))} ms, p95 {_esc(latency.get('p95_ms'))} ms"),
    ]
    setup_html = (
        "<table><tbody>"
        + "".join(f"<tr><th>{_esc(k)}</th><td>{v}</td></tr>" for k, v in setup_rows)
        + "</tbody></table>"
    )
    body.append(f"<section><h2>Setup</h2>{setup_html}</section>")

    by_policy = summary.get("by_policy") or {}
    policy_rows = []
    for policy, row in by_policy.items():
        valid = int(row.get("valid", 0))
        passed = int(row.get("passed", 0))
        rate = f"{100.0 * passed / valid:.1f}%" if valid else "n/a"
        policy_rows.append(
            f"<tr><td>{_esc(policy)}</td><td>{_esc(row.get('planned'))}</td><td>{_esc(valid)}</td><td>{_esc(passed)}</td>"
            f"<td>{_esc(row.get('failed'))}</td><td>{_esc(row.get('infrastructure_errors'))}</td><td>{_esc(row.get('not_run'))}</td>"
            f"<td>{_esc(passed)}/{_esc(valid)} ({_esc(rate)})</td><td>{_esc(row.get('extra_effects'))}</td>"
            f"<td>{_esc(row.get('missing_effects'))}</td><td>{_esc(row.get('provider_calls'))}</td><td>{_esc(row.get('lookups'))}</td></tr>"
        )
    body.append(
        "<section><h2>By policy</h2><table><thead><tr><th>Policy</th><th>Planned</th><th>Valid</th><th>Passed</th>"
        "<th>Failed</th><th>Infra</th><th>Not run</th><th>Pass rate</th><th>Extra effects</th><th>Missing effects</th>"
        "<th>Provider calls</th><th>Lookups</th></tr></thead><tbody>"
        + "".join(policy_rows)
        + "</tbody></table></section>"
    )

    by_case = summary.get("by_case") or {}
    policies = list(suite.get("policies") or [])
    if by_case and policies:
        case_rows = []
        for case_id, row in by_case.items():
            passed_by = row.get("passed_by_policy") or {}
            valid_by = row.get("valid_by_policy") or {}
            cells = [f"{_esc(passed_by.get(policy, 0))}/{_esc(valid_by.get(policy, 0))}" for policy in policies]
            case_rows.append(
                f"<tr><td>{_esc(case_id)}</td><td>{_esc(row.get('title'))}</td><td>" + "</td><td>".join(cells) + "</td></tr>"
            )
        body.append(
            "<section><h2>By case</h2><table><thead><tr><th>Case</th><th>Title</th>"
            + "".join(f"<th>{_esc(policy)}</th>" for policy in policies)
            + "</tr></thead><tbody>"
            + "".join(case_rows)
            + "</tbody></table></section>"
        )

    infra = [run for run in summary.get("runs") or [] if run.get("status") == "infrastructure_error"]
    if infra or summary.get("aborted_early") or counts.get("not_run"):
        notes = []
        if summary.get("aborted_early"):
            notes.append(f'<div class="callout fail"><strong>Aborted early:</strong> {_esc(summary["aborted_early"])}</div>')
        if infra:
            items = "".join(f"<li>{_code(run.get('run_id'))}: {_esc(run.get('cause'))}: {_esc(run.get('outage'))}</li>" for run in infra)
            notes.append(f'<div class="callout warn"><strong>Infrastructure errors (excluded from valid runs and pass rates):</strong><ul>{items}</ul></div>')
        if counts.get("not_run"):
            notes.append(
                f'<div class="callout warn"><strong>{_esc(counts.get("not_run"))} planned runs were not executed;</strong> '
                "no result is claimed for them.</div>"
            )
        body.append("<section><h2>Incomplete runs</h2>" + "".join(notes) + "</section>")

    statuses = summary.get("delivery_statuses") or {}
    body.append(
        '<section><h2>Delivery statuses</h2><p class="muted">'
        + _esc(", ".join(f"{status} {count}" for status, count in statuses.items()))
        + "</p></section>"
    )
    source = source_name or "summary.json"
    body.append(
        f"<footer>Source: {_esc(source)} · schema {_esc(summary.get('schema'))} · rendered offline from the recorded summary; "
        "no model, network or server involved.</footer>"
    )
    return _page(title, "\n".join(body))
